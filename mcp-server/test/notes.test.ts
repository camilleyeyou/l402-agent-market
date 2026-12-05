import { describe, expect, it } from "vitest";

import { NotesService, type SearchFetcher } from "../src/notes.js";
import { FakePaymentClient, RealPaymentClient, type SdkClient } from "../src/payment.js";

const SELLER = "http://seller.test";

const SEARCH: SearchFetcher = async (q) => ({
  query: q,
  results: [
    { doc_id: "macaroons", title: "Macaroons", preview: "Bearer credentials with caveats.", score: 3.1 },
    { doc_id: "invoices", title: "Invoices", preview: "BOLT11 invoices and payment hashes.", score: 2.2 },
    { doc_id: "payment-channels", title: "Payment channels", preview: "Two-party channels.", score: 1.0 },
    { doc_id: "../etc/passwd", title: "bad", preview: "dropped: not a valid doc_id", score: 0.5 },
  ],
});

function setup(totalMaxSats = 100, extra: Partial<ConstructorParameters<typeof FakePaymentClient>[0]> = {}) {
  const pay = new FakePaymentClient({ limits: { perRequestMaxSats: 50, totalMaxSats }, ...extra });
  return { pay, notes: new NotesService(pay, SEARCH, SELLER) };
}

describe("search_notes", () => {
  it("returns doc_id, title and summary, and pays nothing", async () => {
    const { pay, notes } = setup();
    const r = await notes.searchNotes("macaroons");
    expect(r.results.map((h) => h.doc_id)).toEqual(["macaroons", "invoices", "payment-channels"]);
    expect(r.results[0]).toEqual({
      doc_id: "macaroons", title: "Macaroons", summary: "Bearer credentials with caveats.",
    });
    expect(r.price_sats).toBe(25);
    expect(r.budget).toEqual({ spent_sats: 0, total_sats: 100, remaining_sats: 100 });
    expect(pay.calls).toEqual([]);
  });
});

describe("buy_note", () => {
  it("pays 25 sats for one offered doc and returns the note with the payment hash", async () => {
    const { pay, notes } = setup();
    await notes.searchNotes("macaroons");
    const r = await notes.buyNote("macaroons");
    expect(r.status).toBe("bought");
    if (r.status !== "bought") throw new Error("unreachable");
    expect(r.note.title).toBe("Note macaroons");
    expect(r.amount_sats).toBe(25);
    expect(r.payment_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(r.budget).toEqual({ spent_sats: 25, total_sats: 100, remaining_sats: 75 });
    expect(pay.calls).toEqual([`${SELLER}/v1/docs/macaroons`]);
  });

  it("refuses to buy a doc_id that search_notes did not return, without paying", async () => {
    const { pay, notes } = setup();
    expect((await notes.buyNote("macaroons")).status).toBe("not_offered");
    await notes.searchNotes("x");
    expect((await notes.buyNote("unknown-doc")).status).toBe("not_offered");
    expect(pay.calls).toEqual([]);
  });

  it("rejects malformed doc_ids, including ones the seller listed", async () => {
    const { pay, notes } = setup();
    await notes.searchNotes("x");
    for (const bad of ["../etc/passwd", "a/b", "", "-x"]) {
      expect((await notes.buyNote(bad)).status).toBe("invalid_doc_id");
    }
    expect(pay.calls).toEqual([]);
  });

  it("a budget refusal is a normal result that says what happened", async () => {
    const { notes } = setup(30);
    await notes.searchNotes("x");
    expect((await notes.buyNote("macaroons")).status).toBe("bought");
    const r = await notes.buyNote("invoices");
    expect(r.status).toBe("budget_refused");
    if (r.status !== "budget_refused") throw new Error("unreachable");
    expect(r.reason).toMatch(/^budget exceeded:/);
    expect(r.message).toContain("Nothing was paid");
    expect(r.budget).toEqual({ spent_sats: 25, total_sats: 30, remaining_sats: 5 });
  });

  it("the default 100-sat budget buys four docs and refuses the fifth", async () => {
    const ids = ["a1", "a2", "a3", "a4", "a5"];
    const pay = new FakePaymentClient({ limits: { perRequestMaxSats: 50, totalMaxSats: 100 } });
    const notes = new NotesService(pay, async () => ({
      results: ids.map((doc_id) => ({ doc_id, title: doc_id, preview: "" })),
    }), SELLER);
    await notes.searchNotes("x");
    const statuses = [];
    for (const id of ids) statuses.push((await notes.buyNote(id)).status);
    expect(statuses).toEqual(["bought", "bought", "bought", "bought", "budget_refused"]);
  });

  it("buying the same note again reuses the token: no new payment, same hash", async () => {
    const { pay, notes } = setup();
    await notes.searchNotes("x");
    const first = await notes.buyNote("macaroons");
    const again = await notes.buyNote("macaroons");
    expect(again.status).toBe("already_bought");
    if (first.status !== "bought" || again.status !== "already_bought") throw new Error("unreachable");
    expect(again.payment_hash).toBe(first.payment_hash);
    expect(again.amount_sats).toBe(0);
    expect(await pay.totalSpent()).toBe(25);
  });

  it("reports payments that moved before an error", async () => {
    const { notes } = setup(100, {
      fail: (url) => (url.endsWith("/invoices") ? { error: new Error("retry after payment failed: boom"), afterPayment: true } : undefined),
    });
    await notes.searchNotes("x");
    const r = await notes.buyNote("invoices");
    expect(r.status).toBe("failed");
    if (r.status !== "failed") throw new Error("unreachable");
    expect(r.payments_made).toHaveLength(1);
    expect(r.payments_made[0]?.amountSats).toBe(25);
    expect(r.message).toContain("after 1 payment");
  });

  it("an error before payment says no payment was sent", async () => {
    const { notes } = setup(100, {
      fail: () => ({ error: new Error("backend error: connection refused"), afterPayment: false }),
    });
    await notes.searchNotes("x");
    const r = await notes.buyNote("invoices");
    expect(r.status).toBe("failed");
    if (r.status !== "failed") throw new Error("unreachable");
    expect(r.payments_made).toEqual([]);
    expect(r.message).toContain("before any payment");
  });

  it("a non-200 after payment keeps the payment in the result", async () => {
    const { notes } = setup(100, { status: () => 500 });
    await notes.searchNotes("x");
    const r = await notes.buyNote("macaroons");
    expect(r.status).toBe("failed");
    if (r.status !== "failed") throw new Error("unreachable");
    expect(r.http_status).toBe(500);
    expect(r.payments_made).toHaveLength(1);
  });
});

describe("RealPaymentClient (SDK stubbed)", () => {
  const limits = { perRequestMaxSats: 50, totalMaxSats: 100 };
  const receipt = { amountSats: 25n, feeSats: 1n, paymentHash: "ab".repeat(32), endpoint: "/v1/docs/x" };

  function sdk(get: SdkClient["get"]): SdkClient {
    return { get, totalSpent: async () => 26n, receipts: async () => [receipt] };
  }

  it("maps the SDK's budget error to a refusal", async () => {
    const c = new RealPaymentClient(sdk(async () => {
      throw new Error("budget exceeded: invoice and reserved spending exceed budget");
    }), limits);
    expect(await c.get("http://s/v1/docs/x")).toEqual({
      kind: "refusal", url: "http://s/v1/docs/x",
      reason: "budget exceeded: invoice and reserved spending exceed budget",
    });
  });

  it("re-throws any other SDK error", async () => {
    const c = new RealPaymentClient(sdk(async () => { throw new Error("payment failed: no route"); }), limits);
    await expect(c.get("http://s/v1/docs/x")).rejects.toThrow("payment failed: no route");
  });

  it("converts bigint amounts and remembers the hash for a cached re-fetch", async () => {
    let calls = 0;
    const c = new RealPaymentClient(sdk(async () => {
      calls++;
      return calls === 1
        ? { status: 200, paid: true, cachedToken: false, body: "{}", receipt }
        : { status: 200, paid: false, cachedToken: true, body: "{}" };
    }), limits);
    const a = await c.get("http://s/v1/docs/x");
    const b = await c.get("http://s/v1/docs/x");
    expect(a).toMatchObject({ amountSats: 25, feeSats: 1, paymentHash: receipt.paymentHash, paid: true });
    expect(b).toMatchObject({ amountSats: 0, paymentHash: receipt.paymentHash, paid: false, cached: true });
    expect(await c.totalSpent()).toBe(26);
    expect((await c.receipts())[0]).toEqual({ endpoint: "/v1/docs/x", amountSats: 25, feeSats: 1, paymentHash: receipt.paymentHash });
  });
});
