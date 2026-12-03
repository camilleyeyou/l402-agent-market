"""Scripted mode: the agent runs with fixed decisions and no model calls.

AGENT_MODE=scripted lets the demo run with no Anthropic key. Only the
judgment is scripted; payments stay real (RealPaymentClient, the same
events, the same SDK budget). Like ClaudeBrain, decide never looks at the
budget, so a 30-sat run still shows the wallet's BudgetExceeded refusal.

- plan:         search the question as-is.
- decide:       buy the top two search hits, skip the rest.
- write_answer: quote the opening of each bought note, cited by [doc_id].
                No outside text beyond a one-line label.

Mode selection (select_mode): an explicit AGENT_MODE (scripted | llm)
wins; unset or empty means llm when ANTHROPIC_API_KEY is set, else
scripted. AGENT_MODE=llm without a key is a startup error.
"""

from __future__ import annotations

import re
from typing import Any, Literal, Mapping

from .llm import Decision

Mode = Literal["scripted", "llm"]
MODES = ("scripted", "llm")

BUY_TOP = 2
QUERY_MAX_CHARS = 200
QUOTE_SENTENCES = 2
QUOTE_MAX_CHARS = 400
# No square brackets: every [token] in the answer reads as a cited doc_id.
LABEL = "Scripted answer (AGENT_MODE=scripted, no model): the opening lines of each note bought, quoted as written."

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


class ModeError(ValueError):
    """AGENT_MODE is unknown, or llm was asked for without a key."""


def select_mode(env: Mapping[str, str]) -> Mode:
    mode = (env.get("AGENT_MODE") or "").strip().lower()
    has_key = bool((env.get("ANTHROPIC_API_KEY") or "").strip())
    if not mode:
        return "llm" if has_key else "scripted"
    if mode not in MODES:
        raise ModeError(f"AGENT_MODE={mode!r} is not valid; use 'scripted' or 'llm' (or leave it unset)")
    if mode == "llm" and not has_key:
        raise ModeError(
            "AGENT_MODE=llm needs ANTHROPIC_API_KEY. Set the key in .env, "
            "or set AGENT_MODE=scripted to run with no model."
        )
    return mode  # type: ignore[return-value]


def _opening(body: str) -> str:
    text = " ".join(body.split())
    sentences = _SENTENCE_END.split(text)
    quote = " ".join(sentences[:QUOTE_SENTENCES])
    if len(quote) > QUOTE_MAX_CHARS:
        quote = quote[:QUOTE_MAX_CHARS].rsplit(" ", 1)[0] + " …"
    return quote


class ScriptedBrain:
    """The Brain interface with fixed rules. Stateless: one instance serves
    every task, so decide reads the hit's search rank from the candidate."""

    async def plan(self, question: str) -> list[str]:
        return [question.strip()[:QUERY_MAX_CHARS]]

    async def decide(
        self,
        question: str,
        candidate: dict[str, Any],
        bought: list[dict[str, Any]],
        price_sats: int,
        budget_left_sats: int,
    ) -> Decision:
        rank = candidate.get("rank")
        if isinstance(rank, int) and 0 <= rank < BUY_TOP:
            return Decision("buy", f"Scripted: search hit #{rank + 1}; this mode buys the top {BUY_TOP}.")
        where = f"search hit #{rank + 1}" if isinstance(rank, int) else "unranked hit"
        return Decision("skip", f"Scripted: {where}; this mode buys only the top {BUY_TOP}.")

    async def write_answer(self, question: str, docs: list[dict[str, Any]]) -> str:
        parts = [LABEL]
        for d in docs:
            parts.append(f"{d['title']}: “{_opening(d['body'])}” [{d['doc_id']}]")
        return "\n\n".join(parts)
