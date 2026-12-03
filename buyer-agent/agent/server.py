"""HTTP API for the buyer agent.

    POST /tasks               {"question": "...", "budget_total_sats": 30?}
                              -> 202 {"task_id", "events_url"}
    GET  /tasks/{id}          status, question, budget, spent, report
    GET  /tasks/{id}/events   server-sent events: replays the log, then
                              follows it until "task_finished". Resumes
                              after Last-Event-ID (or ?after=<seq>).
    GET  /health              {"status", "tasks", "mode", "model"}

Each task gets its own PaymentClient, so its own SDK budget and token
cache. The budget comes from env (BUDGET_PER_REQUEST_SATS,
BUDGET_TOTAL_SATS). A request may lower the total for one task, never raise
it.

The mode (scripted | llm) comes from AGENT_MODE and ANTHROPIC_API_KEY; see
agent/scripted.py. task_started and /health report it.

Run: uvicorn --factory agent.server:create_app_from_env
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .events import EventLog
from .graph import AgentDeps, run_agent
from .llm import Brain
from .payment import BudgetLimits, PaymentClient, RealPaymentClient
from .scripted import Mode, ModeError, ScriptedBrain, select_mode

MAX_TASKS_KEPT = 200


@dataclass(frozen=True)
class Settings:
    seller_url: str = "http://aperture:8081"
    price_sats: int = 25
    per_request_max_sats: int = 50
    total_max_sats: int = 200
    max_fee_sats: int = 10
    max_candidates: int = 6
    lnd_grpc_url: str = "https://lnd-buyer:10009"
    lnd_tls_cert: str = "/agent-creds/ca.pem"
    lnd_macaroon: str = "/agent-creds/pay.macaroon"
    model: str = "claude-sonnet-5-5"
    mode: Mode = "llm"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        """Raises ModeError for a bad AGENT_MODE, or llm without a key."""
        env = dict(os.environ) if env is None else env
        e = env.get
        d = cls()
        return cls(
            seller_url=e("SELLER_URL", d.seller_url).rstrip("/"),
            price_sats=int(e("DOC_PRICE_SATS", d.price_sats)),
            per_request_max_sats=int(e("BUDGET_PER_REQUEST_SATS", d.per_request_max_sats)),
            total_max_sats=int(e("BUDGET_TOTAL_SATS", d.total_max_sats)),
            max_fee_sats=int(e("MAX_FEE_SATS", d.max_fee_sats)),
            max_candidates=int(e("MAX_CANDIDATES", d.max_candidates)),
            lnd_grpc_url=e("LND_GRPC_URL", d.lnd_grpc_url),
            lnd_tls_cert=e("LND_TLS_CERT", d.lnd_tls_cert),
            lnd_macaroon=e("LND_MACAROON", d.lnd_macaroon),
            model=e("AGENT_MODEL") or d.model,
            mode=select_mode(env),
        )


PaymentFactory = Callable[[BudgetLimits], Awaitable[PaymentClient]]
HttpFactory = Callable[[], httpx.AsyncClient]


class TaskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    budget_total_sats: int | None = Field(default=None, ge=0)


@dataclass
class TaskRecord:
    task_id: str
    question: str
    limits: BudgetLimits
    events: EventLog
    status: str = "running"
    spent_sats: int = 0
    report: str | None = None
    runner: asyncio.Task | None = field(default=None, repr=False)


def create_app(
    settings: Settings,
    brain: Brain,
    payment_factory: PaymentFactory,
    http_factory: HttpFactory = lambda: httpx.AsyncClient(timeout=15),
) -> FastAPI:
    app = FastAPI(title="buyer-agent")
    tasks: dict[str, TaskRecord] = {}

    async def run(rec: TaskRecord) -> None:
        ev = rec.events
        await ev.emit(
            "task_started",
            question=rec.question,
            mode=settings.mode,
            model=settings.model if settings.mode == "llm" else None,
            budget={
                "per_request_max_sats": rec.limits.per_request_max_sats,
                "total_max_sats": rec.limits.total_max_sats,
            },
        )
        payments: PaymentClient | None = None
        try:
            payments = await payment_factory(rec.limits)
            await ev.emit(
                "budget",
                spent_sats=0,
                remaining_sats=rec.limits.total_max_sats,
                total_max_sats=rec.limits.total_max_sats,
                per_request_max_sats=rec.limits.per_request_max_sats,
            )
            async with http_factory() as http:
                deps = AgentDeps(
                    brain=brain,
                    payments=payments,
                    http=http,
                    events=ev,
                    seller_url=settings.seller_url,
                    price_sats=settings.price_sats,
                    max_candidates=settings.max_candidates,
                )
                state = await run_agent(rec.question, deps)
            rec.report = state.get("report")
            rec.status = "done"
        except Exception as e:  # never leave a stream without its terminal event
            rec.status = "error"
            await ev.emit("error", where="task", error=f"{type(e).__name__}: {e}")
        finally:
            rec.spent_sats = payments.total_spent() if payments is not None else 0
            await ev.emit("task_finished", status=rec.status, spent_sats=rec.spent_sats)

    @app.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "tasks": len(tasks),
            "mode": settings.mode,
            "model": settings.model if settings.mode == "llm" else None,
        }

    @app.post("/tasks", status_code=202)
    async def create_task(body: TaskIn) -> dict:
        total = settings.total_max_sats
        if body.budget_total_sats is not None:
            total = min(total, body.budget_total_sats)
        task_id = uuid.uuid4().hex[:12]
        rec = TaskRecord(
            task_id=task_id,
            question=body.question,
            limits=BudgetLimits(settings.per_request_max_sats, total),
            events=EventLog(task_id),
        )
        # Forget the oldest finished tasks beyond the cap.
        done = [t for t in tasks.values() if t.status != "running"]
        for old in done[: max(len(tasks) - MAX_TASKS_KEPT + 1, 0)]:
            tasks.pop(old.task_id, None)
        tasks[task_id] = rec
        rec.runner = asyncio.create_task(run(rec))
        return {"task_id": task_id, "events_url": f"/tasks/{task_id}/events"}

    def get_rec(task_id: str) -> TaskRecord:
        rec = tasks.get(task_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="unknown task")
        return rec

    @app.get("/tasks/{task_id}")
    def get_task(task_id: str) -> dict:
        rec = get_rec(task_id)
        return {
            "task_id": rec.task_id,
            "question": rec.question,
            "status": rec.status,
            "budget": {
                "per_request_max_sats": rec.limits.per_request_max_sats,
                "total_max_sats": rec.limits.total_max_sats,
            },
            "spent_sats": rec.spent_sats,
            "events": len(rec.events.events),
            "report": rec.report,
        }

    @app.get("/tasks/{task_id}/events")
    async def stream_events(task_id: str, request: Request, after: int = 0) -> StreamingResponse:
        rec = get_rec(task_id)
        last = request.headers.get("last-event-id")
        start = int(last) if last and last.isdigit() else after

        async def sse():
            async for event in rec.events.follow(start):
                yield f"id: {event['seq']}\nevent: {event['type']}\ndata: {json.dumps(event)}\n\n"

        return StreamingResponse(
            sse(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    app.state.tasks = tasks
    return app


def create_app_from_env() -> FastAPI:
    try:
        settings = Settings.from_env()
    except ModeError as e:
        # Fail at startup with the reason, not on the first task.
        raise SystemExit(f"buyer-agent: {e}") from None

    async def real_payments(limits: BudgetLimits) -> PaymentClient:
        return await RealPaymentClient.connect(
            address=settings.lnd_grpc_url,
            tls_cert_path=settings.lnd_tls_cert,
            macaroon_path=settings.lnd_macaroon,
            limits=limits,
            max_fee_sats=settings.max_fee_sats,
        )

    if settings.mode == "llm":
        from .llm import ClaudeBrain

        brain: Brain = ClaudeBrain(settings.model)
    else:
        brain = ScriptedBrain()
    print(f"buyer-agent: mode={settings.mode}" + (f" model={settings.model}" if settings.mode == "llm" else ""), flush=True)
    return create_app(settings, brain, real_payments)
