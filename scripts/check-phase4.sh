#!/usr/bin/env bash
# Phase 4 check: the web page shows the agent live, and its ledger is real.
#
# Proves, against the running stack (make up, or infra/scripts/init-network.sh):
#   0. The page's reducer tests pass and the page type-checks and builds.
#   1. The built page is served (vite preview, or the web container) with /api proxied to the
#      agent: one origin for the page, the task POST and the SSE stream.
#      Install and build finish first, then the check waits until the page
#      and the agent (through the page's proxy) both answer a health check.
#      Only then does any timing start, so a cold start is never timed.
#   2. One task, run through that origin: the first event arrives within a
#      second of the POST, and no event reaches the browser side more than
#      a second after the agent emitted it (so the proxy does not buffer).
#   3. Every ledger row, derived by the page's own reducer from the task's
#      events, matches lnd-seller by its full payment hash: a SETTLED
#      invoice of the same amount. Matched by hash, never by totals.
#   4. Every search result has a stated outcome, and every buy or skip
#      decision has its title, summary and one-line reason to show.
#
# Two ways to serve the page:
#   scripts/check-phase4.sh
#       builds web/ on the host and serves it with its own vite preview
#       (needs Node >= 22.18, for .ts without flags).
#   WEB_URL=http://127.0.0.1:8080 scripts/check-phase4.sh
#       times the containerised page (the compose `web` service: nginx in
#       front of the agent). Tests, build and the ledger reducer run in the
#       web image, so no Node is needed on the host.
# Either agent mode works (scripted needs no key).
#
# Safe to rerun: each task pays anew; earlier invoices are never counted.
set -uo pipefail
cd "$(dirname "$0")/.."

AGENT="${AGENT_URL:-http://127.0.0.1:8090}"
PORT="${WEB_PORT:-4173}"
WEB_URL="${WEB_URL:-}"
WEB="${WEB_URL:-http://127.0.0.1:$PORT}"
WEB="${WEB%/}"
BUDGET="${BUDGET:-200}"
QUESTION="How does an L402 paywall challenge a client with HTTP 402, and how does the preimage prove that the invoice was paid?"
TMP="$(mktemp -d)"
PREVIEW_PID=""
cleanup() { [ -n "$PREVIEW_PID" ] && kill "$PREVIEW_PID" 2>/dev/null; rm -r "$TMP"; }
trap cleanup EXIT

fails=0
pass() { printf '  PASS  %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; fails=$((fails + 1)); }
check() { local desc=$1; shift; if "$@"; then pass "$desc"; else fail "$desc"; fi; }
section() { printf '\n[%s]\n' "$*"; }
lnc() { local node=$1; shift; docker compose exec -T "$node" lncli --network=regtest "$@" </dev/null; }
# j '<expr>': evaluate a Python expression over the page's view (V) of the task.
j() { python3 -c "import json,sys; V=json.load(open(sys.argv[1])); print($1)" "$TMP/view.json"; }

# ledger <events.jsonl>: the page's own reducer over a task's events.
ledger() {
  if [ -n "$WEB_URL" ]; then
    docker run --rm -v "$(cd "$(dirname "$1")" && pwd):/data:ro" l402-agent-market/web:test \
      node scripts/ledger.ts "/data/$(basename "$1")"
  else
    node web/scripts/ledger.ts "$1"
  fi
}

section "0. Web page: tests, type-check, build"
if [ -n "$WEB_URL" ]; then
  echo "        containerised page at $WEB_URL (no host Node)"
  if docker build -q --target test -t l402-agent-market/web:test web > /dev/null 2> "$TMP/build-test.txt" \
     && docker run --rm l402-agent-market/web:test > "$TMP/vitest.txt" 2>&1; then
    pass "vitest in the web image: $(sed 's/\x1b\[[0-9;]*m//g' "$TMP/vitest.txt" | grep -E 'Tests +[0-9]+' | tr -s ' ' | sed 's/^ //')"
  else
    fail "vitest in the web image"; tail -25 "$TMP/vitest.txt" "$TMP/build-test.txt" | sed 's/^/        /'
  fi
  # --no-deps: leave the agent as it is (its mode comes from whoever started it).
  if docker compose up -d --build --quiet-pull --wait --no-deps web > "$TMP/build.txt" 2>&1; then
    pass "web image built (npm ci, tsc + vite build) and the web service is healthy"
  else
    fail "web image build / web service"; tail -15 "$TMP/build.txt" | sed 's/^/        /'
  fi
else
  if (cd web && npm ci --no-fund --no-audit --loglevel=error > "$TMP/npm.txt" 2>&1); then
    pass "npm ci (exact pins from web/package-lock.json)"
  else
    fail "npm ci"; tail -15 "$TMP/npm.txt" | sed 's/^/        /'
  fi
  if (cd web && npm test --silent > "$TMP/vitest.txt" 2>&1); then
    pass "vitest: $(grep -E 'Tests +[0-9]+' "$TMP/vitest.txt" | tr -s ' ' | sed 's/^ //')"
  else
    fail "vitest"; tail -25 "$TMP/vitest.txt" | sed 's/^/        /'
  fi
  if (cd web && npm run build --silent > "$TMP/build.txt" 2>&1); then
    pass "tsc + vite build"
  else
    fail "tsc + vite build"; tail -15 "$TMP/build.txt" | sed 's/^/        /'
  fi
fi

section "1. Page served with /api proxied to the agent"
# wait_for SECONDS URL [GREP]: poll until URL answers 2xx (and its body
# matches GREP, if given). Prints the seconds waited; fails on timeout.
wait_for() {
  local limit=$1 url=$2 pat=${3:-} t0=$SECONDS
  while [ $((SECONDS - t0)) -lt "$limit" ]; do
    if body=$(curl -sf --max-time 2 "$url" 2>/dev/null) && { [ -z "$pat" ] || grep -q "$pat" <<<"$body"; }; then
      echo $((SECONDS - t0)); return 0
    fi
    sleep 0.25
  done
  return 1
}
if waited=$(wait_for 60 "$AGENT/health" '"ok"'); then
  pass "agent GET /health answers (after ${waited}s; mode $(curl -s "$AGENT/health" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("mode"))'))"
else
  fail "agent GET /health did not answer within 60s"
  echo; echo "Agent not reachable; run infra/scripts/init-network.sh first"; exit 1
fi
if [ -z "$WEB_URL" ]; then
  (cd web && AGENT_URL="$AGENT" exec node_modules/.bin/vite preview --port "$PORT" --strictPort > "$TMP/preview.txt" 2>&1) &
  PREVIEW_PID=$!
  wait_for 30 "$WEB/" 'id="root"' > /dev/null
  # --strictPort makes our preview exit if a stale server holds the port; then
  # the checks below would talk to that server, not this build. Refuse.
  if ! kill -0 "$PREVIEW_PID" 2>/dev/null; then
    fail "vite preview did not start on :$PORT (port in use?)"; sed 's/^/        /' "$TMP/preview.txt" | tail -5
    echo; echo "PHASE 4 FAILED: free port $PORT or set WEB_PORT"; exit 1
  fi
  pass "this check's own vite preview is serving :$PORT"
fi
# Both health checks must answer before section 2 starts its clock.
if waited=$(wait_for 30 "$WEB/" 'id="root"'); then pass "page served at $WEB (after ${waited}s)"; else fail "page not served at $WEB within 30s"; fi
if waited=$(wait_for 30 "$WEB/api/health" '"ok"'); then
  pass "agent health answers through the page's origin ($WEB/api/health, after ${waited}s)"
else
  fail "agent health through $WEB/api/health did not answer within 30s"
  echo; echo "PHASE 4 FAILED: the page's proxy cannot reach the agent; nothing to time"; exit 1
fi

section "2. One task through the page's origin, events within a second"
python3 - "$WEB/api" "$QUESTION" "$BUDGET" "$TMP/events.jsonl" > "$TMP/timing.txt" <<'EOF'
import json, sys, time, urllib.request
base, question, budget, out = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
body = json.dumps({"question": question, "budget_total_sats": budget}).encode()
t0 = time.time()
req = urllib.request.Request(base + "/tasks", data=body, headers={"content-type": "application/json"})
task = json.load(urllib.request.urlopen(req, timeout=10))["task_id"]
first, lags, n = None, [], 0
with open(out, "w") as f, urllib.request.urlopen(f"{base}/tasks/{task}/events", timeout=600) as r:
    for raw in r:  # line by line, as an EventSource would see them
        line = raw.decode().rstrip("\n")
        if not line.startswith("data: "):
            continue
        now = time.time()
        e = json.loads(line[6:])
        first = now - t0 if first is None else first
        lags.append(now - e["ts"])
        f.write(line[6:] + "\n")
        if e["type"] == "task_finished":
            break
print(task, len(lags), f"{first:.3f}", f"{max(lags):.3f}")
EOF
read -r task n_events first_s max_lag < "$TMP/timing.txt"
echo "        task ${task:-?}, ${n_events:-0} events"
check "stream ended with task_finished" [ "$(tail -1 "$TMP/events.jsonl" | python3 -c 'import json,sys; print(json.load(sys.stdin)["type"])' 2>/dev/null)" = task_finished ]
check "first event ${first_s:-?}s after the POST (< 1.0s)" python3 -c "import sys; sys.exit(not float('${first_s:-99}') < 1.0)"
check "every event arrived within ${max_lag:-?}s of being emitted (< 1.0s; no proxy buffering)" python3 -c "import sys; sys.exit(not float('${max_lag:-99}') < 1.0)"

section "3. Every ledger row matches a settled invoice on lnd-seller, by hash"
if ledger "$TMP/events.jsonl" > "$TMP/view.json"; then pass "page reducer read the task's events"; else fail "page reducer"; fi
check "task done ($(j 'V["status"]'))" [ "$(j 'V["status"]')" = done ]
n_paid=$(j 'len([r for r in V["ledger"] if r["paid"]])')
check "at least one paid ledger row (got $n_paid)" [ "${n_paid:-0}" -ge 1 ]
check "every paid row carries a full 64-hex payment hash, all distinct" \
  [ "$(j 'all(len(r["payment_hash"] or "")==64 and int(r["payment_hash"],16)>=0 for r in V["ledger"] if r["paid"]) and len({r["payment_hash"] for r in V["ledger"] if r["paid"]})==len([r for r in V["ledger"] if r["paid"]])')" = True ]
check "reused-token rows point at a hash paid earlier in this task" \
  [ "$(j 'all(r["payment_hash"] in {p["payment_hash"] for p in V["ledger"] if p["paid"]} for r in V["ledger"] if r["status"]=="token-reused")')" = True ]
check "refused rows carry no hash (no money moved)" \
  [ "$(j 'all(r["payment_hash"] is None and not r["paid"] for r in V["ledger"] if r["status"]=="refused")')" = True ]
python3 - "$TMP/view.json" > "$TMP/rows.txt" <<'EOF'
import json, sys
for r in json.load(open(sys.argv[1]))["ledger"]:
    if r["paid"]:
        print(r["payment_hash"], r["amount_sats"], r["doc_id"])
EOF
matched=0
while read -r hash amount doc; do
  [ -n "$hash" ] || continue
  inv=$(lnc lnd-seller lookupinvoice "$hash" 2>/dev/null \
    | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['state'], d['value'], d['amt_paid_sat'])" 2>/dev/null)
  if [ "$inv" = "SETTLED $amount $amount" ]; then matched=$((matched + 1)); fi
  check "${hash:0:16}…  ${amount} sats  ${doc}  -> seller: ${inv:-not found}" [ "$inv" = "SETTLED $amount $amount" ]
done < "$TMP/rows.txt"
# Guard against a silent pass: every paid row must have been looked up and matched.
check "all $n_paid paid ledger row(s) matched on lnd-seller (matched $matched)" [ "$matched" = "${n_paid:-x}" ]
check "budget spent equals the paid rows ($(j 'V["budget"]["spent"]') sats)" \
  [ "$(j 'V["budget"]["spent"] == sum(r["amount_sats"] for r in V["ledger"] if r["paid"])')" = True ]

section "4. Every search result: title, summary, and the decision with its reason"
check "every result has a title and a summary" [ "$(j 'bool(V["results"]) and all(r["title"] and r["summary"] for r in V["results"])')" = True ]
check "every result has a stated outcome (none left waiting)" \
  [ "$(j 'all(r["state"] not in ("waiting","buying") and r["label"] and r["reason"] for r in V["results"])')" = True ]
check "every decision (buy or skip) has a one-line reason" [ "$(j 'all(r["reason"].strip() and "\n" not in r["reason"] for r in V["results"] if r["decided"])')" = True ]
check "every agent decision event appears as a result row" \
  [ "$(python3 -c "
import json,sys
E=[json.loads(l) for l in open('$TMP/events.jsonl')]
V=json.load(open('$TMP/view.json'))
rows={r['doc_id'] for r in V['results'] if r['decided']}
print({e['doc_id'] for e in E if e['type']=='decision'} == rows)")" = True ]
echo
python3 - "$TMP/view.json" <<'EOF'
import json, sys
for r in json.load(open(sys.argv[1]))["results"]:
    print(f"        {r['label']:<13} {r['title']}")
    print(f"        {'':<13} “{r['summary']}”")
    print(f"        {'':<13} {r['reason']}")
EOF

echo
if [ "$fails" -eq 0 ]; then
  echo "PHASE 4 OK"
else
  echo "PHASE 4 FAILED: $fails check(s)"
  exit 1
fi
