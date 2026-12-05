/**
 * The two tools' logic, independent of MCP wiring (see server.ts).
 *
 * search_notes is free: a plain GET of /v1/search through Aperture.
 * buy_note pays through PaymentClient (the L402 SDK) for /v1/docs/{doc_id}.
 *
 * Money-safety rules, as in the buyer agent (docs/decisions.md, phase 3):
 * - Only doc_ids that search_notes returned in this session, and that match
 *   DOC_ID_RE, are bought: Aperture charges before the seller can 404.
 * - A budget refusal is a normal result (status "budget_refused"), not an
 *   error: no payment was sent.
 * - After any other error, receipts made during the call are reported,
 *   since money can move before an error.
 */

import type { PaymentClient, Receipt } from "./payment.js";

export const DOC_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
export const DOC_PRICE_SATS = 25;

export interface SearchHit {
  doc_id: string;
  title: string;
  summary: string;
}

/** GET /v1/search?q=... and return the seller's JSON. Injected for tests. */
export type SearchFetcher = (query: string) => Promise<unknown>;

export function httpSearch(sellerUrl: string): SearchFetcher {
  return async (query) => {
    const url = `${sellerUrl}/v1/search?q=${encodeURIComponent(query)}`;
    const resp = await fetch(url, { signal: AbortSignal.timeout(15_000) });
    if (!resp.ok) throw new Error(`search failed: HTTP ${resp.status} from ${url}`);
    return resp.json();
  };
}

export interface Budget {
  spent_sats: number;
  total_sats: number;
  remaining_sats: number;
}

export type BuyResult =
  | {
      status: "bought" | "already_bought";
      doc_id: string;
      note: { title: string; body: string; source: string };
      amount_sats: number;
      fee_sats: number;
      payment_hash: string | null;
      budget: Budget;
      message: string;
    }
  | {
      status: "budget_refused";
      doc_id: string;
      price_sats: number;
      reason: string;
      budget: Budget;
      message: string;
    }
  | {
      status: "not_offered" | "invalid_doc_id";
      doc_id: string;
      budget: Budget;
      message: string;
    }
  | {
      status: "failed";
      doc_id: string;
      error: string;
      http_status?: number;
      payments_made: Receipt[];
      budget: Budget;
      message: string;
    };

export class NotesService {
  /** doc_ids returned by search_notes in this session. */
  private readonly offered = new Set<string>();

  constructor(
    private readonly payments: PaymentClient,
    private readonly search: SearchFetcher,
    private readonly sellerUrl: string,
  ) {}

  async budget(): Promise<Budget> {
    const spent = await this.payments.totalSpent();
    const total = this.payments.limits.totalMaxSats;
    return { spent_sats: spent, total_sats: total, remaining_sats: Math.max(0, total - spent) };
  }

  async searchNotes(query: string): Promise<{ query: string; results: SearchHit[]; price_sats: number; budget: Budget }> {
    const data = (await this.search(query)) as { results?: unknown };
    if (!Array.isArray(data?.results)) throw new Error("search returned no results list");
    const results: SearchHit[] = [];
    for (const r of data.results as Array<Record<string, unknown>>) {
      if (typeof r.doc_id !== "string" || !DOC_ID_RE.test(r.doc_id)) continue;
      this.offered.add(r.doc_id);
      results.push({ doc_id: r.doc_id, title: String(r.title ?? ""), summary: String(r.preview ?? "") });
    }
    return { query, results, price_sats: DOC_PRICE_SATS, budget: await this.budget() };
  }

  async buyNote(docId: string): Promise<BuyResult> {
    if (!DOC_ID_RE.test(docId)) {
      return { status: "invalid_doc_id", doc_id: docId, budget: await this.budget(),
        message: "Not a valid doc_id. Nothing was paid." };
    }
    if (!this.offered.has(docId)) {
      return { status: "not_offered", doc_id: docId, budget: await this.budget(),
        message: "Only doc_ids returned by search_notes in this session can be bought " +
          "(the paywall charges before the seller can say a doc does not exist). " +
          "Call search_notes first. Nothing was paid." };
    }

    const url = `${this.sellerUrl}/v1/docs/${encodeURIComponent(docId)}`;
    const before = (await this.payments.receipts()).length;
    let res;
    try {
      res = await this.payments.get(url);
    } catch (err) {
      const moved = (await this.payments.receipts()).slice(before);
      return { status: "failed", doc_id: docId, error: errText(err), payments_made: moved,
        budget: await this.budget(),
        message: moved.length
          ? `The purchase failed after ${moved.length} payment(s) were sent; see payments_made.`
          : "The purchase failed before any payment was sent." };
    }

    if (res.kind === "refusal") {
      const b = await this.budget();
      return { status: "budget_refused", doc_id: docId, price_sats: DOC_PRICE_SATS, reason: res.reason,
        budget: b,
        message: `The wallet refused to pay ${DOC_PRICE_SATS} sats for this note: it would exceed ` +
          `this server's budget (${b.spent_sats} of ${b.total_sats} sats spent). Nothing was paid.` };
    }

    if (res.status !== 200) {
      return { status: "failed", doc_id: docId, error: `HTTP ${res.status} after payment`,
        http_status: res.status,
        payments_made: (await this.payments.receipts()).slice(before),
        budget: await this.budget(),
        message: res.paid
          ? `Paid ${res.amountSats} sats but the seller answered HTTP ${res.status}.`
          : `The seller answered HTTP ${res.status}.` };
    }

    const doc = JSON.parse(res.body) as Record<string, unknown>;
    const note = { title: String(doc.title ?? ""), body: String(doc.body ?? ""), source: String(doc.source ?? "") };
    const budget = await this.budget();
    if (res.paid) {
      return { status: "bought", doc_id: docId, note, amount_sats: res.amountSats, fee_sats: res.feeSats,
        payment_hash: res.paymentHash, budget,
        message: `Paid ${res.amountSats} sats (+${res.feeSats} fee) over Lightning for this note.` };
    }
    return { status: "already_bought", doc_id: docId, note, amount_sats: 0, fee_sats: 0,
      payment_hash: res.paymentHash, budget,
      message: "Already bought in this session; the cached L402 token was reused, nothing new was paid." };
  }
}

function errText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}
