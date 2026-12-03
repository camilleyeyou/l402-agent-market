#!/usr/bin/env bash
# Phase 3 check: the buyer agent buys docs over Lightning and writes the answer.
#
# Proves, against the running stack (make up, or infra/scripts/init-network.sh):
#   0. The agent's unit tests pass (FakePaymentClient, no node, no API key).
#   1. The agent service is up with RealPaymentClient on regtest, in the
#      mode asked for, and /health reports that mode.
#   2. Run A, 200-sat budget, a two-part question: the agent buys at least
#      two docs, each a real 25-sat payment, and ends with a report built
#      from them that lists what was bought and the sats spent.
#   3. Run B, the same question with a 30-sat total: one doc is bought, the
#      next is refused by the wallet (BudgetExceeded, a normal event, no
#      crash), and the agent still ends with a report.
#   4. Every payment hash from both runs is SUCCEEDED on lnd-buyer and
#      SETTLED at 25 sats on lnd-seller. Matched by hash, never by counts.
#   5. Both reports and both event logs are printed.
#
# Both modes:
#   AGENT_MODE=scripted scripts/check-phase3.sh   # fixed decisions, no key needed
#   AGENT_MODE=llm scripts/check-phase3.sh        # Claude; needs ANTHROPIC_API_KEY in .env
# Unset, the agent picks llm when a key is set, else scripted (as in compose).
# The mode is passed to docker compose, which recreates the agent if it changed.
#
# Safe to rerun: each task gets its own SDK client, so every run pays anew.
set -uo pipefail
cd "$(dirname "$0")/.."

AGENT="${AGENT_URL:-http://127.0.0.1:8090}"
PRICE=25
QUESTION="How does an L402 paywall challenge a client with HTTP 402, and how does the preimage prove that the invoice was paid?"
TMP="$(mktemp -d)"
trap 'rm -r "$TMP"' EXIT

fails=0
pass() { printf '  PASS  %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; fails=$((fails + 1)); }
check() { local desc=$1; shift; if "$@"; then pass "$desc"; else fail "$desc"; fi; }
section() { printf '\n[%s]\n' "$*"; }
py() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }
lnc() { local node=$1; shift; docker compose exec -T "$node" lncli --network=regtest "$@" </dev/null; }
# ev <run> '<expr>': evaluate a Python expression over the run's events.
# E = all events, T(type) = events of one type, R = the report event,
# C = the set of doc_ids cited in the answer as [doc_id].
ev() {
  python3 - "$TMP/$1.jsonl" "$2" <<'EOF'
import json, re, sys
E = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
T = lambda t: [e for e in E if e["type"] == t]
R = (T("report") or [{}])[-1]
C = set(re.findall(r"\[([A-Za-z0-9._-]+)\]", R.get("answer", "")))
print(eval(sys.argv[2]))
EOF
}

# run_task <name> <budget>: POST the task, follow its SSE stream to the end,
# keep the events as JSON lines in $TMP/<name>.jsonl.
run_task() {
  local name=$1 budget=$2 body task
  body=$(python3 -c "import json,sys; print(json.dumps({'question': sys.argv[1], 'budget_total_sats': int(sys.argv[2])}))" "$QUESTION" "$budget")
  task=$(curl -s -X POST "$AGENT/tasks" -H 'content-type: application/json' -d "$body" | py 'd["task_id"]')
  [ -n "$task" ] || { echo "        could not create a task"; return 1; }
  echo "        task $task"
  curl -sN --max-time 600 "$AGENT/tasks/$task/events" | sed -n 's/^data: //p' > "$TMP/$name.jsonl"
  [ "$(ev "$name" 'E[-1]["type"] if E else ""')" = task_finished ]
}

# settled <hash>: SUCCEEDED for 25 sats on lnd-buyer and SETTLED at 25 on lnd-seller.
settled() {
  local hash=$1 buyer inv
  buyer=$(py "[(p['status'], p['value_sat']) for p in d['payments'] if p['payment_hash']=='$hash']" < "$TMP/payments.json")
  inv=$(lnc lnd-seller lookupinvoice "$hash" 2>/dev/null | py "(d['state'], d['value'], d['amt_paid_sat'])")
  check "${hash:0:16}…  buyer $buyer  seller $inv" \
    [ "$buyer" = "[('SUCCEEDED', '$PRICE')]" -a "$inv" = "('SETTLED', '$PRICE', '$PRICE')" ]
}

print_log() {
  python3 - "$TMP/$1.jsonl" <<'EOF'
import json, sys
for line in open(sys.argv[1]):
    e = json.loads(line)
    d = {k: v for k, v in e.items() if k not in ("seq", "ts", "task_id", "type")}
    if e["type"] == "step":
        s = f'{d["node"]} {d["phase"]}'
    elif e["type"] == "report":
        s = f'spent_sats={d["spent_sats"]} refused={d["refused"]} bought={[b["doc_id"] for b in d["bought"]]}'
    elif e["type"] in ("search", "candidates"):
        items = d.get("results", d.get("candidates", []))
        s = (f'query={d["query"]!r} ' if "query" in d else "") + f'-> {[x["doc_id"] for x in items]}' + (f' error={d["error"]}' if d.get("error") else "")
    else:
        s = json.dumps(d)
    print(f'    {e["seq"]:>3} {e["type"]:<15} {s[:200]}')
EOF
}

section "0. Buyer agent unit tests (FakePaymentClient, no node, no API key)"
if docker build -q --target test -t l402-agent-market/buyer-agent:test buyer-agent > /dev/null \
   && docker run --rm l402-agent-market/buyer-agent:test > "$TMP/pytest.txt" 2>&1; then
  pass "pytest: $(tail -1 "$TMP/pytest.txt")"
else
  fail "pytest"; tail -20 "$TMP/pytest.txt" | sed 's/^/        /'
fi

section "1. Agent service with RealPaymentClient"
WANT_MODE="${AGENT_MODE:-}"
case "$WANT_MODE" in
  ""|scripted|llm) ;;
  *) echo "AGENT_MODE must be scripted, llm or unset (got '$WANT_MODE')"; exit 2 ;;
esac
if [ "$WANT_MODE" = llm ]; then
  key_set=$( { [ -n "${ANTHROPIC_API_KEY:-}" ] || grep -qE '^ANTHROPIC_API_KEY=.+' .env 2>/dev/null; } && echo yes || echo no)
  check "ANTHROPIC_API_KEY is set for llm mode (env or .env)" [ "$key_set" = yes ]
  if [ "$key_set" != yes ]; then echo; echo "PHASE 3 FAILED: set ANTHROPIC_API_KEY in .env, or run with AGENT_MODE=scripted"; exit 1; fi
fi
# Shell env beats .env in compose interpolation, so AGENT_MODE here wins.
docker compose up -d --build --quiet-pull --wait buyer-agent > "$TMP/up.txt" 2>&1 \
  || { tail -10 "$TMP/up.txt" | sed 's/^/        /'; docker compose logs --tail 5 buyer-agent | sed 's/^/        /'; }
code=$(curl -s -o "$TMP/health.json" -w '%{http_code}' "$AGENT/health")
check "GET /health on the agent -> 200 (got $code)" [ "$code" = 200 ]
if [ "$code" != 200 ]; then echo; echo "Agent not reachable; run make up (or infra/scripts/init-network.sh) first"; exit 1; fi
MODE=$(py 'd.get("mode")' < "$TMP/health.json")
echo "        mode: $MODE   model: $(py 'd.get("model")' < "$TMP/health.json")"
if [ -n "$WANT_MODE" ]; then
  check "/health reports the mode asked for (AGENT_MODE=$WANT_MODE, got $MODE)" [ "$MODE" = "$WANT_MODE" ]
else
  check "/health reports a mode (got $MODE)" [ "$MODE" = scripted -o "$MODE" = llm ]
fi
in_agent=$(docker compose exec -T buyer-agent sh -c 'id -u; ls /agent-creds' </dev/null | tr '\n' ' ')
check "agent runs as nobody and sees only ca.pem + pay.macaroon ($in_agent)" [ "$in_agent" = "65534 ca.pem pay.macaroon " ]

section "2. Run A: 200-sat budget"
check "task finished (stream ended with task_finished)" run_task A 200
check "task status done" [ "$(ev A 'E[-1].get("status")')" = done ]
check "task_started reports the mode ($MODE)" [ "$(ev A 'T("task_started")[0].get("mode")')" = "$MODE" ]
check "budget from env: 50 per request, 200 total" \
  [ "$(ev A 'T("task_started")[0]["budget"]')" = "{'per_request_max_sats': 50, 'total_max_sats': 200}" ]
n_paid=$(ev A 'len([p for p in T("payment") if p["paid"]])')
check "at least two docs bought with new payments (got $n_paid)" [ "${n_paid:-0}" -ge 2 ]
check "every payment: 25 sats, full 64-hex hash, HTTP 200" \
  [ "$(ev A 'all(p["amount_sats"]==25 and len(p["payment_hash"] or "")==64 and int(p["payment_hash"],16)>=0 and p["status"]==200 for p in T("payment"))')" = True ]
check "payment hashes are distinct" [ "$(ev A 'len({p["payment_hash"] for p in T("payment")}) == len(T("payment"))')" = True ]
check "a decision (buy/skip + reason) before every payment" \
  [ "$(ev A 'all(any(d["doc_id"]==p["doc_id"] and d["action"]=="buy" and d["reason"] and d["seq"]<p["seq"] for d in T("decision")) for p in T("payment"))')" = True ]
check "a budget event after every payment, spent going up by 25" \
  [ "$(ev A '[b["spent_sats"] for b in T("budget")] == [25*i for i in range(len(T("payment"))+1)]')" = True ]
check "no refusal at 200 sats" [ "$(ev A 'len(T("refusal"))')" = 0 ]
check "report built from the bought docs (each cited by doc_id)" \
  [ "$(ev A 'all("["+p["doc_id"]+"]" in R["answer"] for p in T("payment"))')" = True ]
check "the answer cites only bought docs, at least one ($(ev A 'sorted(C)'))" \
  [ "$(ev A 'bool(C) and C <= {b["doc_id"] for b in R["bought"]}')" = True ]
check "report lists every purchase with its hash and the sats spent" \
  [ "$(ev A 'all(p["payment_hash"] in R["text"] for p in T("payment")) and (str(R["spent_sats"])+" sats spent") in R["text"] and R["spent_sats"]==25*len(T("payment"))')" = True ]
check "task_finished spent_sats matches the payments" [ "$(ev A 'E[-1]["spent_sats"]==25*len(T("payment"))')" = True ]

if [ "$MODE" = scripted ]; then
  check "scripted: the top two search hits bought, the rest skipped with a reason" \
    [ "$(ev A '[d["action"] for d in T("decision")] == ["buy","buy"] + ["skip"]*(len(T("decision"))-2) and [p["doc_id"] for p in T("payment")] == [d["doc_id"] for d in T("decision")][:2] and all(d["reason"].startswith("Scripted:") for d in T("decision"))')" = True ]
  check "scripted: the answer is labelled scripted, with no model call" \
    [ "$(ev A 'R["answer"].startswith("Scripted answer") and not T("error")')" = True ]
fi

section "3. Run B: 30-sat budget"
check "task finished (stream ended with task_finished)" run_task B 30
check "task status done (a refusal is not a crash)" [ "$(ev B 'E[-1].get("status")')" = done ]
check "budget: 50 per request, 30 total" \
  [ "$(ev B 'T("task_started")[0]["budget"]')" = "{'per_request_max_sats': 50, 'total_max_sats': 30}" ]
check "exactly one doc bought, 25 sats, HTTP 200" \
  [ "$(ev B '[(p["amount_sats"], p["status"], len(p["payment_hash"])) for p in T("payment")]')" = "[(25, 200, 64)]" ]
check "one refusal event, after the payment, reason from the wallet (BudgetExceeded)" \
  [ "$(ev B 'len(T("refusal"))==1 and T("refusal")[0]["reason"].startswith("BudgetExceeded") and T("refusal")[0]["seq"] > T("payment")[0]["seq"]')" = True ]
check "the agent decided to buy the refused doc (the wallet, not the agent, said no)" \
  [ "$(ev B 'any(d["doc_id"]==T("refusal")[0]["doc_id"] and d["action"]=="buy" for d in T("decision"))')" = True ]
check "budget event after the refusal: 25 spent, 5 left" \
  [ "$(ev B '(T("budget")[-1]["spent_sats"], T("budget")[-1]["remaining_sats"], T("budget")[-1]["seq"] > T("refusal")[0]["seq"])')" = "(25, 5, True)" ]
check "the answer cites only the bought doc ($(ev B 'sorted(C)'))" \
  [ "$(ev B 'bool(C) and C <= {b["doc_id"] for b in R["bought"]}')" = True ]
check "report still comes, from the one bought doc, and names the refusal" \
  [ "$(ev B 'R.get("refused") is True and ("["+T("payment")[0]["doc_id"]+"]") in R["answer"] and "wallet refused" in R["text"] and "25 sats spent" in R["text"]')" = True ]

section "4. Match every payment by hash on both nodes"
lnc lnd-buyer listpayments --max_payments 500 --omit_hops > "$TMP/payments.json"
for run in A B; do
  ev "$run" '"\n".join(p["payment_hash"] for p in T("payment") if p["paid"])' > "$TMP/$run.hashes"
  echo "        run $run: $(grep -c . "$TMP/$run.hashes") payment(s)"
  while IFS= read -r hash; do
    [ -n "$hash" ] && settled "$hash"
  done < "$TMP/$run.hashes"
done
check "runs A and B share no payment hash (each run paid anew)" \
  [ -z "$(sort "$TMP/A.hashes" "$TMP/B.hashes" | uniq -d)" ]

section "5. Reports and event logs"
for run in A B; do
  echo
  echo "  ---- Run $run report ----"
  ev "$run" 'R.get("text", "(no report)")' | sed 's/^/  | /'
  echo
  echo "  ---- Run $run events ----"
  print_log "$run"
done

echo
if [ "$fails" -eq 0 ]; then
  echo "PHASE 3 OK ($MODE mode)"
else
  echo "PHASE 3 FAILED ($MODE mode): $fails check(s)"
  exit 1
fi
