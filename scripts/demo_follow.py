"""Read a task's SSE stream on stdin; print one line per step, then the report.

Used by scripts/demo.sh. Exits 0 when the task finished with status "done".
"""

from __future__ import annotations

import json
import sys


def line(e: dict) -> str | None:
    t = e["type"]
    if t == "plan":
        return "  plan      " + "  |  ".join(e["queries"])
    if t == "search":
        return f"  search    {len(e['results'])} free result(s) for {e['query'][:60]!r}"
    if t == "decision":
        return f"  {e['action']:<9} [{e['doc_id']}] {e['reason']}"
    if t == "payment":
        if e["cached"] and not e["paid"]:
            how = "token reused, no new payment"
        else:
            how = f"paid {e['amount_sats']} sats, hash {e['payment_hash'][:16]}…"
        return f"  payment   [{e['doc_id']}] {how} (HTTP {e['status']})"
    if t == "budget":
        return f"  budget    {e['spent_sats']} spent, {e['remaining_sats']} left of {e['total_max_sats']}"
    if t == "refusal":
        return f"  REFUSED   [{e['doc_id']}] by the wallet: {e['reason']}"
    if t == "purchase_failed":
        return f"  failed    [{e['doc_id']}] {e.get('error') or 'HTTP ' + str(e.get('status'))}"
    if t == "error":
        return f"  error     {e['where']}: {e['error']}"
    return None


def main() -> int:
    report, status = None, "?"
    for raw in sys.stdin:
        if not raw.startswith("data: "):
            continue
        e = json.loads(raw[6:])
        if e["type"] == "report":
            report = e["text"]
        elif e["type"] == "task_finished":
            status = e["status"]
            break
        elif (text := line(e)) is not None:
            print(text, flush=True)
    print()
    print("---- Report " + "-" * 60)
    print(report or "(no report)")
    print("-" * 72)
    print(f"Task {status}.")
    return 0 if status == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
