# Phase 4: the screen (day 3, afternoon)

```text
Build phase 4: the web page (Vite, React, TypeScript).

One page, three areas:
- Agent: a live list of steps and decisions, each with its reason.
- Ledger: one row per payment with doc, sats, status and a shortened
  payment hash (keep the full hash from the event for checks and a
  tooltip).
- Budget: a meter of sats spent against the total. Refusals are shown
  clearly, in words as well as colour.

A text box starts a task. Subscribe to the event stream. Handle
reconnects and an empty state. Keep it clean and readable: no component
library needed. It must read well in a screen recording at 1080p.

Add scripts/check-phase4.sh: run one task, take every ledger row's full
payment hash from the task's events, and assert each one matches a
settled invoice on lnd-seller with the same amount. Match by hash, never
by comparing totals: earlier phases leave settled invoices behind.
```

**Move on when:** events appear within about a second, and every ledger
row's payment hash matches a settled invoice of the same amount on the
seller node.

**If stuck:** if the day ends with no screen, skip polish. A plain page that
updates live is enough for the recording.

Commit, then start a fresh session for phase 5.
