// The page's panels: steps, search results, budget, ledger, answer, and the
// connection badge. Shared by the live page (App.tsx, fed by the agent's
// SSE stream) and the replay page (Replay.tsx, fed by a recorded log), so
// both render one View through the same code.
import { useEffect, useRef, useState } from "react";
import { rowState, shortHash, type FeedItem, type LedgerRow, type View } from "./reduce.ts";
import type { Conn } from "./stream.ts";

/** The three columns for one task. `live`: more events may still arrive. */
export function Board({ view, live }: { view: View; live: boolean }) {
  return (
    <main className="grid">
      <section className="panel steps">
        <h2>Agent · steps</h2>
        <Steps feed={view.feed} node={view.node} running={live} />
      </section>
      <section className="panel results">
        <h2>Agent · search results, buy or skip</h2>
        <Results view={view} live={live} />
      </section>
      <section className="side">
        <BudgetMeter view={view} />
        <Ledger rows={view.ledger} />
        <Answer view={view} live={live} />
      </section>
    </main>
  );
}

export function Brand() {
  return (
    <div className="brand">
      <span className="logo" aria-hidden>⚡</span>
      <div>
        <div className="name">L402 agent market</div>
        <div className="sub">An AI agent buys notes over Lightning · regtest, no real funds</div>
      </div>
    </div>
  );
}

// -- connection ---------------------------------------------------------------

export function ConnBadge({ conn }: { conn: Conn }) {
  const [cls, text] = ((): [string, string] => {
    switch (conn.state) {
      case "idle": return ["muted", "No task"];
      case "connecting": return ["muted", "Connecting…"];
      case "live": return ["ok", "Live"];
      case "reconnecting": return ["warn", `Connection lost · retrying${conn.inSeconds ? ` in ${conn.inSeconds}s` : ""}`];
      case "replaying": return ["ok", "Replaying"];
      case "finished": return ["muted", "Finished"];
      case "lost": return ["bad", "Task lost"];
    }
  })();
  return (
    <div className={`conn ${cls}`} role="status">
      <span className="dot" /> {text}
      {conn.state === "lost" && <div className="conn-why">{conn.why}</div>}
    </div>
  );
}

// -- agent: steps -------------------------------------------------------------

const KIND_LABEL: Record<FeedItem["kind"], string> = {
  start: "START", plan: "PLAN", search: "SEARCH", shortlist: "SHORTLIST", buy: "BUY", skip: "SKIP",
  paid: "PAID", refused: "REFUSED", failed: "FAILED", error: "ERROR", report: "ANSWER", end: "DONE",
};
const NODE_LABEL: Record<string, string> = {
  plan: "Planning searches", search: "Searching (free)", decide: "Deciding: buy or skip",
  buy: "Paying over Lightning", report: "Writing the answer",
};

export function Steps({ feed, node, running }: { feed: FeedItem[]; node: string | null; running: boolean }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Braces matter: newer browsers return a Promise from scrollIntoView,
    // and an effect may only return a cleanup function.
    end.current?.scrollIntoView({ block: "end" });
  }, [feed.length]);
  return (
    <div className="scroll">
      {feed.length === 0 && <p className="placeholder">Waiting for the first event…</p>}
      <ol className="feed">
        {feed.map((f) => (
          <li key={f.seq} className={`feed-item k-${f.kind}`}>
            <span className="tag">{KIND_LABEL[f.kind]}</span>
            <div>
              <div className="ftitle">{f.title}</div>
              {f.reason && <div className="freason">{f.reason}</div>}
            </div>
          </li>
        ))}
      </ol>
      {running && node && (
        <div className="now">
          <span className="spinner" aria-hidden /> {NODE_LABEL[node] ?? node}…
        </div>
      )}
      <div ref={end} />
    </div>
  );
}

// -- agent: search results with buy or skip ----------------------------------

const ICON: Record<string, string> = {
  bought: "✓", reused: "✓", buying: "…", skipped: "✕", refused: "⛔", failed: "!",
  waiting: "…", "not-reached": "–", "not-reviewed": "–",
};

export function Results({ view, live }: { view: View; live: boolean }) {
  const docs = view.docOrder.map((id) => view.docs[id]).filter(Boolean);
  // While the task runs, keep the row just decided in view, as the steps
  // column does with its latest step.
  const latest = docs.reduce<string | null>(
    (best, d) => (d.decision && (!best || d.decision.seq > (view.docs[best].decision?.seq ?? 0)) ? d.doc_id : best),
    null,
  );
  const rowRefs = useRef(new Map<string, HTMLLIElement>());
  const running = live;
  useEffect(() => {
    if (running && latest) rowRefs.current.get(latest)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [latest, running, view.lastSeq]);
  if (docs.length === 0) {
    return (
      <p className="placeholder">
        {live ? "Searching… each result appears here with the agent's decision and reason." : "No search results."}
      </p>
    );
  }
  const states = docs.map((d) => ({ d, s: rowState(d, view, live) }));
  const n = (...keys: string[]) => states.filter((x) => keys.includes(x.s.key)).length;
  return (
    <div className="scroll">
      <div className="tally">
        <span className="t-bought">✓ {n("bought", "reused")} bought</span>
        <span className="t-skipped">✕ {n("skipped")} skipped</span>
        {n("refused") > 0 && <span className="t-refused">⛔ {n("refused")} refused by the wallet</span>}
        {n("not-reviewed", "not-reached") > 0 && <span className="t-muted">{n("not-reviewed", "not-reached")} not decided</span>}
        <span className="t-muted">· {docs.length} search results</span>
      </div>
      <ul className="rows">
        {states.map(({ d, s }) => (
          <li
            key={d.doc_id}
            className={`row s-${s.key}`}
            ref={(el) => {
              if (el) rowRefs.current.set(d.doc_id, el);
              else rowRefs.current.delete(d.doc_id);
            }}
          >
            <div className={`verdict v-${s.key}`}>
              <span className="vicon" aria-hidden>{ICON[s.key]}</span>
              {s.label}
            </div>
            <div className="doc">
              <div className="dtitle">{d.title}</div>
              {d.summary && <div className="summary">{d.summary}</div>}
              <div className="reason">
                <span className="why">{d.decision ? "Why" : "Status"}</span>
                <span>{s.reason}</span>
              </div>
              {s.note && <div className={`note n-${s.key}`}>{s.note}</div>}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

// -- budget -------------------------------------------------------------------

export function BudgetMeter({ view }: { view: View }) {
  const b = view.budget;
  const r = view.refusal;
  if (!b) {
    return (
      <section className="panel budget">
        <h2>Budget</h2>
        <p className="placeholder">The budget appears when the task starts.</p>
      </section>
    );
  }
  const pct = b.total > 0 ? Math.min(100, (b.spent / b.total) * 100) : 0;
  return (
    <section className={`panel budget ${r ? "has-refusal" : ""}`}>
      <h2>Budget</h2>
      <div className="figures">
        <span className="spent">{b.spent}</span>
        <span className="of">of {b.total} sats spent</span>
        <span className="left">{b.remaining} sats left</span>
      </div>
      <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={b.total} aria-valuenow={b.spent} aria-label="Sats spent">
        <div className="fill" style={{ width: `${pct}%` }} />
      </div>
      <div className="caps">At most {b.perRequest} sats per payment · each note costs 25 sats</div>
      {r && (
        <div className="refusal" role="alert">
          <div className="rhead">⛔ Payment refused by the wallet</div>
          <div>
            The agent chose to buy <b>{r.title}</b>, but {r.price ? `${r.price} sats` : "its price"} did not fit: only{" "}
            {r.remaining} of {b.total} sats were left. No money moved, and the agent answered from what it already had.
          </div>
          <div className="rraw">{r.reason}</div>
        </div>
      )}
    </section>
  );
}

// -- ledger -------------------------------------------------------------------

const STATUS_TEXT: Record<LedgerRow["status"], string> = {
  paid: "Paid",
  "paid-not-delivered": "Paid, not delivered",
  "token-reused": "Token reused",
  refused: "Refused, not paid",
};

export function Ledger({ rows }: { rows: LedgerRow[] }) {
  const [copied, setCopied] = useState<string | null>(null);
  const copy = (h: string) => {
    void navigator.clipboard?.writeText(h).then(() => {
      setCopied(h);
      setTimeout(() => setCopied(null), 1200);
    });
  };
  return (
    <section className="panel ledger">
      <h2>Ledger</h2>
      {rows.length === 0 ? (
        <p className="placeholder">No payments yet.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Note</th>
              <th className="num">Sats</th>
              <th>Status</th>
              <th>Payment hash</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.seq} className={`l-${r.status}`}>
                <td className="lnote" title={r.doc_id}>{r.title}</td>
                <td className="num">
                  {r.status === "refused" ? <s>{r.amount_sats}</s> : r.amount_sats}
                  {r.fee_sats > 0 && <span className="fee"> +{r.fee_sats} fee</span>}
                </td>
                <td><span className={`pill p-${r.status}`}>{STATUS_TEXT[r.status]}</span></td>
                <td className="hash">
                  {r.payment_hash ? (
                    <button
                      className="hashbtn"
                      title={`${r.payment_hash}\n(click to copy)`}
                      data-payment-hash={r.payment_hash}
                      onClick={() => copy(r.payment_hash!)}
                    >
                      {copied === r.payment_hash ? "copied" : shortHash(r.payment_hash)}
                    </button>
                  ) : (
                    "—"
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

// -- answer -------------------------------------------------------------------

export function Answer({ view, live }: { view: View; live: boolean }) {
  const rep = view.report;
  return (
    <section className="panel answer">
      <h2>{rep ? `Answer · from ${rep.bought} bought note${rep.bought === 1 ? "" : "s"}` : "Answer"}</h2>
      {rep ? (
        <div className="scroll answer-text">{rep.answer}</div>
      ) : (
        <p className="placeholder">{live ? "The agent writes the answer once it has bought what it needs." : "No answer."}</p>
      )}
    </section>
  );
}
