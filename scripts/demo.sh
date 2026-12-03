#!/usr/bin/env bash
# One task end to end: ask the buyer agent a question, follow its steps live
# (search, buy/skip decisions, payments, budget) and print its report.
#
#   scripts/demo.sh                          # the default question, 200 sats
#   BUDGET=30 scripts/demo.sh                # watch the wallet refuse a payment
#   QUESTION="How do macaroons work?" scripts/demo.sh
#
# Needs the stack up (make up). Uses only curl and python3 on the host.
set -euo pipefail

AGENT="${AGENT_URL:-http://127.0.0.1:8090}"
QUESTION="${QUESTION:-How does an L402 paywall challenge a client with HTTP 402, and how does the preimage prove that the invoice was paid?}"
BUDGET="${BUDGET:-200}"

health=$(curl -sf --max-time 5 "$AGENT/health") || {
  echo "The agent is not answering at $AGENT/health. Run 'make up' first." >&2
  exit 1
}
mode=$(python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["mode"] + (" (" + d["model"] + ")" if d.get("model") else ""))' <<<"$health")

body=$(python3 -c 'import json,sys; print(json.dumps({"question": sys.argv[1], "budget_total_sats": int(sys.argv[2])}))' "$QUESTION" "$BUDGET")
task=$(curl -sf -X POST "$AGENT/tasks" -H 'content-type: application/json' -d "$body" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["task_id"])')

echo "Question: $QUESTION"
echo "Budget:   $BUDGET sats   Mode: $mode   Task: $task"
echo "Watch it on the page: http://127.0.0.1:8080/#task=$task"
echo

curl -sN --max-time 600 "$AGENT/tasks/$task/events" | python3 -u "$(dirname "$0")/demo_follow.py"
