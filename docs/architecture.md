# Architecture

Three parts run on a private test network (regtest): a seller, a buyer and a screen.

- **Seller.** A small Knowledge API over a document set (original
  notes written for this demo, in `seller-api/data/`). It does search only, with no LLM:
  free search returns titles and previews, and a paid endpoint returns one
  full note. It knows nothing about payments. Aperture, Lightning Labs'
  paywall proxy, sits in front of it and acts as the cashier.
- **Buyer.** A research agent with its own Lightning wallet and a fixed sats
  budget. It reads free previews, decides which docs to buy, pays, and
  writes the answer itself from the docs it bought.
- **Screen.** A web page that shows the agent's steps, each payment, and the
  budget going down.
- **Money.** Two Lightning nodes (one per side) joined by a payment channel,
  on a local Bitcoin test chain. Nothing touches real funds.

## One paid request, step by step

1. The agent calls `GET /v1/search?q=` and gets a title, a short preview and
   a `doc_id` for each result.
2. It decides one result is worth buying and requests
   `GET /v1/docs/{doc_id}`, with no token.
3. Aperture replies `402 Payment Required` with two `WWW-Authenticate`
   headers, `LSAT ...` and then `L402 ...`, each carrying the same macaroon
   (an unpaid ticket, base64) and Lightning invoice.
4. The L402 SDK checks the budget. If the price fits, it pays the invoice from
   the buyer's node and receives the preimage (the proof of payment).
5. The SDK repeats the request with the header
   `Authorization: L402 <macaroon>:<preimage>`.
6. Aperture verifies the token and forwards the request. The Knowledge API
   returns the full note: title, body, source.
7. The agent records the purchase, including the full payment hash. The
   screen updates the ledger and the budget meter.
8. Once it has bought what it needs (or the budget says no), the agent
   writes the answer from the bought docs and says so if they don't
   answer the question.

If the price does not fit the budget, step 4 refuses before any payment is
sent. The SDK raises `ValueError("BudgetExceeded: ...")`. Our real
`PaymentClient` turns that into a typed refusal, and the agent works with
what it already has.

### How pay-per-doc works

One payment buys one doc. The SDK caches each token under the exact URL it
paid for, so every new `/v1/docs/{doc_id}` URL gets a fresh 402 and a fresh
25-sat payment. Fetching a doc already bought reuses the cached token for
free. In phases 1–4 Aperture used a static price, which binds a token to
the service, not the path, so the rule was enforced by the client only:
phase 2 measured that a token paid for doc A opened doc B (HTTP 200, no new
payment). Since phase 5 stretch 1 it is enforced by Aperture: the docs
service uses `dynamicprice` with `pricer/`, a `GetPrice`-only price server
(25 sats per doc path), so each token names its exact doc path, and a doc A
token gets a 402 at doc B (`check-phase2.sh` now asserts a new, settled
payment for doc B). Either way, one payment buys one doc. Details and
sources are in `docs/decisions.md`.

### Payment boundary in the buyer

The agent never calls the SDK directly. It uses a small `PaymentClient`
interface with two implementations:

- **Real:** wraps `l402.L402Client` (lnd-buyer over gRPC). It runs the
  blocking calls with `asyncio.to_thread` and maps `BudgetExceeded` to a
  typed refusal.
- **Fake:** an in-memory version for unit tests and CI.

One `PaymentClient` (so one SDK budget and token cache) per task. The agent
reaches lnd-buyer with only `ca.pem` and a baked pay-only macaroon
(`offchain:read`, `offchain:write`, `info:read`) from the read-only
`agent-creds` volume. lnd-buyer's TLS cert is CA-signed because the SDK's
rustls client rejects lnd's self-signed CA cert (see `docs/decisions.md`,
phase 3).

### Agent graph and API

LangGraph nodes: `plan` (Claude picks 1–3 search queries) → `search` (free
`/v1/search`) → `decide` (buy or skip, one-line reason, per candidate) ⇄
`buy` (`/v1/docs/{doc_id}` through `PaymentClient`) → `report` (Claude
writes the answer from the bought docs only; code appends what was bought
and the sats spent). A budget refusal ends buying and goes to `report`.

`POST /tasks` starts a task; `GET /tasks/{id}/events` streams its JSON
events over SSE (schema in `buyer-agent/agent/events.py`). The agent
listens on `127.0.0.1:8090`.

## Stack

| Part | Choice |
| --- | --- |
| Paywall | Aperture (github.com/lightninglabs/aperture), image pinned at `v0.6.3` by digest |
| Payment client | L402 SDK (github.com/lightninglabs/L402sdk), PyPI `l402sdk==0.2.1`, hash-pinned |
| Manual testing | lnget, from github.com/lightninglabs/lightning-agent-tools |
| Test network | bitcoind + two lnd nodes on regtest, in Docker Compose |
| Knowledge API | Python, FastAPI, a small search index, no LLM |
| Agent | Python, LangGraph, a Claude model through the Anthropic API; payments via `PaymentClient` |
| Screen | React + TypeScript (Vite), live updates over server-sent events |
| Price server | `pricer/`: a GetPrice-only `pricesrpc` server (Go, built inside Aperture v0.6.3) so Aperture binds each token to one doc path |
| Stretch 2 | A small TypeScript MCP server exposing the paid API as one tool |

## Aperture settings that matter

- `authenticator.network: "regtest"`.
- Aperture reads only `invoice.macaroon` (plus `tls.cert`) from lnd-seller.
  Mount just those files read-only.
- `challengeratelimit` is set explicitly. The built-in default, 10 challenges
  per hour per client network, applies even when the key is omitted, and a
  demo run would hit it.
- The paid service matches `^/v1/docs/.*$`. `/health` and `/v1/search` are free.
- The paid service sets `dynamicprice.enabled: true` (`grpcaddress:
  pricer:10010`, `insecure: true`), not `metered`. Its `price` key would be
  ignored, so it is gone. The pricer must never answer 0, because Aperture
  serves a 0-price request for free; it answers 25 for
  `^/v1/docs/[A-Za-z0-9][A-Za-z0-9._-]*$` and a gRPC error (HTTP 500, no
  invoice) for anything else.

## Checks match on payment hashes

Every check script ties a payment to a settled invoice on lnd-seller by
payment hash, never by counting invoices or comparing totals. Earlier phases
and reruns leave settled invoices behind, so counts and totals drift.

## Repo layout

```
l402-agent-market/
  README.md
  CLAUDE.md
  Makefile                 # make setup | up | demo | down | test | clean
  .github/workflows/tests.yml  # CI: pricer, seller, agent and MCP unit tests; e2e in scripted mode (+ check-mcp)
  docker-compose.yml       # bitcoind, lnd-seller, lnd-buyer, pricer, aperture, api, agent, web
  .env.example
  infra/
    aperture/aperture.yaml
    scripts/init-network.sh   # mine blocks, fund buyer, open channel, creds
    scripts/buyer-tls.sh      # CA-signed TLS cert for lnd-buyer (the SDK needs it)
  seller-api/              # FastAPI: /v1/search (free), /v1/docs/{doc_id} (paid)
    app/
    data/                  # original notes written for this demo, at least 12
    tests/
  buyer-agent/             # LangGraph agent + event stream
    requirements.in / requirements.txt   # full hashed lock (lock.sh)
    requirements-l402.txt            # l402sdk==0.2.1, hash-pinned (the lock must match it)
    requirements-l402-langchain.txt  # l402sdk-langchain==0.2.1, hash-pinned, not used
    lock.sh                  # regenerate the lock; --check verifies the l402sdk hashes
    agent/                   # payment.py, llm.py, scripted.py, graph.py, events.py, server.py
    tests/
  web/                     # React + TypeScript screen; Dockerfile + nginx.conf serve it on :8080
                           # (/api proxied to the agent); npm run dev -> :5173 for development
  pricer/                  # GetPrice-only pricesrpc server for Aperture (stretch 1)
  mcp-server/              # stretch 2: MCP server (stdio): search_notes, buy_note via the npm L402 SDK
  prompts/                 # one build prompt per phase
  docs/
    architecture.md
    decisions.md           # token reuse choice, budget rules, what was verified
    sample-402.txt         # real 402 captured in phase 1
```
