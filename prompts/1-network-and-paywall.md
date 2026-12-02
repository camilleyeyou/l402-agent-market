# Phase 1: test network and paywall (day 1)

The riskiest part comes first, with a fake API behind it.

```text
Build phase 1: the regtest network and the paywall.

Read docs/decisions.md first. It records what was checked against source.

1. docker-compose.yml with bitcoind (regtest), lnd-seller and lnd-buyer.
   Make sure each lnd TLS cert is valid for its compose service name.
2. infra/scripts/init-network.sh, safe to run twice: create wallets, mine
   enough blocks to mature coins, fund lnd-buyer, open a 1,000,000 sat
   channel from buyer to seller, mine confirmations, wait until active.
3. seller-api stub (FastAPI): /health, /v1/search, and
   GET /v1/docs/{doc_id} returning fixed JSON (title, body, source) that
   echoes doc_id.
4. Aperture service in compose with infra/aperture/aperture.yaml:
   - Image lightninglabs/aperture:v0.6.3 pinned by full digest. Resolve
     the digest from Docker Hub (it starts sha256:7413bdabe916) and
     record it in decisions.md.
   - authenticator.network: "regtest". Confirm the key and value in
     v0.6.3's sample-conf.yaml and config.go, not only on main.
   - Connected to lnd-seller. Mount only lnd-seller's invoice.macaroon
     and tls.cert, read-only, never the admin macaroon.
   - One paid service, pathregexp '^/v1/docs/.*$', price 25.
     /health and /v1/search are free.
   - challengeratelimit set explicitly and high enough for a demo (the
     default is 10 challenges per hour per client, applied even when the
     key is omitted). Confirm the key in v0.6.3's sample-conf.yaml.
5. lnget configured for regtest against lnd-buyer. Its sample config
   defaults to network: mainnet and a mainnet macaroon path; set both for
   regtest or check-phase1 fails for a reason that looks like Aperture.
6. scripts/check-phase1.sh:
   - curl -i the paid path and assert a 402 with two WWW-Authenticate
     headers (LSAT then L402), each with macaroon= and an lnbcrt invoice.
   - pay with lnget using lnd-buyer and assert a 200.
   - get the payment hash of the payment lnget just made. Not the invoice
     from the curl 402: lnget fetches its own challenge. Read it from
     lnget's output or token store (inspect what fields it exposes
     first), or from lnd-buyer's newest payment.
   - look that hash up on lnd-seller and assert the invoice is settled at
     25 sats. Match by hash only, never by invoice count.
   - fire challenges past the old default of 10 and assert no 429.
7. Save the raw 402 response headers to docs/sample-402.txt. Note in
   decisions.md anything that differs from what decisions.md predicted.

Stop and show me the output of check-phase1.sh.
```

**Move on when:** `curl -i` on `/v1/docs/{doc_id}` returns 402 with an
invoice, `lnget --max-cost 100` on the same URL returns the JSON, the
invoice for the hash lnget paid is settled at 25 sats on the seller node,
and more than 10 challenges in a row return 402, not 429.

**If stuck:**
- No open channel by the end of the day: create the two-node network with
  Polar (a desktop tool for local Lightning networks) and point Aperture at it.
- Aperture cannot reach lnd: check the `network` value, then the macaroon
  directory path, then that the lnd certificate covers the hostname Aperture uses.
- lnget fails but curl shows a good 402: check lnget's network and macaroon path.

Commit, then start a fresh session for phase 2.
