# l402-agent-market

A demo where an AI agent buys documents from an L402-gated API over
Lightning and writes the answer itself.
Runs only on regtest. No real funds, ever.

## Parts
- infra/: docker-compose with bitcoind, lnd-seller, lnd-buyer, aperture
- seller-api/: FastAPI, search only, no LLM, over original notes written
  for this demo (seller-api/data/, no Lightning docs). GET /v1/search is free;
  GET /v1/docs/{doc_id} is paid (25 sats) and returns the full note
  (title, body, source). One payment = one doc.
- buyer-agent/: LangGraph agent that buys docs with the Lightning Labs L402
  SDK and writes the answer itself from the docs it bought. Install
  `l402sdk` from the hash-pinned buyer-agent/requirements-l402.txt (it
  imports as `l402`); never `pip install l402`, an unrelated package.
  Payments go through our PaymentClient interface (real + fake).
- web/: React + TypeScript page showing steps, payments, budget; a
  backend-free replay mode (VITE_REPLAY=1) plays recorded runs from
  web/public/replays/ through the same panels
- mcp-server/ (phase 5 stretch 2): TypeScript MCP server over stdio,
  search_notes + buy_note, paying with the npm L402 SDK
  (`@lightninglabs/l402`, WASM, LND REST) and the agent's pay-only creds.
  Its own budget (default 100 sats); a refusal is a normal tool result.
- pricer/ (phase 5 stretch 1): GetPrice-only pricesrpc server for Aperture;
  with dynamicprice it makes one payment = one doc enforced by Aperture

## Rules
- Payment pieces are Lightning Labs tools: Aperture, L402 SDK, lnget.
  Do not write a custom L402 implementation. A pricesrpc server that only
  answers GetPrice is Aperture's documented extension point, not a custom
  L402 implementation, and is allowed.
- Before using any Aperture config key or L402 SDK function, read the
  current README, sample-conf.yaml or package docs in that repo.
  Never invent keys or function names. If the docs are unclear, stop and ask.
- Pin every image and package version.
- No secrets in git. Macaroons and certs are read from mounted volumes.
  Aperture gets only lnd-seller's invoice.macaroon and tls.cert.
  The buyer agent gets only lnd-buyer's ca.pem and a baked pay-only
  macaroon (offchain:read, offchain:write, info:read), via agent-creds.
- Aperture config sets challengeratelimit explicitly. Its default of 10
  challenges per hour per client applies even when the key is omitted.
- L402 SDK calls block. The real PaymentClient runs them with
  asyncio.to_thread. A budget refusal is a ValueError whose text starts
  with "BudgetExceeded"; the real PaymentClient matches that text and
  returns a typed refusal, a normal outcome, not a crash.
- Check scripts match payments by payment hash, never by invoice counts
  or totals, so reruns and earlier phases don't break them.
- Every phase ends with a script or test that proves it works.
- Record each non-obvious choice in docs/decisions.md in two or three lines.

## Reference
- docs/architecture.md describes the parts, the paid request flow and the repo layout.
- docs/decisions.md records what was verified against source, with links.
- prompts/ holds one prompt per build phase. Work on one phase per session.
