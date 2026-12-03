#!/usr/bin/env bash
# Bring up the regtest network and the paywall. Safe to run twice.
#
#   0. give lnd-buyer a CA-signed TLS cert (infra/scripts/buyer-tls.sh)
#   1. start bitcoind, lnd-seller, lnd-buyer, seller-api
#   2. create/load the miner wallet, mine until coins are mature
#   3. fund lnd-buyer (skipped if it already has funds or a channel)
#   4. open a 1,000,000 sat channel buyer -> seller (skipped if one exists)
#   5. mine confirmations, wait until the channel is active
#   6. bake the agent's pay-only macaroon into agent-creds
#   7. copy ONLY invoice.macaroon + tls.cert for Aperture, start Aperture
#
# Regtest only. Needs docker and python3 on the host (no jq).
set -euo pipefail
cd "$(dirname "$0")/../.."

CHANNEL_SATS=1000000
FUND_BTC=1
WALLET=miner

log() { printf '\n==> %s\n' "$*"; }
btc() { docker compose exec -T bitcoind bitcoin-cli -regtest -rpcuser=regtest -rpcpassword=regtest "$@"; }
btcw() { btc -rpcwallet="$WALLET" "$@"; }
lnc() { local node=$1; shift; docker compose exec -T "$node" lncli --network=regtest "$@"; }
# py '<expr over d>' : read JSON on stdin, print a Python expression of it.
py() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

mine() {
  local n=$1 addr
  addr=$(btcw getnewaddress)
  btc generatetoaddress "$n" "$addr" >/dev/null
}

wait_synced() {
  local node=$1
  for _ in $(seq 1 60); do
    if [ "$(lnc "$node" getinfo | py 'd["synced_to_chain"]')" = "True" ]; then return 0; fi
    sleep 1
  done
  echo "error: $node not synced to chain after 60s" >&2; return 1
}

log "lnd-buyer TLS cert (CA-signed, so the L402 SDK accepts it)"
# Before lnd-buyer starts: on a fresh volume lnd then uses this cert instead
# of generating its own. Exit 10 = a new cert was written.
tls_rc=0
docker compose run --rm -T buyer-tls </dev/null || tls_rc=$?
case "$tls_rc" in
  0) ;;
  10) echo "(exit 10 = new cert written, expected on first run)"
      if [ -n "$(docker compose ps -q lnd-buyer)" ]; then
        echo "restarting lnd-buyer to load the new cert"
        docker compose restart lnd-buyer
      fi ;;
  *) echo "error: buyer-tls failed ($tls_rc)" >&2; exit 1 ;;
esac

log "Starting bitcoind, lnd-seller, lnd-buyer, seller-api"
docker compose up -d --quiet-pull --wait bitcoind lnd-seller lnd-buyer seller-api

log "Miner wallet"
if btc listwallets | py "'$WALLET' in d" | grep -q True; then
  echo "loaded"
elif btc loadwallet "$WALLET" >/dev/null 2>&1; then
  echo "loaded from disk"
else
  btc createwallet "$WALLET" >/dev/null && echo "created"
fi

height=$(btc getblockcount)
if [ "$height" -lt 101 ]; then
  log "Mining $((101 - height)) blocks so coinbase coins mature"
  mine $((101 - height))
fi
bal=$(btcw getbalance)
if python3 -c "import sys; sys.exit(0 if float('$bal') >= $FUND_BTC + 1 else 1)"; then
  echo "miner balance: $bal BTC"
else
  log "Miner balance $bal BTC is low; mining 101 more blocks"
  mine 101
fi

# lnd reports "not synced" (and refuses ConnectPeer: "server is still in the
# process of starting") while the newest block is old. After the stack sat
# idle for hours, one fresh block is enough.
tip_age=$(btc getblockheader "$(btc getbestblockhash)" | py "__import__('time').time() - d['time']")
if python3 -c "import sys; sys.exit(0 if float('$tip_age') > 1800 else 1)"; then
  log "Newest block is $(printf '%.0f' "$tip_age")s old; mining 1 so lnd counts as synced"
  mine 1
fi
wait_synced lnd-seller
wait_synced lnd-buyer

seller_pub=$(lnc lnd-seller getinfo | py 'd["identity_pubkey"]')
echo "lnd-seller pubkey: $seller_pub"

has_channel() {
  local active pending
  active=$(lnc lnd-buyer listchannels | py "any(c['remote_pubkey']=='$seller_pub' for c in d['channels'])")
  pending=$(lnc lnd-buyer pendingchannels | py "any(c['channel']['remote_node_pub']=='$seller_pub' for c in d['pending_open_channels'])")
  [ "$active" = "True" ] || [ "$pending" = "True" ]
}

# Always (re)connect: after a restart the peers may not find each other on
# their own, and an existing channel only goes active once they are connected.
log "Connecting lnd-buyer to lnd-seller"
lnc lnd-buyer connect "$seller_pub@lnd-seller:9735" >/dev/null 2>&1 || true
connected=False
for _ in $(seq 1 30); do
  connected=$(lnc lnd-buyer listpeers | py "any(p['pub_key']=='$seller_pub' for p in d['peers'])")
  [ "$connected" = True ] && break
  lnc lnd-buyer connect "$seller_pub@lnd-seller:9735" >/dev/null 2>&1 || true
  sleep 1
done
[ "$connected" = True ] || { echo "error: lnd-buyer cannot connect to lnd-seller" >&2; exit 1; }

if has_channel; then
  log "Channel buyer -> seller already exists; skipping funding and open"
else
  buyer_conf=$(lnc lnd-buyer walletbalance | py 'int(d["confirmed_balance"])')
  if [ "$buyer_conf" -lt $((CHANNEL_SATS * 2)) ]; then
    log "Funding lnd-buyer with $FUND_BTC BTC"
    addr=$(lnc lnd-buyer newaddress p2tr | py 'd["address"]')
    btcw sendtoaddress "$addr" "$FUND_BTC" >/dev/null
    mine 6
  else
    echo "lnd-buyer already funded: $buyer_conf sat"
  fi
  wait_synced lnd-buyer
  wait_synced lnd-seller
  for _ in $(seq 1 30); do
    [ "$(lnc lnd-buyer walletbalance | py 'int(d["confirmed_balance"])')" -ge $((CHANNEL_SATS * 2)) ] && break
    sleep 1
  done

  log "Opening a $CHANNEL_SATS sat channel buyer -> seller"
  lnc lnd-buyer openchannel --node_key "$seller_pub" --local_amt "$CHANNEL_SATS" | py 'd["funding_txid"]'
fi

log "Mining confirmations and waiting for the channel to be active"
active=False
for i in $(seq 1 30); do
  active=$(lnc lnd-buyer listchannels --active_only | py "any(c['remote_pubkey']=='$seller_pub' for c in d['channels'])")
  [ "$active" = "True" ] && break
  # Pending channels need confirmations; mine one block per round.
  if lnc lnd-buyer pendingchannels | py "len(d['pending_open_channels'])" | grep -qv '^0$'; then
    mine $([ "$i" -eq 1 ] && echo 6 || echo 1)
  fi
  sleep 2
done
if [ "$active" != "True" ]; then
  echo "error: channel buyer -> seller not active" >&2
  exit 1
fi
lnc lnd-buyer listchannels --active_only | py "[dict(channel_point=c['channel_point'], scid=c['scid'], capacity=c['capacity'], local_balance=c['local_balance']) for c in d['channels'] if c['remote_pubkey']=='$seller_pub']"

log "Copying ONLY invoice.macaroon and tls.cert for Aperture (read-only mount)"
docker compose exec -T lnd-seller sh -c '
  set -e
  cp /root/.lnd/tls.cert /aperture-creds/tls.cert
  cp /root/.lnd/data/chain/bitcoin/regtest/invoice.macaroon /aperture-creds/invoice.macaroon
  chmod 0444 /aperture-creds/tls.cert /aperture-creds/invoice.macaroon
  ls /aperture-creds'

log "Baking the agent's pay-only macaroon (no admin.macaroon for the agent)"
# offchain:write pays invoices, offchain:read reads payments and channel
# balance, info:read is getinfo. No onchain, no invoices, no peers.
lnc lnd-buyer bakemacaroon --save_to /agent-creds/pay.macaroon \
  offchain:read offchain:write info:read >/dev/null
docker compose exec -T lnd-buyer sh -c 'chmod 0444 /agent-creds/pay.macaroon && ls /agent-creds'

log "Starting Aperture"
# Recreate so it reconnects with the current creds.
docker compose up -d --quiet-pull --force-recreate aperture
for _ in $(seq 1 60); do
  code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8081/health || true)
  [ "$code" = "200" ] && break
  sleep 1
done
if [ "$code" != "200" ]; then
  echo "error: Aperture /health returned '$code'" >&2
  docker compose logs --tail 30 aperture >&2
  exit 1
fi
echo "Aperture is up: http://127.0.0.1:8081"

log "Network ready"
