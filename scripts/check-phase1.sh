#!/usr/bin/env bash
# Phase 1 check: regtest network + Aperture paywall.
#
# Proves, against the running stack (infra/scripts/init-network.sh first):
#   1. curl on the paid path gets 402 with two WWW-Authenticate headers,
#      LSAT then L402, each with macaroon= and a 25-sat lnbcrt invoice.
#   2. lnget, paying from lnd-buyer, gets 200 and the doc JSON.
#   3. The payment hash lnget paid (read from lnget's token store) is a
#      SUCCEEDED payment on lnd-buyer and a SETTLED 25-sat invoice on
#      lnd-seller. Matched by hash only, never by counts or totals.
#   4. More than 10 challenges in a row return 402, never 429.
#
# Safe to rerun: it clears lnget's cached token first, so it always makes a
# new payment. Since phase 2, section 2 buys a real doc_id taken from the free
# search (unknown ids are 404); the 402 checks still use made-up ids, which
# Aperture challenges before the seller sees them.
set -uo pipefail
cd "$(dirname "$0")/.."

HOST_URL="${APERTURE_URL:-http://127.0.0.1:8081}"   # Aperture from the host
NET_URL="http://aperture:8081"                       # Aperture from the compose network
LNGET_DOMAIN="aperture:8081"                         # lnget's per-domain token key
PRICE=25
CHALLENGES=15                                        # past the old default of 10
RUN_ID="$(date +%s)-$$"
TMP="$(mktemp -d)"
trap 'rm -r "$TMP"' EXIT

fails=0
pass() { printf '  PASS  %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; fails=$((fails + 1)); }
check() { local desc=$1; shift; if "$@"; then pass "$desc"; else fail "$desc"; fi; }
section() { printf '\n[%s]\n' "$*"; }
# py '<expr over d>' : read JSON on stdin, print a Python expression of it.
py() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }
lnget() { docker compose run --rm -T lnget "$@"; }
lnc() { local node=$1; shift; docker compose exec -T "$node" lncli --network=regtest "$@"; }

section "0. Free paths"
code=$(curl -s -o /dev/null -w '%{http_code}' "$HOST_URL/health")
check "GET /health -> 200 (got $code)" [ "$code" = 200 ]
code=$(curl -s -o /dev/null -w '%{http_code}' "$HOST_URL/v1/search?q=lightning")
check "GET /v1/search -> 200 without payment (got $code)" [ "$code" = 200 ]
if [ "$fails" -gt 0 ]; then echo; echo "Aperture not reachable; run infra/scripts/init-network.sh"; exit 1; fi

section "1. 402 challenge (curl -i)"
doc="check1-curl-$RUN_ID"
curl -s -i "$HOST_URL/v1/docs/$doc" | tr -d '\r' > "$TMP/402.txt"
status=$(head -1 "$TMP/402.txt")
check "status line is 402 ($status)" grep -q '^HTTP/[0-9.]* 402' <<<"$status"
grep -i '^www-authenticate:' "$TMP/402.txt" > "$TMP/wa.txt" || true
n=$(wc -l < "$TMP/wa.txt" | tr -d ' ')
check "exactly two WWW-Authenticate headers (got $n)" [ "$n" = 2 ]
re='macaroon="[A-Za-z0-9+/=]+", invoice="lnbcrt[0-9a-z]+"$'
check "header 1 is LSAT with macaroon= and lnbcrt invoice" grep -qiE "^www-authenticate: LSAT $re" <(sed -n 1p "$TMP/wa.txt")
check "header 2 is L402 with macaroon= and lnbcrt invoice" grep -qiE "^www-authenticate: L402 $re" <(sed -n 2p "$TMP/wa.txt")
params1=$(sed -n 1p "$TMP/wa.txt" | sed -E 's/^[^ ]+ [A-Z0-9]+ //')
params2=$(sed -n 2p "$TMP/wa.txt" | sed -E 's/^[^ ]+ [A-Z0-9]+ //')
check "both headers carry the same macaroon and invoice" [ -n "$params1" -a "$params1" = "$params2" ]
check "invoice amount is $PRICE sats (lnbcrt250n...)" grep -q 'invoice="lnbcrt250n' "$TMP/wa.txt"

section "2. Pay with lnget (lnd-buyer)"
lnget tokens remove "$LNGET_DOMAIN" >/dev/null 2>&1 || true   # force a fresh payment
doc=$(curl -s "$HOST_URL/v1/search?q=lightning+invoice" | py 'd["results"][0]["doc_id"] if d["results"] else "none"' 2>/dev/null)
echo "        buying doc_id from free search: $doc"
lnget --max-cost 100 --json --print-body -o doc.json "$NET_URL/v1/docs/$doc" \
  > "$TMP/lnget.json" 2> "$TMP/lnget.err"
rc=$?
check "lnget exit code 0 (got $rc)" [ "$rc" = 0 ]
[ "$rc" = 0 ] || sed 's/^/        /' "$TMP/lnget.err" | tail -5
got() { py "$1" < "$TMP/lnget.json" 2>/dev/null; }
check "HTTP 200 after payment (got $(got 'd.get("status_code")'))" [ "$(got 'd.get("status_code")')" = 200 ]
check "lnget paid an L402 invoice" [ "$(got 'd.get("l402_paid")')" = True ]
check "lnget paid $PRICE sats (got $(got 'd.get("l402_amount_sat")'))" [ "$(got 'd.get("l402_amount_sat")')" = "$PRICE" ]
check "body is the doc JSON echoing doc_id=$doc" \
  [ "$(got 'json.loads(d["body"])["doc_id"]')" = "$doc" ]

section "3. Match the payment by hash"
lnget tokens show "$LNGET_DOMAIN" --json > "$TMP/token.json" 2>/dev/null
hash=$(py 'd["payment_hash"]' < "$TMP/token.json" 2>/dev/null || echo "")
echo "        payment hash (lnget token store): ${hash:-<none>}"
check "token store has a 64-hex payment hash" grep -qE '^[0-9a-f]{64}$' <<<"$hash"
check "token is paid, not pending" [ "$(py 'd["pending"]' < "$TMP/token.json" 2>/dev/null)" = False ]
buyer=$(lnc lnd-buyer listpayments --max_payments 100 --omit_hops \
  | py "[(p['status'], p['value_sat']) for p in d['payments'] if p['payment_hash']=='$hash']")
echo "        lnd-buyer payments with that hash: $buyer"
check "lnd-buyer: payment with that hash SUCCEEDED for $PRICE sats" [ "$buyer" = "[('SUCCEEDED', '$PRICE')]" ]
inv=$(lnc lnd-seller lookupinvoice "$hash" 2>/dev/null | py "(d['state'], d['value'], d['amt_paid_sat'])")
echo "        lnd-seller invoice (state, value, amt_paid_sat): $inv"
check "lnd-seller: invoice with that hash SETTLED at $PRICE sats" [ "$inv" = "('SETTLED', '$PRICE', '$PRICE')" ]

section "4. Challenge rate limit ($CHALLENGES challenges in a row)"
codes=""
for i in $(seq 1 "$CHALLENGES"); do
  codes+="$(curl -s -o /dev/null -w '%{http_code}' "$HOST_URL/v1/docs/check1-burst-$RUN_ID-$i") "
done
echo "        codes: $codes"
check "no 429 in $CHALLENGES challenges" [ -z "$(grep -o 429 <<<"$codes")" ]
check "all $CHALLENGES challenges returned 402" [ "$(grep -o 402 <<<"$codes" | wc -l | tr -d ' ')" = "$CHALLENGES" ]

echo
if [ "$fails" -eq 0 ]; then
  echo "PHASE 1 OK"
else
  echo "PHASE 1 FAILED: $fails check(s)"
  exit 1
fi
