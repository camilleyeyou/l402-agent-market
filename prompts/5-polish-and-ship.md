# Phase 5: polish and ship (day 4)

```text
Build phase 5: make it easy for a stranger to run.

1. Makefile: setup, up, demo, down, test. `make demo` runs one task end
   to end and prints the report.
2. Scripted agent mode (required): AGENT_MODE=scripted, so `make demo`
   runs with no Anthropic key.
   - A ScriptedBrain implementing the existing Brain interface (plan,
     decide, write_answer) with fixed decisions and no model calls:
     search the question as-is, buy the top two search hits, skip the
     rest with a one-line reason, and write the answer from the bought
     notes (cited by [doc_id], labelled as scripted, no outside text).
   - Payments stay real: RealPaymentClient, same events, same budget
     rules. decide must not pre-empt the wallet, so a 30-sat run still
     shows the BudgetExceeded refusal.
   - Mode selection: an explicit AGENT_MODE (scripted | llm) wins;
     unset means llm when ANTHROPIC_API_KEY is set, else scripted.
     AGENT_MODE=llm without a key fails at startup with a clear message.
     task_started and /health report the mode.
   - Document AGENT_MODE in .env.example and the README quick start.
   - Unit tests for ScriptedBrain and mode selection; check-phase3.sh
     passes in both modes (scripted needs no key).
3. README: one-paragraph pitch, diagram, quick start, how a paid request
   works (use docs/sample-402.txt), design decisions, limits, next steps.
4. GitHub Actions workflow running the unit tests from phases 2 and 3
   (seller endpoint tests and agent tests with FakePaymentClient; no
   Lightning node needed).
5. Run through the README on a clean clone and fix every step that fails.

Only if everything above passes, stretch items in this order:

Stretch 1, capped at half a day: pricer/, a gRPC server that implements
only GetPrice from Aperture's pricesrpc and returns 25 for every
/v1/docs/{doc_id} path. Turn on dynamicprice.enabled (not metered) for
the docs service so Aperture binds each token to its exact doc path. One
payment still buys one doc, as with the static price; the server now
enforces it instead of the client. Read
pricesrpc/*.proto and the dynamicprice keys in the pinned v0.6.3
sample-conf.yaml first. Rerun the phase 2 doc A -> doc B check: it must
now fail with 402. Record the result in decisions.md. If it is not done
in half a day, revert to the static price and note why.

Stretch 2: mcp-server/, a small TypeScript MCP server with one tool,
ask_knowledge_api, that pays through the L402 SDK with its own small
budget. Document how to add it to Claude Code.
```

**Done when:** a friend, or a fresh machine, gets the demo running from the
README alone, with no Anthropic key (scripted mode, real payments).

## README outline

1. One-sentence pitch and the video link.
2. Architecture diagram.
3. Quick start: three commands.
4. How one paid request works, with the real captured 402 response.
5. Design decisions: budget rules, how pay-per-doc is enforced, what the
   agent sees before buying, and why the agent (not the seller) writes
   the answer.
6. Limits: regtest only, small document set, single buyer, and whether
   pay-per-doc is enforced by the server (pricer) or only the client.
7. What I would build next.
8. Credits: built on Lightning Labs' open-source tools; not affiliated.

## If time runs short

Cut in this order: MCP server, pricer (keep the static price and say so
under Limits), extra price tiers, visual polish.
Never cut the budget refusal, the scripted mode or the README.
