# Phase 3: the buyer agent (day 2 afternoon to day 3 morning)

```text
Build phase 3: the buyer agent. It buys docs and writes the answer itself.

1. Read docs/decisions.md question 2 first, then the installed package
   source. Install l402sdk from buyer-agent/requirements-l402.txt
   (hash-pinned, imports as l402). Do not install "l402" (an unrelated
   package) or "l402-langchain" (does not exist). Use l402sdk-langchain
   only if it saves real code; if so, merge
   buyer-agent/requirements-l402-langchain.txt into a full hashed lock
   (e.g. uv pip compile --generate-hashes) and check those two hashes
   come through unchanged. Pin every other dependency with hashes too.
2. PaymentClient: a small interface of our own, used by the agent for
   every paid call. Define it with the result types it returns: a
   purchase (status, body, amount_sats, fee_sats, full payment_hash,
   paid or cached) and a budget refusal.
   - RealPaymentClient wraps l402.L402Client.with_lnd_grpc (lnd-buyer)
     with a Budget. SDK calls block, so it runs them with
     asyncio.to_thread. A ValueError whose text starts with
     "BudgetExceeded" becomes the typed refusal; any other error is
     re-raised.
   - FakePaymentClient: in memory, configurable price, budget and
     failures, same result types. Used by all unit tests.
3. LangGraph graph with nodes: plan, search, decide, buy, report.
   - search calls GET /v1/search (free).
   - decide returns buy or skip with a one-line reason, given the preview,
     the price and the budget left.
   - buy calls GET /v1/docs/{doc_id} through PaymentClient.
   - report writes the answer from the bought docs only, cites them,
     says so when they do not answer the question, and lists what was
     bought and the sats spent.
4. Budget from env: 50 sats per request, 200 sats total. A refusal is a
   normal event, not a crash: emit a refusal event and report with what
   the agent has.
5. Emit a JSON event for every step, decision, payment and budget change.
   Payment events carry doc_id, amount_sats, fee_sats and the full
   payment_hash (phase 4 matches the ledger to lnd-seller by hash).
   Expose POST /tasks and GET /tasks/{id}/events (server-sent events).
6. Unit tests with FakePaymentClient: happy path, budget refusal, paid
   endpoint down. No Lightning node needed.
7. scripts/check-phase3.sh: one run at 200 sats, one at 30 sats, both
   with RealPaymentClient on regtest. At least one real paid call: assert
   its payment_hash is settled at 25 sats on lnd-seller. Print both
   reports and the event log.
```

**Move on when:** one run buys at least two docs and ends with a report
built from them, listing what was bought and the sats spent, with each
payment hash settled on lnd-seller. A second run with a 30-sat total shows
the budget refusal and still ends with a sensible report.

**If stuck:** if the Python SDK fails in practice, write the buyer in
TypeScript with `@lightninglabs/l402-ai`. The agent logic and the
PaymentClient boundary stay the same.

Phases 1 to 3 are already a complete, showable demo. Commit, then start a
fresh session for phase 4.
