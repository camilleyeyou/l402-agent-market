#!/usr/bin/env bash
# Stretch 2 check: the l402-notes MCP server, over stdio, pays real regtest sats.
#
# Proves, against the running stack (make up):
#   0. The MCP server's unit tests pass (FakePaymentClient, no node).
#   1. Its image builds (npm ci from the lockfile + npm audit signatures).
#   2. The README's `claude mcp add` line exists, and its docker run mounts
#      only agent-creds, read-only (pay-only macaroon + ca.pem, no admin).
#   3. Session A, run with exactly that README command (default 100-sat
#      budget): tools/list is search_notes + buy_note; search_notes returns
#      doc_id, title and summary; buy_note pays 25 sats and returns the note;
#      buying it again reuses the token (same hash, nothing new paid).
#   4. Session B, the same command with MCP_BUDGET_TOTAL_SATS=30: one doc is
#      bought, the next is refused by the wallet as a normal result
#      (status budget_refused, isError false).
#   5. Every payment hash from both sessions is SUCCEEDED for 25 sats on
#      lnd-buyer and SETTLED at 25 on lnd-seller. Matched by hash, never counts.
#
# Safe to rerun: each session is a new server process with its own budget
# and token cache, so every run pays anew.
set -uo pipefail
cd "$(dirname "$0")/.."

PRICE=25
IMAGE=l402-agent-market/mcp-server:stretch2
TMP="$(mktemp -d)"
trap 'rm -r "$TMP"' EXIT

fails=0
pass() { printf '  PASS  %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; fails=$((fails + 1)); }
check() { local desc=$1; shift; if "$@"; then pass "$desc"; else fail "$desc"; fi; }
section() { printf '\n[%s]\n' "$*"; }
lnc() { local node=$1; shift; docker compose exec -T "$node" lncli --network=regtest "$@" </dev/null; }
# q <session> '<expr>': a Python expression over a session's output.
# S = whole output, st(i) = step i's body, err(i) = step i's isError.
q() {
  python3 - "$TMP/$1.json" "$2" <<'EOF'
import json, sys
S = json.load(open(sys.argv[1]))
st = lambda i: S["steps"][i]["body"]
err = lambda i: S["steps"][i]["isError"]
print(eval(sys.argv[2]))
EOF
}

section "0. unit tests (FakePaymentClient, no node)"
if docker build -q --target test -t l402-agent-market/mcp-server:test mcp-server > "$TMP/build-test.log" 2>&1 \
  && docker run --rm l402-agent-market/mcp-server:test > "$TMP/unit.log" 2>&1; then
  pass "$(grep -E 'Tests +[0-9]+ passed' "$TMP/unit.log" | sed 's/^ *//')"
else
  cat "$TMP/build-test.log" "$TMP/unit.log" 2>/dev/null | tail -30; fail "unit tests"
fi

section "1. image"
check "docker build -t $IMAGE mcp-server" \
  sh -c "docker build -q -t $IMAGE mcp-server > '$TMP/build.log' 2>&1 || { tail -20 '$TMP/build.log'; false; }"

section "2. the README command"
line=$(grep -m1 '^claude mcp add l402-notes -- docker run ' README.md || true)
check "README has: claude mcp add l402-notes -- docker run …" [ -n "$line" ]
read -ra CMD <<< "${line#claude mcp add l402-notes -- }"
echo "        ${CMD[*]}"
mounts=$(printf '%s\n' "${CMD[@]}" | grep -c ':/' || true)
creds=$(printf '%s\n' "${CMD[@]}" | grep -cx '[a-z0-9_-]*agent-creds:/agent-creds:ro' || true)
check "one mount: agent-creds, read-only" [ "$mounts" = 1 -a "$creds" = 1 ]
check "no admin macaroon anywhere in it" sh -c "! printf '%s' \"$line\" | grep -q admin"
check "stdio-safe: -i, no -t" sh -c "printf '%s\n' ${CMD[*]} | grep -qx -- -i && ! printf '%s\n' ${CMD[*]} | grep -qx -- '-t\|-it\|-ti'"

# CMD with extra docker run flags inserted after "docker run".
with_env() { echo "${CMD[0]}" "${CMD[1]}" "$@" "${CMD[@]:2}"; }

section "3. session A: README command, default budget"
python3 scripts/mcp_session.py list "search:macaroons caveats" 'buy#0' 'buy#0' -- "${CMD[@]}" > "$TMP/a.json"
check "session ran ($(q a 'S.get("error","ok")'))" [ "$(q a '"error" in S')" = False ]
check "server is l402-notes" [ "$(q a 'S.get("server",{}).get("name")')" = l402-notes ]
check "stderr says budget 100 sats" grep -q "budget 100 sats" <(q a 'S["stderr"]')
check "tools/list = buy_note, search_notes" [ "$(q a 'st(0)')" = "['buy_note', 'search_notes']" ]
check "search_notes: hits with doc_id, title, summary" \
  [ "$(q a 'len(st(1)["results"]) >= 2 and all(set(h) == {"doc_id","title","summary"} and h["summary"] for h in st(1)["results"])')" = True ]
check "buy_note: bought, 25 sats, note body returned, not an error" \
  [ "$(q a '(st(2)["status"], st(2)["amount_sats"], bool(st(2)["note"]["body"]), err(2))')" = "('bought', 25, True, False)" ]
check "buy_note again: already_bought, same hash, nothing new paid" \
  [ "$(q a '(st(3)["status"], st(3)["payment_hash"] == st(2)["payment_hash"], st(3)["budget"]["spent_sats"])')" = "('already_bought', True, 25)" ]
echo "        bought $(q a 'st(2)["doc_id"]'): \"$(q a 'st(2)["note"]["title"]')\", hash $(q a 'st(2)["payment_hash"]')"

section "4. session B: MCP_BUDGET_TOTAL_SATS=30, the wallet refuses the second doc"
read -ra CMD_B <<< "$(with_env -e MCP_BUDGET_TOTAL_SATS=30)"
python3 scripts/mcp_session.py "search:macaroons caveats" 'buy#0' 'buy#1' -- "${CMD_B[@]}" > "$TMP/b.json"
check "session ran ($(q b 'S.get("error","ok")'))" [ "$(q b '"error" in S')" = False ]
check "first doc bought" [ "$(q b 'st(1)["status"]')" = bought ]
check "second doc: budget_refused, a normal result (isError false)" \
  [ "$(q b '(st(2)["status"], err(2))')" = "('budget_refused', False)" ]
check "refusal says what happened" grep -q "Nothing was paid" <(q b 'st(2)["message"]')
check "budget after refusal: 25 of 30 spent" [ "$(q b 'st(2)["budget"]')" = "{'spent_sats': 25, 'total_sats': 30, 'remaining_sats': 5}" ]
echo "        refusal: $(q b 'st(2)["message"]')"

section "5. payments on the nodes, by hash"
lnc lnd-buyer listpayments > "$TMP/payments.json"
hashes="$(q a 'st(2)["payment_hash"]') $(q b 'st(1)["payment_hash"]')"
for hash in $hashes; do
  buyer=$(python3 -c "import json,sys; d=json.load(sys.stdin); print([(p['status'], p['value_sat']) for p in d['payments'] if p['payment_hash']=='$hash'])" < "$TMP/payments.json")
  inv=$(lnc lnd-seller lookupinvoice "$hash" 2>/dev/null | python3 -c "import json,sys; d=json.load(sys.stdin); print((d['state'], d['value'], d['amt_paid_sat']))")
  check "${hash:0:16}…  buyer $buyer  seller $inv" \
    [ "$buyer" = "[('SUCCEEDED', '$PRICE')]" -a "$inv" = "('SETTLED', '$PRICE', '$PRICE')" ]
done

echo
if [ "$fails" -eq 0 ]; then echo "check-mcp: all checks passed"; else echo "check-mcp: $fails check(s) failed"; exit 1; fi
