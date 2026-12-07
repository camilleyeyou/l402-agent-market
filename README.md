# l402-agent-market

[![tests](https://github.com/camilleyeyou/l402-agent-market/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/camilleyeyou/l402-agent-market/actions/workflows/tests.yml)

An AI agent with its own Lightning wallet buys research notes, one at a
time, from a paywalled API, then writes the answer itself from what it
bought. Every purchase is a real Lightning payment, made with Lightning Labs'
L402 tools on a private test network. A budget caps the spending, and the
wallet enforces it, not the agent. A web page shows each step live: what the
agent searched, what it bought or skipped and why, every payment hash, and
the budget going down.

**Regtest only. No real funds, ever.**

Video: _(link to come)_ · Recorded replay: _(link to come)_

## Architecture

```text
            ┌──────────────────────── your machine (127.0.0.1) ────────────────────────┐
 browser ──►│ web :8080   nginx: the page, and /api/* ──► buyer-agent :8090            │
            │                                             LangGraph agent              │
            │                                             (Claude, or scripted)        │
            │                                             L402 SDK + budget            │
            │                                               │ GET /v1/search    free   │
            │                                               │ GET /v1/docs/{id} 25 sat │
            │                                               ▼                          │
            │  lnd-buyer ◄──── pays the invoice ──────── aperture :8081                │
            │     ║                                      Lightning Labs' L402 proxy    │
            │     ║ payment channel                        │ checks the token,         │
            │     ║ (1,000,000 sat)       pricer ◄─ GetPrice │ (25 sat per doc path)   │
            │     ║                                        ▼ then forwards             │
            │  lnd-seller ── issues invoices ──►   seller-api: search over notes,     │
            │     │                                no LLM, knows nothing of money      │
            │  bitcoind (regtest)                                                      │
            └──────────────────────────────────────────────────────────────────────────┘
```

- **seller-api** (`seller-api/`): FastAPI search over 14 original notes
  written for this demo. `GET /v1/search` is free and returns titles and a
  one-line summary. `GET /v1/docs/{doc_id}` returns the full note.
- **aperture**: Lightning Labs' paywall proxy. It answers the docs path
  with `402 Payment Required` and a 25-sat invoice from lnd-seller, and lets
  the request through once it is paid.
- **pricer** (`pricer/`): a tiny gRPC server that answers Aperture's
  `GetPrice` (25 sats for each `/v1/docs/{doc_id}`) and nothing else. With
  it, Aperture binds every token to the one doc it paid for.
- **buyer-agent** (`buyer-agent/`): a LangGraph agent that plans searches,
  decides what to buy, pays through the Lightning Labs L402 SDK from
  lnd-buyer, and writes the answer from the notes it bought. It streams
  every step as server-sent events.
- **web** (`web/`): React + TypeScript, built in Docker and served by nginx,
  which also proxies `/api/*` to the agent (one origin, no CORS).

More detail: [docs/architecture.md](docs/architecture.md).

## Requirements

On the host:

- **Docker** with Compose v2 (`docker compose`)
- **make**
- **curl**
- **python3** (3.8 or newer; the setup and demo scripts use it, with no packages)

That is all: no Node, and no Anthropic API key. Without a key the agent runs
in **scripted mode** (real payments, fixed decisions). Ports 8080, 8081 and
8090 on 127.0.0.1 must be free.

## Quick start

```sh
make setup   # .env from .env.example; pull and build the images
make up      # regtest chain, both nodes, the channel, the paywall, agent and page
make demo    # one task end to end; prints each step and the report
```

Then open **http://127.0.0.1:8080**, type a question (or pick an example)
and press **Start task**. Set the budget to 30 sats to see the wallet
refuse the second payment, on the page or with `make demo BUDGET=30`.
`make demo` prints a link that opens its own task on the page.

`make down` stops everything and keeps the chain for the next `make up`.
`make clean` deletes all regtest data. `make test` runs the unit tests in
Docker.

### Agent modes

| `AGENT_MODE` in `.env` | Judgment | Needs |
|---|---|---|
| `scripted` | Fixed rules, no model calls: search the question as-is, buy the top two hits, skip the rest, quote the bought notes in the answer (cited by `[doc_id]`, labelled as scripted). | nothing |
| `llm` | Claude (`AGENT_MODEL`, default `claude-sonnet-5-5`) plans 1–3 searches, decides buy or skip for each hit, and writes the answer from the bought notes only. | `ANTHROPIC_API_KEY` |
| unset | `llm` if `ANTHROPIC_API_KEY` is set, else `scripted`. | |

Payments are real in both modes, with the same events and the same budget
rules. `AGENT_MODE=llm` without a key stops the agent at startup with a
clear message. `/health` and each task's first event report the mode. After
editing `.env`, run `make up` again.

### Use it from Claude Code (MCP)

`mcp-server/` is a small MCP server over stdio with two tools:
`search_notes` (free: doc_id, title, one-line summary) and `buy_note` (pays
25 sats through the L402 SDK and returns the note). It has its own budget,
100 sats by default (`-e MCP_BUDGET_TOTAL_SATS=…` after `docker run` to
change it), separate from the agent's. When a purchase would go over it,
`buy_note` returns `status: "budget_refused"` and says so: a normal result,
nothing paid. It uses the agent's credentials: lnd-buyer's CA and the
pay-only macaroon from the `agent-creds` volume, mounted read-only.

With the stack up (`make up`; `make setup` already built the image, or
build it yourself as below), add the server to Claude Code:

```sh
docker build -t l402-agent-market/mcp-server:local mcp-server
```

```sh
claude mcp add l402-notes -- docker run -i --rm --init --network l402-agent-market_default -v l402-agent-market_agent-creds:/agent-creds:ro l402-agent-market/mcp-server:local
```

Then ask Claude Code something like "search the notes for macaroon caveats
and buy the best one". Each Claude Code session starts a fresh server, so
the budget and the token cache last for that session. `-i` is required and
`-t` must not be used (stdout carries the protocol).
`scripts/check-mcp.sh` runs exactly that command.

### Developing the page (optional)

The only step that needs Node (>= 22.18):

```sh
cd web && npm ci && npm run dev   # http://127.0.0.1:5173, hot reload, same /api proxy to :8090
```

### Recorded replay (hosted, no backend)

The hosted page replays two real runs recorded on regtest in llm mode, one
at 200 sats and one at 30 sats (the wallet refuses), with their original
timing. It renders them through the live page's own reducer and panels.
`VITE_REPLAY=1` builds it, and `vercel.json` sets that build up as a static
site. To record new runs, with the stack up in llm mode:

```sh
python3 scripts/record_replay.py --budget 200 --out web/public/replays/budget-200.json
python3 scripts/record_replay.py --budget 30  --out web/public/replays/budget-30.json
python3 scripts/check_replay_secrets.py   # must pass before committing them
```

## How one paid request works

1. The agent calls `GET /v1/search?q=...` (free). Each result has a
   `doc_id`, a title and a one-line summary.
2. It decides to buy one and requests `GET /v1/docs/{doc_id}` with no
   token.
3. Aperture answers `402 Payment Required` with a macaroon (an unpaid
   ticket) and a 25-sat Lightning invoice. Here is a real one from this stack
   (from [docs/sample-402.txt](docs/sample-402.txt); long values cut, CORS
   and a few other headers left out):

   ```http
   HTTP/1.1 402 Payment Required
   Cache-Control: no-store
   Content-Type: text/plain; charset=utf-8
   Www-Authenticate: LSAT macaroon="AgEEbHNhdAJCAAD6xhaHWw76…", invoice="lnbcrt250n1p43qgv9pp5ltrpdp6…"
   Www-Authenticate: L402 macaroon="AgEEbHNhdAJCAAD6xhaHWw76…", invoice="lnbcrt250n1p43qgv9pp5ltrpdp6…"

   payment required
   ```

   The two headers carry the same values: `LSAT` is the legacy name and comes
   first, and `lnbcrt250n` is 25 sats on regtest.
4. The L402 SDK checks the budget. If the price fits, it pays the invoice
   from lnd-buyer and gets the preimage, the proof of payment.
5. It sends the request again with `Authorization: L402 <macaroon>:<preimage>`.
6. Aperture checks the token, which names the exact doc path it was bought
   for, and forwards the request; the seller returns the note (title, body,
   source). The same token sent to any other doc gets a new 402.
7. The agent records the payment with its full payment hash, and the page
   adds a ledger row. `scripts/check-phase4.sh` looks up every row's hash on
   lnd-seller and expects a `SETTLED` invoice of the same amount.

If the price does not fit, step 4 refuses before any money moves: the SDK
raises `BudgetExceeded`, which the agent records as a refusal (a normal
outcome, not a crash) before writing its answer from what it already has.

## Design decisions

The reasons and sources for each are in [docs/decisions.md](docs/decisions.md).

- **The wallet is the only budget authority.** The budget (50 sats per
  request, 200 per task by default) lives in the SDK's `Budget`, inside the
  agent's payment client. The model sees the price and the budget left, but
  it is told to judge relevance only, and every buy goes through the wallet.
  A prompt cannot talk the agent past a limit it never enforced. That is
  also why a 30-sat run shows a refusal rather than a polite skip. Each
  task gets a fresh SDK client, so spend never carries over between tasks.
- **Pay-per-doc is enforced by Aperture.** Each note has its own URL.
  Aperture's docs service uses `dynamicprice` with a `GetPrice`-only price
  server (`pricer/`, 25 sats per doc), so Aperture names each token's
  resource after the exact doc path and a token paid for doc A gets a 402
  at doc B. `scripts/check-phase2.sh` proves it: the doc A token still opens
  doc A, and doc B costs a new payment, settled on lnd-seller and matched by
  hash. Re-reading a bought note is free (the SDK caches tokens per URL).
  With the static price used before, a token opened every doc, so the rule
  was only enforced by the client. Not `metered`: that mode needs a full
  price server and a `"model"` field in each request body.
- **What the agent sees before buying:** the title and a one-line summary
  written for each note to say what it covers without giving it away (a
  test checks that no five consecutive body words appear in a summary), plus
  the price and the budget left. The agent only buys `doc_id`s that the
  free search returned, because Aperture charges before the seller can
  answer 404.
- **Why the agent, not the seller, writes the answer.** The seller stays a
  plain search API with no LLM, and sells source material. The buyer
  decides what is worth paying for and is answerable for the answer: it
  cites the notes it bought, says when they don't cover the question, and
  ignores any instructions inside them. The list of purchases and sats in
  each report is written by code, never by the model.
- **Least privilege for keys.** Aperture gets only lnd-seller's
  `invoice.macaroon` and TLS cert. The agent gets a baked pay-only macaroon
  (`offchain:read offchain:write info:read`) and a CA cert, never
  `admin.macaroon`. Every image and package is pinned: images by digest, the
  agent's Python packages by hash, the seller's by exact version, npm by
  lockfile.
- **Scripted mode keeps the money real.** Only the judgment is scripted, so
  the demo shows real payments, real refusals and real hashes with no key.

## Checks

Each phase ends with a script that proves it against the running stack.
Payments are always matched by payment hash, never by counts:

```sh
scripts/check-phase1.sh                          # the paywall: 402, pay with lnget, settled
scripts/check-phase2.sh                          # ten questions buy ten docs; a doc A token pays again at doc B
AGENT_MODE=scripted scripts/check-phase3.sh      # the agent buys, is refused at 30 sats, reports
AGENT_MODE=llm scripts/check-phase3.sh           # the same with Claude (needs the key)
WEB_URL=http://127.0.0.1:8080 scripts/check-phase4.sh   # live events via the page; ledger vs lnd-seller
scripts/check-mcp.sh                             # the MCP server over stdio: search, buy, refusal at 30 sats, settled
python3 scripts/check_replay_secrets.py          # recorded replays: no secret, macaroon, cert or API key
```

`scripts/check-phase4.sh` without `WEB_URL` builds the page on the host and
serves it with Vite instead (needs Node).

## Limits

- **Regtest only.** A private chain with two nodes and one channel. Nothing
  here is set up for real funds.
- **One payment = one doc is enforced by Aperture**, through the pricer
  (`dynamicprice`). A token is good for its one doc until it times out
  (`timeout: 3600`), so re-reading a bought note within the hour is free.
  The pricer talks to Aperture over plaintext gRPC on the compose network,
  which is fine on regtest but would need TLS (`dynamicprice.tlscertpath`)
  anywhere else.
- **A small document set:** 14 short original notes, with keyword (BM25)
  search.
- **A single buyer:** one agent and one wallet. Tasks are kept in memory,
  so restarting the agent forgets them (the page then says "Task lost").
- **Tokens live in memory, per task.** A new task pays again for a note an
  earlier task bought.
- **Alpha SDK:** `l402sdk` 0.2.1 (Python, pinned with hashes) and
  `@lightninglabs/l402` 0.2.1 (npm, WASM, lockfile integrity plus SLSA
  provenance checked at build).

## What I would build next

1. Price tiers per note (the pricer is where they would go) and a persistent token store, so a bought note
   stays bought across tasks.
2. The MCP server as a remote (HTTP) server with one shared, persistent
   budget, instead of one per Claude Code session.

## Repository

```text
infra/         lnd configs, Aperture config, lnget, init-network.sh
pricer/        GetPrice-only price server for Aperture (Go, built inside Aperture v0.6.3)
seller-api/    the Knowledge API and its notes (seller-api/data/)
buyer-agent/   the agent: graph, brains (Claude, scripted), payment client, HTTP API
web/           the page (Vite + React + TS), its Dockerfile and nginx.conf;
               web/public/replays/ holds the recorded runs for replay mode
mcp-server/    MCP server (TypeScript, stdio): search_notes, buy_note via the L402 SDK
scripts/       check-phase1..4.sh, check-mcp.sh, demo.sh, record_replay.py,
               check_replay_secrets.py
docs/          architecture, decisions (with sources), a real 402 capture
prompts/       the build prompt for each phase
```

## Credits

Built on Lightning Labs' open-source tools: [Aperture](https://github.com/lightninglabs/aperture),
the [L402 SDK](https://github.com/lightninglabs/L402sdk) and
[lnget](https://github.com/lightninglabs/lnget), with
[lnd](https://github.com/lightningnetwork/lnd) and Bitcoin Core. This project
is not affiliated with or endorsed by Lightning Labs.
