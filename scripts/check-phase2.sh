#!/usr/bin/env bash
# Phase 2 check: the real Knowledge API behind Aperture.
#
# Proves, against the running stack (infra/scripts/init-network.sh first,
# then `docker compose up -d --build seller-api`):
#   0. The seller's pytest suite passes (built from the Dockerfile test stage).
#   1. Ten sample questions, each searched for free, pick ten distinct docs
#      (the top hit of each).
#   2. Each doc is bought with lnget (token cache cleared first, so every
#      purchase pays) and comes back as a full note: title, body, source.
#   3. The ten payment hashes are distinct, each SUCCEEDED on lnd-buyer and
#      SETTLED at 25 sats on lnd-seller. Matched by hash, never by counts.
#   4. Token reuse: a token paid for doc A is sent to doc B. With the
#      pricer (dynamicprice), Aperture binds each token to its exact doc
#      path, so the doc A token gets a 402 at doc B and lnget pays a new
#      invoice. Asserted: doc A's token still opens doc A (control, so a
#      broken verifier cannot pass as "enforced"), then doc B costs a new,
#      distinct payment, SETTLED at 25 sats on lnd-seller, matched by hash.
#      Before the pricer (static price) the same request got 200 for free.
#
# Step 4 uses lnget, not curl. The phase prompt asked to read the macaroon
# and preimage from `lnget tokens show`, but lnget v1.1.0 prints only
# domain, payment_hash, amount_sat, fee_sat, created and pending
# (cli/tokens.go). Building the header ourselves, from lnget's binary token
# file or by paying with lncli, would be a hand-built token. Instead lnget
# itself sends its cached per-domain token (client/transport.go: it attaches
# the cached credential, and pays again only if that gets a 402). So "lnget
# on doc B right after paying for doc A" sends exactly the doc A token.
#
# Safe to rerun: every purchase clears lnget's token first and pays anew.
set -uo pipefail
cd "$(dirname "$0")/.."

HOST_URL="${APERTURE_URL:-http://127.0.0.1:8081}"   # Aperture from the host
NET_URL="http://aperture:8081"                       # Aperture from the compose network
LNGET_DOMAIN="aperture:8081"                         # lnget's token key keeps the port
PRICE=25
QUESTIONS_FILE="seller-api/tests/sample_questions.json"
N=10
TMP="$(mktemp -d)"
trap 'rm -r "$TMP"' EXIT

fails=0
pass() { printf '  PASS  %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; fails=$((fails + 1)); }
check() { local desc=$1; shift; if "$@"; then pass "$desc"; else fail "$desc"; fi; }
section() { printf '\n[%s]\n' "$*"; }
# py '<expr over d>' : read JSON on stdin, print a Python expression of it.
py() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }
# </dev/null: docker compose would otherwise eat the stdin of `while read` loops.
lnget() { docker compose run --rm -T lnget "$@" </dev/null; }
lnc() { local node=$1; shift; docker compose exec -T "$node" lncli --network=regtest "$@" </dev/null; }

# buy <doc_id> <tag>: clear lnget's token, buy the doc, leave lnget's JSON in
# $TMP/<tag>.json and the token's payment hash in $TMP/<tag>.hash.
buy() {
  local doc=$1 tag=$2
  lnget tokens remove "$LNGET_DOMAIN" >/dev/null 2>&1 || true
  lnget --max-cost 100 --json --print-body -o "$tag.json" "$NET_URL/v1/docs/$doc" \
    > "$TMP/$tag.json" 2> "$TMP/$tag.err"
  local rc=$?
  [ "$rc" = 0 ] || { sed 's/^/        /' "$TMP/$tag.err" | tail -5; }
  lnget tokens show "$LNGET_DOMAIN" --json 2>/dev/null | py 'd["payment_hash"]' > "$TMP/$tag.hash" 2>/dev/null
  return "$rc"
}
got() { py "$2" < "$TMP/$1.json" 2>/dev/null; }

section "0. Seller unit tests (pytest, no LLM)"
if docker build -q --target test -t l402-agent-market/seller-api:test seller-api > /dev/null \
   && docker run --rm l402-agent-market/seller-api:test > "$TMP/pytest.txt" 2>&1; then
  pass "pytest: $(tail -1 "$TMP/pytest.txt")"
else
  fail "pytest"; tail -20 "$TMP/pytest.txt" | sed 's/^/        /'
fi
code=$(curl -s -o /dev/null -w '%{http_code}' "$HOST_URL/health")
check "GET /health through Aperture -> 200 (got $code)" [ "$code" = 200 ]
if [ "$code" != 200 ]; then echo; echo "Aperture not reachable; run infra/scripts/init-network.sh"; exit 1; fi
docs=$(curl -s "$HOST_URL/health" | py 'd.get("docs", 0)')
check "seller serves the real notes (docs=$docs, want >= 12)" [ "${docs:-0}" -ge 12 ]

section "1. Ten questions, free search, pick the top hit"
python3 -c "import json; [print(x['q']) for x in json.load(open('$QUESTIONS_FILE'))[:$N]]" > "$TMP/questions.txt"
: > "$TMP/picked.txt"
i=0
while IFS= read -r q; do
  i=$((i + 1))
  curl -s -G "$HOST_URL/v1/search" --data-urlencode "q=$q" > "$TMP/search-$i.json"
  doc=$(py 'd["results"][0]["doc_id"] if d["results"] else ""' < "$TMP/search-$i.json")
  n=$(py 'len(d["results"])' < "$TMP/search-$i.json")
  preview=$(py 'd["results"][0]["preview"] if d["results"] else ""' < "$TMP/search-$i.json")
  printf '  %2d. %-72s -> %s\n' "$i" "$q" "${doc:-<none>}"
  printf '      preview: %s\n' "$preview"
  check "q$i: 1..5 results, top has a doc_id (got $n)" [ -n "$doc" -a "$n" -ge 1 -a "$n" -le 5 ]
  echo "$doc" >> "$TMP/picked.txt"
done < "$TMP/questions.txt"
distinct=$(sort -u "$TMP/picked.txt" | grep -c .)
check "$N questions picked $N distinct doc_ids (got $distinct)" [ "$distinct" = "$N" ]

section "2. Buy each doc with lnget (token cleared before each)"
i=0
: > "$TMP/hashes.txt"
while IFS= read -r doc; do
  i=$((i + 1))
  buy "$doc" "buy-$i"; rc=$?
  hash=$(cat "$TMP/buy-$i.hash" 2>/dev/null)
  echo "$hash" >> "$TMP/hashes.txt"
  printf '  %2d. %-28s hash %s\n' "$i" "$doc" "${hash:-<none>}"
  check "  lnget ok, HTTP 200, paid $PRICE sats" \
    [ "$rc" = 0 -a "$(got "buy-$i" 'd.get("status_code")')" = 200 \
      -a "$(got "buy-$i" 'd.get("l402_paid")')" = True \
      -a "$(got "buy-$i" 'd.get("l402_amount_sat")')" = "$PRICE" ]
  full=$(got "buy-$i" 'all(isinstance(v,str) and v.strip() for v in [json.loads(d["body"]).get(k) for k in ("title","body","source")])')
  check "  full note: title, body and source present" [ "$full" = True ]
  check "  note is the doc that was bought" [ "$(got "buy-$i" 'json.loads(d["body"])["doc_id"]')" = "$doc" ]
done < "$TMP/picked.txt"

section "3. Match the ten payments by hash"
nh=$(grep -cE '^[0-9a-f]{64}$' "$TMP/hashes.txt")
uh=$(grep -E '^[0-9a-f]{64}$' "$TMP/hashes.txt" | sort -u | grep -c .)
check "$N well-formed payment hashes (got $nh)" [ "$nh" = "$N" ]
check "$N distinct payment hashes (got $uh)" [ "$uh" = "$N" ]
lnc lnd-buyer listpayments --max_payments 500 --omit_hops > "$TMP/payments.json"
while IFS= read -r hash; do
  [ -n "$hash" ] || continue
  buyer=$(py "[(p['status'], p['value_sat']) for p in d['payments'] if p['payment_hash']=='$hash']" < "$TMP/payments.json")
  inv=$(lnc lnd-seller lookupinvoice "$hash" 2>/dev/null | py "(d['state'], d['value'], d['amt_paid_sat'])")
  check "${hash:0:16}…  buyer $buyer  seller $inv" \
    [ "$buyer" = "[('SUCCEEDED', '$PRICE')]" -a "$inv" = "('SETTLED', '$PRICE', '$PRICE')" ]
done < "$TMP/hashes.txt"

section "4. Token reuse: a doc A token must not open doc B (enforced by Aperture)"
doc_a=$(sed -n 1p "$TMP/picked.txt"); doc_b=$(sed -n 2p "$TMP/picked.txt")
echo "        doc A = $doc_a, doc B = $doc_b"
code=$(curl -s -o /dev/null -w '%{http_code}' "$HOST_URL/v1/docs/$doc_b")
check "control: doc B without a token -> 402 (got $code)" [ "$code" = 402 ]
buy "$doc_a" reuse-a; rc=$?
hash_a=$(cat "$TMP/reuse-a.hash" 2>/dev/null)
check "paid for doc A with lnget (hash ${hash_a:-<none>})" \
  [ "$rc" = 0 -a "$(got reuse-a 'd.get("l402_paid")')" = True -a -n "$hash_a" ]
inv=$(lnc lnd-seller lookupinvoice "$hash_a" 2>/dev/null | py "(d['state'], d['value'])")
check "doc A payment SETTLED at $PRICE sats on lnd-seller ($inv)" [ "$inv" = "('SETTLED', '$PRICE')" ]
# Control: lnget sends its cached doc A token back to doc A. It must still
# work (200, no new payment, same token), or "doc B pays again" below could
# just mean every token is rejected.
lnget --max-cost 100 --json --print-body -o reuse-a2.json "$NET_URL/v1/docs/$doc_a" \
  > "$TMP/reuse-a2.json" 2> "$TMP/reuse-a2.err"
hash_a2=$(lnget tokens show "$LNGET_DOMAIN" --json 2>/dev/null | py 'd["payment_hash"]' 2>/dev/null)
echo "        control: doc A token sent to doc A -> HTTP $(got reuse-a2 'd.get("status_code")'), new payment: $(got reuse-a2 'd.get("l402_paid")')"
check "control: doc A with its own token -> 200, no new payment, same token" \
  [ "$(got reuse-a2 'd.get("status_code")')" = 200 -a "$(got reuse-a2 'd.get("l402_paid")')" = False \
    -a "$hash_a2" = "$hash_a" ]
# lnget holds only the doc A token and sends it to doc B. Aperture rejects it
# with a 402 (the token names "docs/v1/docs/<doc A>"), and lnget then pays
# the new invoice (client/transport.go), so the 402 shows up as a payment.
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
lnget --max-cost 100 --json --print-body -o reuse-b.json "$NET_URL/v1/docs/$doc_b" \
  > "$TMP/reuse-b.json" 2> "$TMP/reuse-b.err"
status_b=$(got reuse-b 'd.get("status_code")')
paid_b=$(got reuse-b 'd.get("l402_paid")')
hash_b=$(lnget tokens show "$LNGET_DOMAIN" --json 2>/dev/null | py 'd["payment_hash"]' 2>/dev/null)
n402=$(docker compose logs --since "$since" aperture 2>/dev/null | grep -c 'Sending 402' || true)
echo "        OBSERVED: doc A token sent to doc B -> new payment: $paid_b, final HTTP $status_b"
# Informational only: the window compares the host clock with Docker's.
# Expect 2: lnget sends the doc A token (402), then re-asks with no token
# for a fresh challenge (402) and pays that one, so each lnget purchase
# creates 2 invoices and settles 1 (docs/decisions.md, stretch 1). The
# control above plus the new, settled hash below are what prove the doc A
# token was refused.
echo "        Aperture logged $n402 x 'Authentication failed. Sending 402.' during the doc B request (expect 2)"
check "doc B cost a new payment (l402_paid=$paid_b), then HTTP 200" [ "$paid_b" = True -a "$status_b" = 200 ]
check "doc B's payment hash is new (${hash_b:-<none>})" \
  [ "$(printf '%s' "$hash_b" | grep -cE '^[0-9a-f]{64}$')" = 1 -a "$hash_b" != "$hash_a" ]
inv=$(lnc lnd-seller lookupinvoice "$hash_b" 2>/dev/null | py "(d['state'], d['value'], d['amt_paid_sat'])")
check "doc B payment SETTLED at $PRICE sats on lnd-seller ($inv)" [ "$inv" = "('SETTLED', '$PRICE', '$PRICE')" ]
check "the response is doc B's full note" \
  [ "$(got reuse-b 'json.loads(d["body"])["doc_id"]')" = "$doc_b" ]

echo
if [ "$fails" -eq 0 ]; then
  echo "PHASE 2 OK"
else
  echo "PHASE 2 FAILED: $fails check(s)"
  exit 1
fi
