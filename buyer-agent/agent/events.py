"""Per-task JSON event log: append-only, replayable, followable.

Every event is a flat JSON object with seq, ts, task_id and type. The SSE
endpoint replays the log from any seq and then follows it until the
terminal event, "task_finished".

Event types (data fields beyond seq/ts/task_id/type):
  task_started      question, mode (scripted|llm), model (null in scripted),
                    budget {per_request_max_sats, total_max_sats}
  step              node, phase ("start"|"end")
  plan              queries
  search            query, results [{doc_id, title, preview, score}] | error
  candidates        candidates [{doc_id, title, preview, query}]
  decision          doc_id, title, action ("buy"|"skip"), reason, price_sats, budget_left_sats
  payment           doc_id, url, amount_sats, fee_sats, payment_hash, paid, cached, status
  budget            spent_sats, remaining_sats, total_max_sats, per_request_max_sats
  refusal           doc_id, url, reason
  purchase_failed   doc_id, url, status | error
  error             where, error
  report            text, bought, spent_sats, refused
  task_finished     status ("done"|"error"), spent_sats
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, AsyncIterator

TERMINAL = "task_finished"


class EventLog:
    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        self.events: list[dict[str, Any]] = []
        self._changed = asyncio.Condition()

    @property
    def finished(self) -> bool:
        return bool(self.events) and self.events[-1]["type"] == TERMINAL

    async def emit(self, type_: str, **data: Any) -> dict[str, Any]:
        event = {
            "seq": len(self.events) + 1,
            "ts": round(time.time(), 3),
            "task_id": self.task_id,
            "type": type_,
            **data,
        }
        async with self._changed:
            self.events.append(event)
            self._changed.notify_all()
        return event

    def of_type(self, type_: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == type_]

    async def follow(self, after_seq: int = 0) -> AsyncIterator[dict[str, Any]]:
        """Yield events with seq > after_seq, then new ones as they come,
        until the terminal event has been yielded."""
        i = max(after_seq, 0)
        while True:
            async with self._changed:
                await self._changed.wait_for(lambda: len(self.events) > i)
                batch = self.events[i:]
            for event in batch:
                i = event["seq"]
                yield event
                if event["type"] == TERMINAL:
                    return
