// Turns the agent's event log into what the page shows.
//
// Pure and idempotent: events are applied in seq order and any event at or
// below the last seq seen is ignored, so a replay after a reconnect changes
// nothing. The event schema is in buyer-agent/agent/events.py.
//
// Only erasable TypeScript here (no enums), so Node can run this file as-is:
// scripts/check-phase4.sh derives the ledger rows with this same code.

export type AgentEvent = {
  seq: number;
  ts: number;
  task_id: string;
  type: string;
  [key: string]: unknown;
};

export type Action = "buy" | "skip";

/** One note that free search returned, with what became of it. */
export type DocRow = {
  doc_id: string;
  title: string;
  /** The note's one-line Summary (the `preview` field of /v1/search). */
  summary: string;
  /** Search queries that returned this note, in order. */
  queries: string[];
  /** On the shortlist the agent reviews (deduped, capped). */
  candidate: boolean;
  decision?: { action: Action; reason: string; seq: number; budgetLeft: number; price: number };
  outcome?: "paid" | "cached" | "refused" | "failed";
  outcomeDetail?: string;
};

export type LedgerRow = {
  seq: number;
  doc_id: string;
  title: string;
  amount_sats: number;
  fee_sats: number;
  /** Full payment hash from the event (null for a refusal). */
  payment_hash: string | null;
  /** A new Lightning payment was made for this row. */
  paid: boolean;
  status: "paid" | "paid-not-delivered" | "token-reused" | "refused";
  detail?: string;
};

export type FeedItem = {
  seq: number;
  ts: number;
  kind: "start" | "plan" | "search" | "shortlist" | "buy" | "skip" | "paid" | "refused" | "failed" | "error" | "report" | "end";
  title: string;
  reason?: string;
};

export type Budget = { total: number; perRequest: number; spent: number; remaining: number };

export type View = {
  taskId: string | null;
  question: string;
  status: "idle" | "running" | "done" | "error";
  node: string | null;
  lastSeq: number;
  budget: Budget | null;
  queries: string[];
  searched: { query: string; count: number; error?: string }[];
  docs: Record<string, DocRow>;
  /** doc_ids in the order search first returned them. */
  docOrder: string[];
  shortlisted: boolean;
  feed: FeedItem[];
  ledger: LedgerRow[];
  refusal: { doc_id: string; title: string; reason: string; price: number; remaining: number } | null;
  report: { answer: string; text: string; spent: number; refused: boolean; bought: number } | null;
};

export const emptyView = (taskId: string | null = null): View => ({
  taskId,
  question: "",
  status: taskId ? "running" : "idle",
  node: null,
  lastSeq: 0,
  budget: null,
  queries: [],
  searched: [],
  docs: {},
  docOrder: [],
  shortlisted: false,
  feed: [],
  ledger: [],
  refusal: null,
  report: null,
});

const str = (v: unknown, d = ""): string => (typeof v === "string" ? v : d);
const num = (v: unknown, d = 0): number => (typeof v === "number" && Number.isFinite(v) ? v : d);
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" ? (v as Record<string, unknown>) : {});
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

export function reduce(view: View, e: AgentEvent): View {
  if (typeof e.seq !== "number" || e.seq <= view.lastSeq) return view;
  const v: View = { ...view, lastSeq: e.seq };
  const feed = (item: Omit<FeedItem, "seq" | "ts">) => {
    v.feed = [...v.feed, { seq: e.seq, ts: e.ts, ...item }];
  };
  const titleOf = (id: string) => v.docs[id]?.title || id;
  const setDoc = (id: string, patch: Partial<DocRow>) => {
    const cur = v.docs[id];
    if (cur) v.docs = { ...v.docs, [id]: { ...cur, ...patch } };
  };

  switch (e.type) {
    case "task_started": {
      const b = obj(e.budget);
      const total = num(b.total_max_sats);
      const perRequest = num(b.per_request_max_sats);
      v.taskId = e.task_id;
      v.question = str(e.question);
      v.status = "running";
      v.budget = { total, perRequest, spent: 0, remaining: total };
      const mode =
        e.mode === "scripted"
          ? " Scripted mode: fixed rules, no model."
          : e.mode === "llm"
            ? ` Model: ${str(e.model) || "Claude"}.`
            : "";
      feed({ kind: "start", title: "Task started", reason: `Budget ${total} sats, at most ${perRequest} per payment.${mode}` });
      break;
    }
    case "step":
      if (e.phase === "start") v.node = str(e.node) || null;
      break;
    case "plan": {
      v.queries = arr(e.queries).map((q) => str(q)).filter(Boolean);
      feed({
        kind: "plan",
        title: `Planned ${v.queries.length} free search${v.queries.length === 1 ? "" : "es"}`,
        reason: v.queries.map((q) => `“${q}”`).join("  ·  "),
      });
      break;
    }
    case "search": {
      const query = str(e.query);
      const results = arr(e.results).map(obj);
      const docs = { ...v.docs };
      const order = [...v.docOrder];
      for (const r of results) {
        const id = str(r.doc_id);
        if (!id) continue;
        const cur = docs[id];
        if (cur) {
          if (!cur.queries.includes(query)) docs[id] = { ...cur, queries: [...cur.queries, query] };
        } else {
          docs[id] = { doc_id: id, title: str(r.title, id), summary: str(r.preview), queries: [query], candidate: false };
          order.push(id);
        }
      }
      v.docs = docs;
      v.docOrder = order;
      const error = typeof e.error === "string" ? e.error : undefined;
      v.searched = [...v.searched, { query, count: results.length, error }];
      feed(
        error
          ? { kind: "error", title: `Search failed: “${query}”`, reason: error }
          : { kind: "search", title: `Searched “${query}”`, reason: `${plural(results.length, "result")}, titles and summaries only. Free.` },
      );
      break;
    }
    case "candidates": {
      const cands = arr(e.candidates).map(obj);
      const docs = { ...v.docs };
      const order = [...v.docOrder];
      for (const c of cands) {
        const id = str(c.doc_id);
        if (!id) continue;
        const cur = docs[id];
        if (cur) docs[id] = { ...cur, candidate: true };
        else {
          docs[id] = { doc_id: id, title: str(c.title, id), summary: str(c.preview), queries: [str(c.query)].filter(Boolean), candidate: true };
          order.push(id);
        }
      }
      v.docs = docs;
      // Shortlist order is the order the agent decides in, so rows read
      // top to bottom as it works; results it will not review go last.
      const shortlist = cands.map((c) => str(c.doc_id)).filter((id) => id && docs[id]);
      v.docOrder = [...new Set([...shortlist, ...order])];
      v.shortlisted = true;
      feed({
        kind: "shortlist",
        title: `Shortlisted ${cands.length} of ${plural(order.length, "note")} to review`,
        reason: "Best hit of each search first. Each one gets a buy or skip decision.",
      });
      break;
    }
    case "decision": {
      const id = str(e.doc_id);
      const action: Action = e.action === "buy" ? "buy" : "skip";
      const reason = str(e.reason);
      if (!v.docs[id]) {
        v.docs = { ...v.docs, [id]: { doc_id: id, title: str(e.title, id), summary: "", queries: [], candidate: true } };
        v.docOrder = [...v.docOrder, id];
      }
      setDoc(id, { decision: { action, reason, seq: e.seq, budgetLeft: num(e.budget_left_sats), price: num(e.price_sats) } });
      feed({ kind: action, title: `${action === "buy" ? "Buy" : "Skip"}: ${titleOf(id)}`, reason });
      break;
    }
    case "payment": {
      const id = str(e.doc_id);
      const paid = e.paid === true;
      // On the agent's exception path, purchase_failed comes *before* the
      // payment it made anyway (graph.py buy()). Keep the failure.
      const failed = v.docs[id]?.outcome === "failed";
      const row: LedgerRow = {
        seq: e.seq,
        doc_id: id,
        title: titleOf(id),
        amount_sats: num(e.amount_sats),
        fee_sats: num(e.fee_sats),
        payment_hash: typeof e.payment_hash === "string" ? e.payment_hash : null,
        paid,
        status: paid ? (failed ? "paid-not-delivered" : "paid") : "token-reused",
        detail: failed ? v.docs[id]?.outcomeDetail : undefined,
      };
      v.ledger = [...v.ledger, row];
      if (!failed) setDoc(id, { outcome: paid ? "paid" : "cached" });
      feed(
        paid
          ? { kind: "paid", title: `Paid ${row.amount_sats} sats: ${row.title}`, reason: `Routing fee ${row.fee_sats} sats. Payment hash ${shortHash(row.payment_hash)}.` }
          : { kind: "paid", title: `Reused a token already paid for: ${row.title}`, reason: "No new payment." },
      );
      break;
    }
    case "budget":
      v.budget = {
        total: num(e.total_max_sats, v.budget?.total ?? 0),
        perRequest: num(e.per_request_max_sats, v.budget?.perRequest ?? 0),
        spent: num(e.spent_sats),
        remaining: num(e.remaining_sats),
      };
      break;
    case "refusal": {
      const id = str(e.doc_id);
      const reason = str(e.reason);
      const price = v.docs[id]?.decision?.price ?? 0;
      v.refusal = { doc_id: id, title: titleOf(id), reason, price, remaining: v.budget?.remaining ?? 0 };
      setDoc(id, { outcome: "refused", outcomeDetail: reason });
      v.ledger = [
        ...v.ledger,
        { seq: e.seq, doc_id: id, title: titleOf(id), amount_sats: price, fee_sats: 0, payment_hash: null, paid: false, status: "refused", detail: reason },
      ];
      feed({ kind: "refused", title: `Wallet refused to pay for ${titleOf(id)}`, reason });
      break;
    }
    case "purchase_failed": {
      const id = str(e.doc_id);
      const detail = typeof e.error === "string" ? e.error : `HTTP ${String(e.status)}`;
      setDoc(id, { outcome: "failed", outcomeDetail: detail });
      // Money can move before a failure (paid, then the note never came).
      v.ledger = v.ledger.map((r) => (r.doc_id === id && r.status === "paid" ? { ...r, status: "paid-not-delivered", detail } : r));
      feed({ kind: "failed", title: `Not delivered: ${titleOf(id)}`, reason: detail });
      break;
    }
    case "error":
      feed({ kind: "error", title: `Error in ${str(e.where, "agent")}`, reason: str(e.error) });
      break;
    case "report": {
      const bought = arr(e.bought).length;
      v.report = { answer: str(e.answer), text: str(e.text), spent: num(e.spent_sats), refused: e.refused === true, bought };
      feed({ kind: "report", title: `Wrote the answer from ${plural(bought, "bought note")}`, reason: `${num(e.spent_sats)} sats spent.` });
      break;
    }
    case "task_finished":
      v.status = e.status === "done" ? "done" : "error";
      v.node = null;
      feed({
        kind: "end",
        title: v.status === "done" ? "Task finished" : "Task ended with an error",
        reason: `${num(e.spent_sats)} sats spent in total.`,
      });
      break;
    default:
      break;
  }
  return v;
}

export const reduceAll = (events: AgentEvent[], start: View = emptyView()): View => events.reduce(reduce, start);

export function shortHash(h: string | null | undefined): string {
  if (!h) return "—";
  return h.length > 16 ? `${h.slice(0, 8)}…${h.slice(-6)}` : h;
}

/** What became of one search result, in words. Every row gets one. */
export type RowState = {
  key: "bought" | "reused" | "buying" | "skipped" | "refused" | "failed" | "waiting" | "not-reached" | "not-reviewed";
  label: string;
  /** The agent's one-line reason, or why there is no decision. */
  reason: string;
  /** What happened after the decision, when it matters. */
  note?: string;
};

// `live` is false once the task ended or the stream gave up on it ("Task
// lost"): then nothing more will arrive, so no row may stay in progress.
export function rowState(doc: DocRow, view: View, live = view.status === "running"): RowState {
  const d = doc.decision;
  const finished = !live;
  const lost = view.status === "running" && !live;
  if (d?.action === "skip") return { key: "skipped", label: "Skipped", reason: d.reason };
  if (d?.action === "buy") {
    switch (doc.outcome) {
      case "paid":
        return { key: "bought", label: "Bought", reason: d.reason };
      case "cached":
        return { key: "reused", label: "Bought", reason: d.reason, note: "Token already paid for; no new payment." };
      case "refused":
        return { key: "refused", label: "Refused", reason: d.reason, note: `The wallet said no: ${doc.outcomeDetail ?? "over budget"}` };
      case "failed":
        return { key: "failed", label: "Not delivered", reason: d.reason, note: doc.outcomeDetail };
      default:
        if (lost) return { key: "not-reached", label: "Unknown", reason: d.reason, note: "The task was lost before this purchase reported back." };
        return finished
          ? { key: "failed", label: "Not delivered", reason: d.reason }
          : { key: "buying", label: "Buying…", reason: d.reason };
    }
  }
  if (!doc.candidate) {
    if (!view.shortlisted && !finished) return { key: "waiting", label: "Found", reason: "Waiting for the shortlist." };
    const cap = Object.values(view.docs).filter((x) => x.candidate).length;
    return { key: "not-reviewed", label: "Not reviewed", reason: `Outside the shortlist: the agent reviews at most ${cap} notes per task.` };
  }
  if (!finished) return { key: "waiting", label: "Waiting", reason: "Not decided yet." };
  return {
    key: "not-reached",
    label: "Not reached",
    reason: view.refusal
      ? "Buying stopped when the wallet refused a payment."
      : lost
        ? "The task was lost before the agent reviewed it."
        : "The agent stopped before reviewing it.",
  };
}
