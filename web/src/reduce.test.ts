import { describe, expect, it } from "vitest";
import { emptyView, reduce, reduceAll, rowState, shortHash, type AgentEvent } from "./reduce.ts";

const H1 = "a".repeat(64);
const H2 = "b".repeat(64);

let seq = 0;
const ev = (type: string, data: Record<string, unknown> = {}): AgentEvent => ({ seq: ++seq, ts: 1764750000 + seq, task_id: "t1", type, ...data });

function scenario(total: number) {
  seq = 0;
  const events: AgentEvent[] = [
    ev("task_started", { question: "How does L402 work?", budget: { per_request_max_sats: 50, total_max_sats: total } }),
    ev("budget", { spent_sats: 0, remaining_sats: total, total_max_sats: total, per_request_max_sats: 50 }),
    ev("step", { node: "plan", phase: "start" }),
    ev("plan", { queries: ["l402 402", "preimage"] }),
    ev("search", {
      query: "l402 402",
      results: [
        { doc_id: "http-402", title: "HTTP 402 and L402", preview: "The four-step flow.", score: 5 },
        { doc_id: "macaroons", title: "Macaroons", preview: "Bearer tokens with caveats.", score: 3 },
        { doc_id: "regtest", title: "Regtest", preview: "A private test chain.", score: 1 },
      ],
    }),
    ev("search", {
      query: "preimage",
      results: [
        { doc_id: "preimage", title: "The preimage", preview: "A receipt anyone can verify.", score: 6 },
        { doc_id: "http-402", title: "HTTP 402 and L402", preview: "The four-step flow.", score: 2 },
      ],
    }),
    // regtest is outside the shortlist
    ev("candidates", {
      candidates: [
        { doc_id: "http-402", title: "HTTP 402 and L402", preview: "The four-step flow.", query: "l402 402" },
        { doc_id: "preimage", title: "The preimage", preview: "A receipt anyone can verify.", query: "preimage" },
        { doc_id: "macaroons", title: "Macaroons", preview: "Bearer tokens with caveats.", query: "l402 402" },
      ],
    }),
    ev("decision", { doc_id: "http-402", title: "HTTP 402 and L402", action: "buy", reason: "Covers the 402 challenge.", price_sats: 25, budget_left_sats: total }),
    ev("payment", { doc_id: "http-402", url: "u", amount_sats: 25, fee_sats: 0, payment_hash: H1, paid: true, cached: false, status: 200 }),
    ev("budget", { spent_sats: 25, remaining_sats: total - 25, total_max_sats: total, per_request_max_sats: 50 }),
  ];
  return events;
}

describe("reduce", () => {
  it("joins each decision to its search result's title and summary, skips included", () => {
    const events = scenario(200);
    events.push(
      ev("decision", { doc_id: "preimage", title: "The preimage", action: "buy", reason: "Answers the proof part.", price_sats: 25, budget_left_sats: 175 }),
      ev("payment", { doc_id: "preimage", url: "u", amount_sats: 25, fee_sats: 1, payment_hash: H2, paid: true, cached: false, status: 200 }),
      ev("budget", { spent_sats: 50, remaining_sats: 150, total_max_sats: 200, per_request_max_sats: 50 }),
      ev("decision", { doc_id: "macaroons", title: "Macaroons", action: "skip", reason: "Token format, not asked.", price_sats: 25, budget_left_sats: 150 }),
      ev("report", { text: "...", answer: "Answer [http-402] [preimage]", bought: [{}, {}], spent_sats: 50, refused: false }),
      ev("task_finished", { status: "done", spent_sats: 50 }),
    );
    const v = reduceAll(events);

    // Shortlist (decision) order first, unreviewed results last.
    expect(v.docOrder).toEqual(["http-402", "preimage", "macaroons", "regtest"]);
    const rows = Object.fromEntries(v.docOrder.map((id) => [id, { d: v.docs[id], s: rowState(v.docs[id], v) }]));

    expect(rows["http-402"].d.summary).toBe("The four-step flow.");
    expect(rows["http-402"].d.queries).toEqual(["l402 402", "preimage"]);
    expect(rows["http-402"].s).toMatchObject({ key: "bought", label: "Bought", reason: "Covers the 402 challenge." });

    expect(rows.macaroons.d.title).toBe("Macaroons");
    expect(rows.macaroons.d.summary).toBe("Bearer tokens with caveats.");
    expect(rows.macaroons.s).toMatchObject({ key: "skipped", label: "Skipped", reason: "Token format, not asked." });

    expect(rows.regtest.s.key).toBe("not-reviewed");
    expect(rows.regtest.s.reason).toMatch(/at most 3 notes/);

    expect(v.ledger.map((r) => [r.doc_id, r.amount_sats, r.fee_sats, r.payment_hash, r.status])).toEqual([
      ["http-402", 25, 0, H1, "paid"],
      ["preimage", 25, 1, H2, "paid"],
    ]);
    expect(v.budget).toEqual({ total: 200, perRequest: 50, spent: 50, remaining: 150 });
    expect(v.refusal).toBeNull();
    expect(v.status).toBe("done");
    expect(v.feed.filter((f) => f.kind === "skip").map((f) => f.reason)).toEqual(["Token format, not asked."]);
  });

  it("shows a wallet refusal in words, in the ledger, and stops the rest", () => {
    const events = scenario(30);
    events.push(
      ev("decision", { doc_id: "preimage", title: "The preimage", action: "buy", reason: "Answers the proof part.", price_sats: 25, budget_left_sats: 5 }),
      ev("refusal", { doc_id: "preimage", url: "u", reason: "BudgetExceeded: 25 sats exceeds the 5 left" }),
      ev("budget", { spent_sats: 25, remaining_sats: 5, total_max_sats: 30, per_request_max_sats: 50 }),
      ev("report", { text: "wallet refused", answer: "[http-402]", bought: [{}], spent_sats: 25, refused: true }),
      ev("task_finished", { status: "done", spent_sats: 25 }),
    );
    const v = reduceAll(events);

    expect(v.refusal).toMatchObject({ doc_id: "preimage", title: "The preimage", price: 25, remaining: 5 });
    const s = rowState(v.docs.preimage, v);
    expect(s).toMatchObject({ key: "refused", label: "Refused", reason: "Answers the proof part." });
    expect(s.note).toContain("BudgetExceeded");
    expect(rowState(v.docs.macaroons, v)).toMatchObject({ key: "not-reached" });
    expect(rowState(v.docs.macaroons, v).reason).toMatch(/wallet refused/);

    const refusedRow = v.ledger.find((r) => r.status === "refused")!;
    expect(refusedRow).toMatchObject({ doc_id: "preimage", payment_hash: null, paid: false });
    expect(v.ledger.filter((r) => r.paid).map((r) => r.payment_hash)).toEqual([H1]);
  });

  it("is idempotent under replay (reconnect resends events)", () => {
    const events = scenario(200);
    const once = reduceAll(events);
    const twice = reduceAll([...events, ...events.slice(3)], emptyView());
    expect(twice).toEqual(once);
    expect(reduce(once, events[0])).toBe(once);
  });

  it("marks a paid-but-undelivered note in the ledger", () => {
    const events = scenario(200);
    events.push(ev("purchase_failed", { doc_id: "http-402", url: "u", status: 500 }));
    const v = reduceAll(events);
    expect(v.ledger[0]).toMatchObject({ status: "paid-not-delivered", payment_hash: H1, paid: true });
    expect(rowState(v.docs["http-402"], v)).toMatchObject({ key: "failed", label: "Not delivered" });
  });

  it("keeps 'not delivered' when purchase_failed comes before the payment (exception path)", () => {
    const events = scenario(200);
    events.push(
      ev("decision", { doc_id: "preimage", title: "The preimage", action: "buy", reason: "Proof part.", price_sats: 25, budget_left_sats: 175 }),
      ev("purchase_failed", { doc_id: "preimage", url: "u", error: "ConnectError: reset" }),
      ev("payment", { doc_id: "preimage", url: "u", amount_sats: 25, fee_sats: 0, payment_hash: H2, paid: true, cached: false, status: null }),
    );
    const v = reduceAll(events);
    expect(v.ledger.at(-1)).toMatchObject({ doc_id: "preimage", status: "paid-not-delivered", payment_hash: H2, paid: true, detail: "ConnectError: reset" });
    expect(rowState(v.docs.preimage, v)).toMatchObject({ key: "failed", label: "Not delivered" });
  });

  it("waits, then names undecided rows when the task ends", () => {
    const events = scenario(200);
    const running = reduceAll(events);
    expect(rowState(running.docs.macaroons, running).key).toBe("waiting");
    const ended = reduce(running, ev("task_finished", { status: "error", spent_sats: 25 }));
    expect(rowState(ended.docs.macaroons, ended)).toMatchObject({ key: "not-reached", label: "Not reached" });
  });

  it("leaves nothing in progress once the task is lost (live = false)", () => {
    const events = scenario(200);
    events.push(ev("decision", { doc_id: "preimage", title: "The preimage", action: "buy", reason: "Proof part.", price_sats: 25, budget_left_sats: 175 }));
    const v = reduceAll(events);
    expect(v.status).toBe("running"); // no task_finished ever arrives
    expect(rowState(v.docs.preimage, v).key).toBe("buying");
    expect(rowState(v.docs.macaroons, v).key).toBe("waiting");
    // The stream gave up: no row may still say Buying… or Waiting.
    expect(rowState(v.docs.preimage, v, false)).toMatchObject({ key: "not-reached", label: "Unknown" });
    expect(rowState(v.docs.macaroons, v, false)).toMatchObject({ key: "not-reached", reason: expect.stringMatching(/lost/) });
    expect(rowState(v.docs["http-402"], v, false)).toMatchObject({ key: "bought" });
  });

  it("says in the start row whether the agent runs scripted or on a model", () => {
    const start = (data: Record<string, unknown>) => {
      seq = 0;
      const budget = { per_request_max_sats: 50, total_max_sats: 200 };
      return reduce(emptyView(), ev("task_started", { question: "q?", budget, ...data })).feed[0].reason;
    };
    expect(start({ mode: "scripted", model: null })).toContain("Scripted mode: fixed rules, no model.");
    expect(start({ mode: "llm", model: "claude-sonnet-5-5" })).toContain("Model: claude-sonnet-5-5.");
    expect(start({})).toBe("Budget 200 sats, at most 50 per payment.");
  });

  it("shortens hashes for display but keeps the full hash", () => {
    expect(shortHash(H1)).toBe("aaaaaaaa…aaaaaa");
    expect(shortHash(null)).toBe("—");
  });
});
