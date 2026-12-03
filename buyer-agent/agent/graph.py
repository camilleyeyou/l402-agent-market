"""The buyer agent as a LangGraph graph.

    plan -> search -> decide -(buy)-> buy -> decide ... -> report
                         \\-(skip, next candidate or done)--^

- plan:   the model turns the question into 1-3 search queries.
- search: GET /v1/search (free) per query; hits are merged round-robin so
          each sub-topic's best hit comes first.
- decide: the model says buy or skip for one candidate, with a one-line
          reason, given its preview, the price and the budget left.
- buy:    GET /v1/docs/{doc_id} through PaymentClient. A budget refusal
          ends buying (normal outcome); other failures skip that doc.
- report: the model writes the answer from the bought docs only; the
          list of purchases and sats spent is added by code, not the model.

Every node emits step events; decisions, payments, budget changes and
refusals emit their own events (see events.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, TypedDict
from urllib.parse import quote

import httpx
from langgraph.graph import END, START, StateGraph

from .events import EventLog
from .llm import Brain, Decision
from .payment import BudgetRefusal, PaymentClient, Purchase

DOC_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$")
RECURSION_LIMIT = 100


@dataclass
class AgentDeps:
    brain: Brain
    payments: PaymentClient
    http: httpx.AsyncClient
    events: EventLog
    seller_url: str
    price_sats: int
    max_candidates: int = 6


class AgentState(TypedDict, total=False):
    question: str
    queries: list[str]
    candidates: list[dict[str, Any]]
    cursor: int
    decision: dict[str, Any] | None
    bought: list[dict[str, Any]]
    payments: list[dict[str, Any]]
    skipped: list[dict[str, Any]]
    failures: list[dict[str, Any]]
    refusal: dict[str, Any] | None
    report: str
    answer: str


def build_graph(deps: AgentDeps):
    ev = deps.events
    pay = deps.payments

    def step(name, fn):
        async def node(state: AgentState) -> dict[str, Any]:
            await ev.emit("step", node=name, phase="start")
            out = await fn(state)
            await ev.emit("step", node=name, phase="end")
            return out

        return node

    async def emit_budget() -> None:
        spent = pay.total_spent()
        await ev.emit(
            "budget",
            spent_sats=spent,
            remaining_sats=max(pay.limits.total_max_sats - spent, 0),
            total_max_sats=pay.limits.total_max_sats,
            per_request_max_sats=pay.limits.per_request_max_sats,
        )

    # -- plan ---------------------------------------------------------------
    async def plan(state: AgentState) -> dict[str, Any]:
        question = state["question"]
        try:
            queries = await deps.brain.plan(question)
        except Exception as e:  # model down or refused: search the question itself
            await ev.emit("error", where="plan", error=str(e))
            queries = [question[:200]]
        await ev.emit("plan", queries=queries)
        return {"queries": queries}

    # -- search -------------------------------------------------------------
    async def search(state: AgentState) -> dict[str, Any]:
        per_query: list[list[dict[str, Any]]] = []
        for q in state["queries"]:
            try:
                r = await deps.http.get(f"{deps.seller_url}/v1/search", params={"q": q[:200]})
                r.raise_for_status()
                results = [
                    {k: x.get(k) for k in ("doc_id", "title", "preview", "score")}
                    for x in r.json()["results"]
                ]
                await ev.emit("search", query=q, results=results)
                # rank: the hit's place in this query's results (0 = top hit).
                per_query.append([dict(x, query=q, rank=i) for i, x in enumerate(results)])
            except (httpx.HTTPError, ValueError, KeyError) as e:
                await ev.emit("search", query=q, results=[], error=f"{type(e).__name__}: {e}")
        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()
        for rank in range(max((len(x) for x in per_query), default=0)):
            for results in per_query:
                if rank < len(results) and len(candidates) < deps.max_candidates:
                    c = results[rank]
                    doc_id = str(c.get("doc_id") or "")
                    # Only ids the free search returned, and only safe ones: a
                    # bad id would still be charged (Aperture asks for payment
                    # before the seller can answer 404).
                    if doc_id not in seen and DOC_ID_RE.match(doc_id):
                        seen.add(doc_id)
                        candidates.append(c)
        await ev.emit(
            "candidates",
            candidates=[{k: c.get(k) for k in ("doc_id", "title", "preview", "query")} for c in candidates],
        )
        return {"candidates": candidates, "cursor": 0}

    # -- decide -------------------------------------------------------------
    async def decide(state: AgentState) -> dict[str, Any]:
        cand = state["candidates"][state["cursor"]]
        budget_left = max(pay.limits.total_max_sats - pay.total_spent(), 0)
        try:
            d = await deps.brain.decide(
                state["question"], cand, state.get("bought", []), deps.price_sats, budget_left
            )
        except Exception as e:
            await ev.emit("error", where="decide", error=str(e))
            d = Decision("buy", "model unavailable; buying the search hit (the wallet enforces the budget)")
        await ev.emit(
            "decision",
            doc_id=cand["doc_id"],
            title=cand.get("title"),
            action=d.action,
            reason=d.reason,
            price_sats=deps.price_sats,
            budget_left_sats=budget_left,
        )
        out: dict[str, Any] = {"decision": {"doc_id": cand["doc_id"], "action": d.action, "reason": d.reason}}
        if d.action == "skip":
            out["skipped"] = state.get("skipped", []) + [
                {"doc_id": cand["doc_id"], "title": cand.get("title"), "reason": d.reason}
            ]
            out["cursor"] = state["cursor"] + 1
        return out

    # -- buy ----------------------------------------------------------------
    async def buy(state: AgentState) -> dict[str, Any]:
        cand = state["candidates"][state["cursor"]]
        doc_id = cand["doc_id"]
        url = f"{deps.seller_url}/v1/docs/{quote(doc_id, safe='')}"
        payments = list(state.get("payments", []))
        failures = list(state.get("failures", []))
        bought = list(state.get("bought", []))
        out: dict[str, Any] = {"cursor": state["cursor"] + 1}
        receipts_before = len(pay.receipts())

        try:
            result = await pay.get(url)
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
            await ev.emit("purchase_failed", doc_id=doc_id, url=url, error=error)
            failures.append({"doc_id": doc_id, "error": error})
            # Money can move before an error (e.g. paid, then the retry
            # failed). Record any payment the client made anyway.
            new = pay.receipts()[receipts_before:]
            for r in new:
                p = {
                    "doc_id": doc_id, "url": r.url, "amount_sats": r.amount_sats, "fee_sats": r.fee_sats,
                    "payment_hash": r.payment_hash, "paid": True, "cached": False, "status": None,
                }
                await ev.emit("payment", **p)
                payments.append(p)
            if new:
                failures[-1]["paid"] = True
                await emit_budget()
            return {**out, "payments": payments, "failures": failures}

        if isinstance(result, BudgetRefusal):
            refusal = {"doc_id": doc_id, "url": url, "reason": result.reason}
            await ev.emit("refusal", **refusal)
            await emit_budget()
            return {**out, "refusal": refusal}

        assert isinstance(result, Purchase)
        p = {
            "doc_id": doc_id, "url": url, "amount_sats": result.amount_sats, "fee_sats": result.fee_sats,
            "payment_hash": result.payment_hash, "paid": result.paid, "cached": result.cached,
            "status": result.status,
        }
        if result.paid or result.cached:
            await ev.emit("payment", **p)
            payments.append(p)
        if result.paid:
            await emit_budget()

        doc = None
        if result.ok:
            try:
                data = result.json()
                if data.get("doc_id") == doc_id and all(
                    isinstance(data.get(k), str) and data[k].strip() for k in ("title", "body", "source")
                ):
                    doc = {k: data[k] for k in ("doc_id", "title", "body", "source")}
            except ValueError:
                pass
        if doc is None:
            await ev.emit("purchase_failed", doc_id=doc_id, url=url, status=result.status)
            failures.append({"doc_id": doc_id, "status": result.status, "paid": result.paid})
        else:
            bought.append({**doc, **{k: p[k] for k in ("amount_sats", "fee_sats", "payment_hash", "cached")}})
        return {**out, "payments": payments, "failures": failures, "bought": bought}

    # -- report -------------------------------------------------------------
    async def report(state: AgentState) -> dict[str, Any]:
        question = state["question"]
        bought = state.get("bought", [])
        refusal = state.get("refusal")
        if bought:
            try:
                answer = await deps.brain.write_answer(question, bought)
            except Exception as e:
                await ev.emit("error", where="report", error=str(e))
                answer = (
                    "I could not write the answer (the model call failed). "
                    "The notes I bought are listed below."
                )
        elif refusal:
            answer = (
                "I could not buy any note before the wallet refused the next payment, "
                "so I have no sources to answer from."
            )
        elif not state.get("candidates"):
            answer = "The free search found no notes for this question, so I bought nothing and cannot answer it."
        else:
            answer = "I bought no usable notes, so I cannot answer from sources."

        text = answer.strip() + "\n\n" + _purchases_section(state, pay)
        spent = pay.total_spent()
        await ev.emit(
            "report",
            text=text,
            answer=answer,
            bought=[
                {k: d[k] for k in ("doc_id", "title", "amount_sats", "fee_sats", "payment_hash")} for d in bought
            ],
            spent_sats=spent,
            refused=refusal is not None,
        )
        return {"report": text, "answer": answer}

    # -- routing ------------------------------------------------------------
    def after_decide(state: AgentState) -> str:
        if (state.get("decision") or {}).get("action") == "buy":
            return "buy"
        return _next(state)

    def _next(state: AgentState) -> str:
        if state.get("refusal"):
            return "report"
        if state.get("cursor", 0) < len(state.get("candidates", [])):
            return "decide"
        return "report"

    g = StateGraph(AgentState)
    g.add_node("plan", step("plan", plan))
    g.add_node("search", step("search", search))
    g.add_node("decide", step("decide", decide))
    g.add_node("buy", step("buy", buy))
    g.add_node("report", step("report", report))
    g.add_edge(START, "plan")
    g.add_edge("plan", "search")
    g.add_conditional_edges("search", _next, ["decide", "report"])
    g.add_conditional_edges("decide", after_decide, ["buy", "decide", "report"])
    g.add_conditional_edges("buy", _next, ["decide", "report"])
    g.add_edge("report", END)
    return g.compile()


def _purchases_section(state: AgentState, pay: PaymentClient) -> str:
    bought = state.get("bought", [])
    spent = pay.total_spent()
    lines = [f"Bought {len(bought)} note(s), {spent} sats spent of a {pay.limits.total_max_sats}-sat budget:"]
    for d in bought:
        how = "already paid, token reused" if d.get("cached") else f"{d['amount_sats']} sats + {d['fee_sats']} fee"
        lines.append(f"- [{d['doc_id']}] {d['title']}: {how}, payment {d.get('payment_hash') or '?'}")
    if not bought:
        lines.append("- (none)")
    for f in state.get("failures", []):
        paid = " (paid, not delivered)" if f.get("paid") else ""
        lines.append(f"- not delivered: [{f['doc_id']}] {f.get('error') or 'HTTP ' + str(f.get('status'))}{paid}")
    refusal = state.get("refusal")
    if refusal:
        lines.append(f"- wallet refused: [{refusal['doc_id']}] {refusal['reason']}")
    for s in state.get("skipped", []):
        lines.append(f"- skipped: [{s['doc_id']}] {s['reason']}")
    return "\n".join(lines)


async def run_agent(question: str, deps: AgentDeps) -> AgentState:
    graph = build_graph(deps)
    return await graph.ainvoke(
        {"question": question, "bought": [], "payments": [], "skipped": [], "failures": [], "refusal": None},
        config={"recursion_limit": RECURSION_LIMIT},
    )
