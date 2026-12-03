// Print the page's ledger rows and result rows for a task's events, as JSON.
//
//   node web/scripts/ledger.ts events.jsonl
//
// events.jsonl: one agent event per line (the SSE `data:` payloads). Uses
// the page's own reducer, so the check script tests exactly the rows the
// page shows, with their full payment hashes.
import { readFileSync } from "node:fs";
import { reduceAll, rowState, type AgentEvent } from "../src/reduce.ts";

const file = process.argv[2];
if (!file) {
  console.error("usage: node web/scripts/ledger.ts <events.jsonl>");
  process.exit(2);
}
const events = readFileSync(file, "utf8")
  .split("\n")
  .filter((l) => l.trim())
  .map((l) => JSON.parse(l) as AgentEvent);
const view = reduceAll(events);

console.log(
  JSON.stringify(
    {
      status: view.status,
      budget: view.budget,
      ledger: view.ledger.map(({ doc_id, title, amount_sats, fee_sats, payment_hash, paid, status }) => ({
        doc_id, title, amount_sats, fee_sats, payment_hash, paid, status,
      })),
      results: view.docOrder.map((id) => {
        const d = view.docs[id];
        const s = rowState(d, view);
        return { doc_id: id, title: d.title, summary: d.summary, state: s.key, label: s.label, reason: s.reason, decided: !!d.decision };
      }),
    },
    null,
    2,
  ),
);
