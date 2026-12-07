#!/usr/bin/env python3
"""Record one real task as a replay for the hosted page (web/ in replay mode).

    python3 scripts/record_replay.py --budget 200 --out web/public/replays/budget-200.json

Needs the stack up (make up). Starts a task on the buyer agent, saves every
event of its SSE stream exactly as the page receives it (the `data:`
payloads, in seq order) until task_finished, then looks up each new
payment's hash on lnd-seller and records that the invoice is SETTLED. Exits
non-zero if the run did not finish or a payment is not settled.

Stdlib only. Run scripts/check_replay_secrets.py on the result before
committing it.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import urllib.request

DEFAULT_QUESTION = (
    "How does an L402 paywall challenge a client with HTTP 402, "
    "and how does the preimage prove that the invoice was paid?"
)


def post_task(agent: str, question: str, budget: int) -> str:
    body = json.dumps({"question": question, "budget_total_sats": budget}).encode()
    req = urllib.request.Request(f"{agent}/tasks", data=body, headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)["task_id"]


def follow(agent: str, task_id: str) -> list[dict]:
    """Read the task's SSE stream until task_finished; return the events."""
    events: list[dict] = []
    with urllib.request.urlopen(f"{agent}/tasks/{task_id}/events", timeout=900) as r:
        data: list[str] = []
        for raw in r:
            line = raw.decode().rstrip("\n").rstrip("\r")
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif line == "" and data:
                event = json.loads("\n".join(data))
                data = []
                events.append(event)
                print(f"  {event['seq']:>3} {event['type']}", file=sys.stderr)
                if event["type"] == "task_finished":
                    return events
    raise SystemExit("stream ended before task_finished")


def seller_invoice(payment_hash: str) -> dict:
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "lnd-seller", "lncli", "--network=regtest", "lookupinvoice", payment_hash],
        capture_output=True, text=True, stdin=subprocess.DEVNULL, check=True,
    ).stdout
    inv = json.loads(out)
    return {"payment_hash": payment_hash, "seller_state": inv["state"], "amt_paid_sat": int(inv["amt_paid_sat"])}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--budget", type=int, required=True, help="task budget in sats")
    ap.add_argument("--out", required=True, help="where to write the replay JSON")
    ap.add_argument("--question", default=DEFAULT_QUESTION)
    ap.add_argument("--agent", default="http://127.0.0.1:8090")
    args = ap.parse_args()

    with urllib.request.urlopen(f"{args.agent}/health", timeout=5) as r:
        health = json.load(r)
    if health.get("mode") != "llm":
        raise SystemExit(f"agent is in {health.get('mode')!r} mode; replays are recorded in llm mode")

    task_id = post_task(args.agent, args.question, args.budget)
    print(f"task {task_id}: budget {args.budget} sats, model {health.get('model')}", file=sys.stderr)
    events = follow(args.agent, task_id)

    seqs = [e["seq"] for e in events]
    if seqs != list(range(1, len(events) + 1)):
        raise SystemExit(f"events not contiguous from seq 1: {seqs}")
    finished = events[-1]
    if finished.get("status") != "done":
        raise SystemExit(f"task ended with status {finished.get('status')!r}")

    paid = [e for e in events if e["type"] == "payment" and e.get("paid") is True]
    verified = [seller_invoice(e["payment_hash"]) for e in paid]
    for e, v in zip(paid, verified):
        ok = v["seller_state"] == "SETTLED" and v["amt_paid_sat"] == e["amount_sats"]
        print(f"  {'SETTLED' if ok else 'NOT SETTLED'}  {v['payment_hash'][:16]}…  {v['amt_paid_sat']} sats", file=sys.stderr)
        if not ok:
            raise SystemExit(f"payment {v['payment_hash']} is not settled on lnd-seller: {v}")

    replay = {
        "format": "l402-agent-market/replay@1",
        "recorded_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "network": "regtest",
        "question": args.question,
        "budget_total_sats": args.budget,
        "mode": health["mode"],
        "model": health.get("model"),
        "settled_on_seller": verified,
        "events": events,
    }
    with open(args.out, "w") as f:
        json.dump(replay, f, indent=1)
        f.write("\n")
    refused = sum(1 for e in events if e["type"] == "refusal")
    print(
        f"wrote {args.out}: {len(events)} events, {len(paid)} payments settled, "
        f"{refused} refusal(s), {finished.get('spent_sats')} sats spent, "
        f"{events[-1]['ts'] - events[0]['ts']:.1f}s long",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
