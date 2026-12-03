"""Unit tests for the buyer agent. No Lightning node, no API key, no network:
FakePaymentClient pays, a scripted Brain judges, an httpx MockTransport
plays the free search endpoint."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx
import pytest

from agent.events import EventLog
from agent.graph import AgentDeps, run_agent
from agent.llm import Decision
from agent.payment import (
    BudgetLimits,
    BudgetRefusal,
    FakeFailure,
    FakePaymentClient,
    Purchase,
    RealPaymentClient,
)
from agent.server import Settings, create_app

SELLER = "http://seller.test"
HEX64 = re.compile(r"^[0-9a-f]{64}$")

NOTES = {
    "preimage-proof-of-payment": ("The preimage as proof of payment", "A receipt anyone can verify."),
    "http-402-and-l402": ("HTTP 402 and the L402 protocol", "The 402 flow."),
    "macaroons": ("Macaroons", "Bearer tokens with caveats."),
    "regtest": ("Developing on regtest", "A private test chain."),
}
# query word -> ranked doc_ids the fake search returns
INDEX = {
    "preimage": ["preimage-proof-of-payment", "http-402-and-l402", "regtest"],
    "402": ["http-402-and-l402", "macaroons", "preimage-proof-of-payment"],
}


def doc_url(doc_id: str) -> str:
    return f"{SELLER}/v1/docs/{doc_id}"


def seller_responder(url: str) -> tuple[int, str]:
    doc_id = url.rsplit("/", 1)[1]
    title, body = NOTES[doc_id]
    return 200, json.dumps({"doc_id": doc_id, "title": title, "body": body, "source": "demo note"})


def search_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/search", "the agent must never fetch docs outside PaymentClient"
        q = request.url.params["q"]
        ids = next((v for k, v in INDEX.items() if k in q), [])
        results = [{"doc_id": i, "title": NOTES[i][0], "preview": NOTES[i][1], "score": 1.0} for i in ids]
        return httpx.Response(200, json={"query": q, "results": results})

    return httpx.MockTransport(handler)


class FakeBrain:
    def __init__(self, queries: list[str], skip: set[str] = frozenset(), fail: bool = False) -> None:
        self.queries = queries
        self.skip = skip
        self.fail = fail
        self.decided: list[tuple[str, int]] = []
        self.answered_with: list[str] = []

    async def plan(self, question: str) -> list[str]:
        if self.fail:
            raise RuntimeError("model down")
        return self.queries

    async def decide(self, question, candidate, bought, price_sats, budget_left_sats) -> Decision:
        self.decided.append((candidate["doc_id"], budget_left_sats))
        if self.fail:
            raise RuntimeError("model down")
        if candidate["doc_id"] in self.skip:
            return Decision("skip", "off-topic")
        return Decision("buy", "covers part of the question")

    async def write_answer(self, question: str, docs: list[dict[str, Any]]) -> str:
        if self.fail:
            raise RuntimeError("model down")
        self.answered_with = [d["doc_id"] for d in docs]
        return "Answer: " + " ".join(f"[{d['doc_id']}]" for d in docs)


def run(brain, payments, max_candidates=6):
    async def go():
        ev = EventLog("t1")
        async with httpx.AsyncClient(transport=search_transport()) as http:
            deps = AgentDeps(brain, payments, http, ev, SELLER, 25, max_candidates)
            state = await run_agent("How does the preimage prove an L402 payment?", deps)
        return state, ev

    return asyncio.run(go())


def types(ev: EventLog) -> list[str]:
    return [e["type"] for e in ev.events]


# ---------------------------------------------------------------------------


def test_happy_path_buys_docs_and_reports_from_them():
    brain = FakeBrain(["preimage", "402"], skip={"macaroons", "regtest"})
    pay = FakePaymentClient(seller_responder, limits=BudgetLimits(50, 200))
    state, ev = run(brain, pay)

    payments = ev.of_type("payment")
    assert [p["doc_id"] for p in payments] == ["preimage-proof-of-payment", "http-402-and-l402"]
    for p in payments:
        assert HEX64.match(p["payment_hash"]) and p["amount_sats"] == 25 and p["fee_sats"] == 0
        assert p["paid"] is True and p["cached"] is False and p["status"] == 200
    assert len({p["payment_hash"] for p in payments}) == 2

    # Round-robin merge: each query's top hit first, no duplicates.
    cands = [c["doc_id"] for c in ev.of_type("candidates")[0]["candidates"]]
    assert cands[:2] == ["preimage-proof-of-payment", "http-402-and-l402"]
    assert len(cands) == len(set(cands)) == 4

    decisions = {d["doc_id"]: d for d in ev.of_type("decision")}
    assert decisions["macaroons"]["action"] == "skip" and decisions["macaroons"]["reason"]
    assert decisions["preimage-proof-of-payment"]["budget_left_sats"] == 200

    budgets = [b["spent_sats"] for b in ev.of_type("budget")]
    assert budgets == [25, 50]
    assert ev.of_type("budget")[-1]["remaining_sats"] == 150

    assert brain.answered_with == ["preimage-proof-of-payment", "http-402-and-l402"]
    report = ev.of_type("report")[0]
    assert report["spent_sats"] == 50 and report["refused"] is False
    assert "Bought 2 note(s), 50 sats spent" in report["text"]
    for p in payments:
        assert p["payment_hash"] in report["text"]
    assert "skipped: [macaroons]" in report["text"]
    assert not ev.of_type("refusal") and not ev.of_type("error")

    # Steps run in order and every node opens and closes.
    starts = [e["node"] for e in ev.of_type("step") if e["phase"] == "start"]
    assert starts[:3] == ["plan", "search", "decide"] and starts[-1] == "report"
    assert len(ev.of_type("step")) == 2 * len(starts)


def test_budget_refusal_is_a_normal_event_and_the_report_still_comes():
    brain = FakeBrain(["preimage", "402"])
    pay = FakePaymentClient(seller_responder, limits=BudgetLimits(50, 30))
    state, ev = run(brain, pay)

    assert [p["doc_id"] for p in ev.of_type("payment")] == ["preimage-proof-of-payment"]
    refusals = ev.of_type("refusal")
    assert len(refusals) == 1 and refusals[0]["doc_id"] == "http-402-and-l402"
    assert refusals[0]["reason"].startswith("BudgetExceeded")
    # The agent did not pre-empt the wallet: it decided to buy with 5 sats
    # left and the wallet said no.
    assert ("http-402-and-l402", 5) in brain.decided
    # Buying stops at the refusal; the report uses what was bought.
    assert types(ev).index("refusal") < types(ev).index("report")
    assert brain.answered_with == ["preimage-proof-of-payment"]
    report = ev.of_type("report")[0]
    assert report["refused"] is True and report["spent_sats"] == 25
    assert "wallet refused: [http-402-and-l402] BudgetExceeded" in report["text"]
    assert ev.of_type("budget")[-1]["spent_sats"] == 25
    assert pay.total_spent() == 25


def test_refusal_before_any_purchase_still_reports():
    brain = FakeBrain(["preimage"])
    pay = FakePaymentClient(seller_responder, limits=BudgetLimits(50, 10))
    _, ev = run(brain, pay)
    assert not ev.of_type("payment") and len(ev.of_type("refusal")) == 1
    assert "no sources" in ev.of_type("report")[0]["text"]
    assert brain.answered_with == []


def test_paid_endpoint_down_after_payment_is_recorded_and_the_agent_goes_on():
    # Aperture charges first, then the seller behind it is down (502).
    brain = FakeBrain(["preimage", "402"], skip={"macaroons", "regtest"})
    pay = FakePaymentClient(
        seller_responder, failures={doc_url("preimage-proof-of-payment"): 502}
    )
    _, ev = run(brain, pay)

    payments = ev.of_type("payment")
    assert [(p["doc_id"], p["status"]) for p in payments] == [
        ("preimage-proof-of-payment", 502),
        ("http-402-and-l402", 200),
    ]
    assert HEX64.match(payments[0]["payment_hash"])  # money moved: the hash is kept
    failed = ev.of_type("purchase_failed")
    assert [(f["doc_id"], f["status"]) for f in failed] == [("preimage-proof-of-payment", 502)]
    assert brain.answered_with == ["http-402-and-l402"]
    text = ev.of_type("report")[0]["text"]
    assert "not delivered: [preimage-proof-of-payment] HTTP 502 (paid, not delivered)" in text
    assert "50 sats spent" in text


def test_paid_endpoint_unreachable_raises_and_the_agent_goes_on():
    brain = FakeBrain(["preimage", "402"], skip={"macaroons", "regtest"})
    pay = FakePaymentClient(
        seller_responder,
        failures={doc_url("preimage-proof-of-payment"): FakeFailure("connection refused")},
    )
    _, ev = run(brain, pay)
    assert [p["doc_id"] for p in ev.of_type("payment")] == ["http-402-and-l402"]
    failed = ev.of_type("purchase_failed")
    assert failed[0]["doc_id"] == "preimage-proof-of-payment" and "connection refused" in failed[0]["error"]
    assert ev.of_type("report")[0]["spent_sats"] == 25
    assert ev.of_type("task_finished") == []  # the graph itself never emits it


def test_model_down_falls_back_without_crashing():
    brain = FakeBrain(["unused"], fail=True)
    pay = FakePaymentClient(seller_responder, limits=BudgetLimits(50, 50))
    _, ev = run(brain, pay, max_candidates=3)
    assert ev.of_type("plan")[0]["queries"] == ["How does the preimage prove an L402 payment?"]
    assert len(ev.of_type("payment")) == 2 and len(ev.of_type("refusal")) == 1
    assert {e["where"] for e in ev.of_type("error")} == {"plan", "decide", "report"}
    assert "could not write the answer" in ev.of_type("report")[0]["text"]


# ---------------------------------------------------------------------------
# RealPaymentClient's mapping, against a stub of the SDK object
# ---------------------------------------------------------------------------


class StubReceipt:
    def __init__(self, h: str) -> None:
        self.payment_hash, self.amount_sats, self.fee_sats, self.endpoint = h, 25, 1, "u"


class StubResponse:
    def __init__(self, paid: bool, cached: bool, receipt) -> None:
        self.status, self.paid, self.cached_token, self.receipt = 200, paid, cached, receipt

    def text(self) -> str:
        return '{"ok": true}'


class StubSDK:
    def __init__(self, outcomes: list) -> None:
        self.outcomes = outcomes

    def get(self, url):
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return o

    def total_spent(self):
        return 26

    def receipts(self):
        return [StubReceipt("ab" * 32)]


def test_real_client_maps_sdk_outcomes():
    h = "ab" * 32
    sdk = StubSDK([
        StubResponse(True, False, StubReceipt(h)),
        StubResponse(False, True, None),
        ValueError("BudgetExceeded: budget exceeded: invoice and reserved spending exceed budget"),
        ValueError("something else"),
        RuntimeError("PaymentFailed: no route"),
    ])
    client = RealPaymentClient(sdk, BudgetLimits(50, 200))

    async def go():
        paid = await client.get("http://x/v1/docs/a")
        assert isinstance(paid, Purchase) and paid.paid and paid.payment_hash == h
        assert (paid.amount_sats, paid.fee_sats, paid.json()) == (25, 1, {"ok": True})
        cached = await client.get("http://x/v1/docs/a")
        assert cached.cached and not cached.paid and cached.amount_sats == 0 and cached.payment_hash == h
        refusal = await client.get("http://x/v1/docs/b")
        assert isinstance(refusal, BudgetRefusal) and refusal.reason.startswith("BudgetExceeded")
        with pytest.raises(ValueError, match="something else"):
            await client.get("http://x/v1/docs/c")
        with pytest.raises(RuntimeError, match="PaymentFailed"):
            await client.get("http://x/v1/docs/d")

    asyncio.run(go())
    assert client.total_spent() == 26 and client.receipts()[0].payment_hash == h


# ---------------------------------------------------------------------------
# HTTP API: POST /tasks and the SSE stream
# ---------------------------------------------------------------------------


def parse_sse(text: str) -> list[dict[str, Any]]:
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        event = json.loads(fields["data"])
        assert fields["event"] == event["type"] and fields["id"] == str(event["seq"])
        events.append(event)
    return events


def test_api_runs_a_task_and_streams_its_events():
    made: list[BudgetLimits] = []

    async def fake_payments(limits: BudgetLimits):
        made.append(limits)
        return FakePaymentClient(seller_responder, limits=limits)

    app = create_app(
        Settings(seller_url=SELLER),
        FakeBrain(["preimage", "402"]),
        fake_payments,
        http_factory=lambda: httpx.AsyncClient(transport=search_transport()),
    )

    async def go():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://agent") as c:
            assert (await c.post("/tasks", json={"question": "x"})).status_code == 422
            r1 = await c.post("/tasks", json={"question": "preimage and 402?", "budget_total_sats": 30})
            r2 = await c.post("/tasks", json={"question": "preimage and 402?", "budget_total_sats": 5000})
            assert r1.status_code == r2.status_code == 202
            t1, t2 = r1.json()["task_id"], r2.json()["task_id"]
            ev1 = parse_sse((await c.get(f"/tasks/{t1}/events")).text)
            ev2 = parse_sse((await c.get(f"/tasks/{t2}/events")).text)
            resumed = parse_sse((await c.get(f"/tasks/{t1}/events", headers={"Last-Event-ID": "3"})).text)
            info = (await c.get(f"/tasks/{t1}")).json()
            assert (await c.get("/tasks/nope")).status_code == 404
        return ev1, ev2, resumed, info

    ev1, ev2, resumed, info = asyncio.run(go())
    # The request can lower the budget, never raise it above env.
    assert [m.total_max_sats for m in made] == [30, 200]
    assert ev1[0]["type"] == "task_started" and ev1[0]["budget"]["total_max_sats"] == 30
    assert ev1[-1]["type"] == "task_finished" and ev1[-1]["status"] == "done" and ev1[-1]["spent_sats"] == 25
    assert [e["seq"] for e in ev1] == list(range(1, len(ev1) + 1))
    assert any(e["type"] == "refusal" for e in ev1)
    assert ev2[-1]["status"] == "done" and ev2[-1]["spent_sats"] == 100
    assert [e["seq"] for e in resumed] == list(range(4, len(ev1) + 1))
    assert info["status"] == "done" and info["spent_sats"] == 25 and "wallet refused" in info["report"]


def test_api_payment_client_failure_still_finishes_the_stream():
    async def broken(limits):
        raise RuntimeError("failed to connect to LND gRPC")

    app = create_app(Settings(seller_url=SELLER), FakeBrain(["preimage"]), broken)

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://a") as c:
            t = (await c.post("/tasks", json={"question": "preimage?"})).json()["task_id"]
            return parse_sse((await c.get(f"/tasks/{t}/events")).text)

    ev = asyncio.run(go())
    assert [e["type"] for e in ev] == ["task_started", "error", "task_finished"]
    assert ev[-1]["status"] == "error" and "LND" in ev[1]["error"]


# ---------------------------------------------------------------------------
# Scripted mode (AGENT_MODE=scripted): fixed decisions, no model calls
# ---------------------------------------------------------------------------

from agent.scripted import LABEL, ModeError, ScriptedBrain, select_mode  # noqa: E402

QUESTION = "How does the preimage prove an L402 payment?"


def test_scripted_brain_searches_the_question_as_is():
    plan = asyncio.run(ScriptedBrain().plan("  " + QUESTION + "  "))
    assert plan == [QUESTION]
    assert asyncio.run(ScriptedBrain().plan("x" * 500)) == ["x" * 200]


def test_scripted_brain_buys_the_top_two_hits_and_skips_the_rest():
    b = ScriptedBrain()

    def decide(rank, budget_left=0):
        c = {"doc_id": "d", "title": "t", "preview": "p", "rank": rank}
        return asyncio.run(b.decide(QUESTION, c, [], 25, budget_left))

    assert [decide(r).action for r in range(5)] == ["buy", "buy", "skip", "skip", "skip"]
    # The budget left never changes the call: the wallet is the only authority.
    assert decide(1, budget_left=0).action == "buy"
    for r in range(5):
        reason = decide(r).reason
        assert reason.startswith("Scripted:") and "\n" not in reason and len(reason) < 120
    assert decide(None).action == "skip"


def test_scripted_answer_quotes_only_the_bought_notes_cited_by_doc_id():
    docs = [
        {"doc_id": "a", "title": "Note A", "body": "First fact. Second fact.  Third fact.", "source": "s"},
        {"doc_id": "b", "title": "Note B", "body": "Only one sentence here", "source": "s"},
    ]
    answer = asyncio.run(ScriptedBrain().write_answer(QUESTION, docs))
    assert answer.startswith(LABEL) and "scripted" in answer.splitlines()[0].lower()
    assert re.findall(r"\[([A-Za-z0-9._-]+)\]", answer) == ["a", "b"]
    assert "“First fact. Second fact.” [a]" in answer and "Third" not in answer
    assert "“Only one sentence here” [b]" in answer
    # No outside text: everything after the label comes from the notes.
    body = answer[len(LABEL):]
    for d in docs:
        body = body.replace(d["title"], "").replace(f"[{d['doc_id']}]", "")
    for s in ("First fact. Second fact.", "Only one sentence here"):
        body = body.replace(s, "")
    assert set(body) <= set(" \n:“”")


def test_scripted_run_buys_top_two_with_real_events():
    pay = FakePaymentClient(seller_responder, limits=BudgetLimits(50, 200))
    _, ev = run(ScriptedBrain(), pay)
    assert ev.of_type("plan")[0]["queries"] == [QUESTION]
    decisions = [(d["doc_id"], d["action"]) for d in ev.of_type("decision")]
    assert decisions == [
        ("preimage-proof-of-payment", "buy"),
        ("http-402-and-l402", "buy"),
        ("regtest", "skip"),
    ]
    assert [p["doc_id"] for p in ev.of_type("payment")] == ["preimage-proof-of-payment", "http-402-and-l402"]
    assert [b["spent_sats"] for b in ev.of_type("budget")] == [25, 50]
    report = ev.of_type("report")[0]
    assert set(re.findall(r"\[([A-Za-z0-9._-]+)\]", report["answer"])) == {
        "preimage-proof-of-payment",
        "http-402-and-l402",
    }
    assert "skipped: [regtest] Scripted:" in report["text"]
    assert not ev.of_type("error")


def test_scripted_run_at_30_sats_still_shows_the_wallet_refusal():
    pay = FakePaymentClient(seller_responder, limits=BudgetLimits(50, 30))
    _, ev = run(ScriptedBrain(), pay)
    assert [p["doc_id"] for p in ev.of_type("payment")] == ["preimage-proof-of-payment"]
    refusal = ev.of_type("refusal")
    assert len(refusal) == 1 and refusal[0]["doc_id"] == "http-402-and-l402"
    assert refusal[0]["reason"].startswith("BudgetExceeded")
    # The script decided to buy it with 5 sats left; the wallet said no.
    assert any(
        d["doc_id"] == "http-402-and-l402" and d["action"] == "buy" and d["budget_left_sats"] == 5
        for d in ev.of_type("decision")
    )
    assert ev.of_type("report")[0]["refused"] is True


@pytest.mark.parametrize(
    "env, mode",
    [
        ({}, "scripted"),
        ({"ANTHROPIC_API_KEY": ""}, "scripted"),
        ({"ANTHROPIC_API_KEY": "   "}, "scripted"),
        ({"ANTHROPIC_API_KEY": "sk-test"}, "llm"),
        ({"AGENT_MODE": "", "ANTHROPIC_API_KEY": "sk-test"}, "llm"),
        ({"AGENT_MODE": "scripted", "ANTHROPIC_API_KEY": "sk-test"}, "scripted"),
        ({"AGENT_MODE": "Scripted"}, "scripted"),
        ({"AGENT_MODE": "llm", "ANTHROPIC_API_KEY": "sk-test"}, "llm"),
    ],
)
def test_select_mode(env, mode):
    assert select_mode(env) == mode


def test_select_mode_rejects_llm_without_a_key_and_unknown_modes():
    with pytest.raises(ModeError, match="AGENT_MODE=llm needs ANTHROPIC_API_KEY"):
        select_mode({"AGENT_MODE": "llm"})
    with pytest.raises(ModeError, match="AGENT_MODE=llm needs ANTHROPIC_API_KEY"):
        select_mode({"AGENT_MODE": "llm", "ANTHROPIC_API_KEY": ""})
    with pytest.raises(ModeError, match="not valid"):
        select_mode({"AGENT_MODE": "claude"})


def test_settings_from_env_carries_the_mode():
    assert Settings.from_env({}).mode == "scripted"
    assert Settings.from_env({"ANTHROPIC_API_KEY": "k", "AGENT_MODEL": ""}).model == "claude-sonnet-5-5"
    assert Settings.from_env({"ANTHROPIC_API_KEY": "k"}).mode == "llm"


def test_startup_fails_clearly_for_llm_without_a_key(monkeypatch):
    from agent.server import create_app_from_env

    monkeypatch.setenv("AGENT_MODE", "llm")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="AGENT_MODE=llm needs ANTHROPIC_API_KEY"):
        create_app_from_env()


def test_scripted_startup_needs_no_key_and_builds_no_model_client(monkeypatch):
    import sys

    from agent.server import create_app_from_env

    monkeypatch.delenv("AGENT_MODE", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setitem(sys.modules, "anthropic", None)  # importing it would fail
    app = create_app_from_env()

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://a") as c:
            return (await c.get("/health")).json()

    assert asyncio.run(go()) == {"status": "ok", "tasks": 0, "mode": "scripted", "model": None}


def test_health_and_task_started_report_the_mode():
    async def fake_payments(limits):
        return FakePaymentClient(seller_responder, limits=limits)

    app = create_app(
        Settings(seller_url=SELLER, mode="scripted"),
        ScriptedBrain(),
        fake_payments,
        http_factory=lambda: httpx.AsyncClient(transport=search_transport()),
    )

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://a") as c:
            health = (await c.get("/health")).json()
            t = (await c.post("/tasks", json={"question": QUESTION})).json()["task_id"]
            return health, parse_sse((await c.get(f"/tasks/{t}/events")).text)

    health, ev = asyncio.run(go())
    assert health["mode"] == "scripted" and health["model"] is None
    assert ev[0]["type"] == "task_started" and ev[0]["mode"] == "scripted" and ev[0]["model"] is None
    assert ev[-1]["status"] == "done" and ev[-1]["spent_sats"] == 50
