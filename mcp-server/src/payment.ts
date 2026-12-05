/**
 * The payment boundary. buy_note makes every paid call through PaymentClient.
 *
 * Two implementations share the same result types (as in buyer-agent's
 * agent/payment.py):
 *
 * - RealPaymentClient wraps the Lightning Labs L402 SDK's WasmL402Client
 *   (npm @lightninglabs/l402) over lnd-buyer's REST API, with the SDK's own
 *   budget. A thrown error whose message starts with "budget exceeded:" is a
 *   BudgetRefusal, a normal outcome. Any other error is re-thrown.
 * - FakePaymentClient is in memory. Unit tests use it; no Lightning node.
 *
 * The SDK's budget and token cache live in its client, so one MCP server
 * process (one Claude Code session) has one budget.
 */

import { readFile } from "node:fs/promises";

/** The SDK's Display text for ClientError::BudgetExceeded (l402-proto). */
export const BUDGET_EXCEEDED_PREFIX = "budget exceeded:";

export interface Purchase {
  kind: "purchase";
  url: string;
  status: number;
  body: string;
  /** This request's spend; 0 when a cached token was reused. */
  amountSats: number;
  feeSats: number;
  /** Hash of the payment that bought access (for a cached response, the
   * earlier payment's hash, if this client made it). */
  paymentHash: string | null;
  paid: boolean;
  cached: boolean;
}

export interface BudgetRefusal {
  kind: "refusal";
  url: string;
  /** The SDK's text. No payment was sent. */
  reason: string;
}

export interface Receipt {
  endpoint: string;
  amountSats: number;
  feeSats: number;
  paymentHash: string;
}

export interface BudgetLimits {
  perRequestMaxSats: number;
  totalMaxSats: number;
}

export interface PaymentClient {
  readonly limits: BudgetLimits;
  /** GET a paid URL. Resolves to a Purchase or a BudgetRefusal; other
   * failures (node down, seller down, ...) reject. */
  get(url: string): Promise<Purchase | BudgetRefusal>;
  /** Sats spent so far, amounts plus routing fees. */
  totalSpent(): Promise<number>;
  /** Every payment made so far, oldest first. */
  receipts(): Promise<Receipt[]>;
}

export function isBudgetExceeded(err: unknown): string | null {
  const msg = err instanceof Error ? err.message : String(err);
  return msg.startsWith(BUDGET_EXCEEDED_PREFIX) ? msg : null;
}

// ---------------------------------------------------------------------------
// Real: the Lightning Labs L402 SDK (WASM build, LND REST backend)
// ---------------------------------------------------------------------------

/** The subset of WasmL402Client this module uses (see l402_wasm.d.ts). */
export interface SdkClient {
  get(url: string): Promise<{
    status: number;
    paid: boolean;
    cachedToken: boolean;
    body: string;
    receipt?: { amountSats: bigint; feeSats: bigint; paymentHash: string; endpoint: string };
  }>;
  totalSpent(): Promise<bigint>;
  receipts(): Promise<
    Array<{ amountSats: bigint; feeSats: bigint; paymentHash: string; endpoint: string }>
  >;
}

export interface ConnectOptions {
  /** lnd-buyer's REST API, e.g. https://lnd-buyer:8080. Its TLS cert is
   * trusted through NODE_EXTRA_CA_CERTS (the agent-creds ca.pem). */
  lndRestUrl: string;
  /** The baked pay-only macaroon (offchain:read, offchain:write, info:read). */
  macaroonPath: string;
  limits: BudgetLimits;
  maxFeeSats: number;
}

export class RealPaymentClient implements PaymentClient {
  private readonly hashByUrl = new Map<string, string>();

  constructor(
    private readonly sdk: SdkClient,
    readonly limits: BudgetLimits,
  ) {}

  /** Imports the SDK here, so the fake and the unit tests never load the WASM. */
  static async connect(opts: ConnectOptions): Promise<RealPaymentClient> {
    const macaroonHex = (await readFile(opts.macaroonPath)).toString("hex");
    const { WasmL402Client, WasmBudgetConfig } = await import("@lightninglabs/l402");
    // (per_request_max, hourly_max, daily_max, total_max); 0 = no limit.
    const budget = new WasmBudgetConfig(
      BigInt(opts.limits.perRequestMaxSats),
      0n,
      0n,
      BigInt(opts.limits.totalMaxSats),
    );
    const sdk = WasmL402Client.withLndRest(
      opts.lndRestUrl,
      macaroonHex,
      budget,
      BigInt(opts.maxFeeSats),
    );
    return new RealPaymentClient(sdk, opts.limits);
  }

  async get(url: string): Promise<Purchase | BudgetRefusal> {
    let r;
    try {
      r = await this.sdk.get(url);
    } catch (err) {
      const reason = isBudgetExceeded(err);
      if (reason !== null) return { kind: "refusal", url, reason };
      throw err;
    }
    const rc = r.receipt;
    if (rc) this.hashByUrl.set(url, rc.paymentHash);
    return {
      kind: "purchase",
      url,
      status: r.status,
      body: r.body,
      amountSats: rc ? Number(rc.amountSats) : 0,
      feeSats: rc ? Number(rc.feeSats) : 0,
      paymentHash: rc ? rc.paymentHash : (this.hashByUrl.get(url) ?? null),
      paid: r.paid,
      cached: r.cachedToken,
    };
  }

  async totalSpent(): Promise<number> {
    return Number(await this.sdk.totalSpent());
  }

  async receipts(): Promise<Receipt[]> {
    return (await this.sdk.receipts()).map((r) => ({
      endpoint: r.endpoint,
      amountSats: Number(r.amountSats),
      feeSats: Number(r.feeSats),
      paymentHash: r.paymentHash,
    }));
  }
}

// ---------------------------------------------------------------------------
// Fake: in memory, for unit tests
// ---------------------------------------------------------------------------

export interface FakeOptions {
  limits: BudgetLimits;
  priceSats?: number;
  feeSats?: number;
  /** Body served for a URL (default: a note built from the URL's last part). */
  body?: (url: string) => string;
  /** Status after payment (default 200). */
  status?: (url: string) => number;
  /** Throw this for a URL; `afterPayment` records a receipt first. */
  fail?: (url: string) => { error: Error; afterPayment: boolean } | undefined;
}

export class FakePaymentClient implements PaymentClient {
  readonly limits: BudgetLimits;
  readonly calls: string[] = [];
  private readonly paid: Receipt[] = [];
  private readonly tokens = new Map<string, string>();
  private n = 0;

  constructor(private readonly opts: FakeOptions) {
    this.limits = opts.limits;
  }

  async get(url: string): Promise<Purchase | BudgetRefusal> {
    this.calls.push(url);
    const status = this.opts.status?.(url) ?? 200;
    const body = this.opts.body?.(url) ?? defaultBody(url);
    const cachedHash = this.tokens.get(url);
    if (cachedHash !== undefined) {
      return { kind: "purchase", url, status, body, amountSats: 0, feeSats: 0,
        paymentHash: cachedHash, paid: false, cached: true };
    }
    const price = this.opts.priceSats ?? 25;
    const fee = this.opts.feeSats ?? 0;
    const spent = await this.totalSpent();
    if (price > this.limits.perRequestMaxSats) {
      return { kind: "refusal", url, reason: `${BUDGET_EXCEEDED_PREFIX} per-request limit` };
    }
    if (spent + price > this.limits.totalMaxSats) {
      return { kind: "refusal", url,
        reason: `${BUDGET_EXCEEDED_PREFIX} invoice and reserved spending exceed budget` };
    }
    const failure = this.opts.fail?.(url);
    const hash = (++this.n).toString(16).padStart(64, "0");
    if (failure && !failure.afterPayment) throw failure.error;
    this.paid.push({ endpoint: new URL(url).pathname, amountSats: price, feeSats: fee, paymentHash: hash });
    if (failure) throw failure.error;
    this.tokens.set(url, hash);
    return { kind: "purchase", url, status, body, amountSats: price, feeSats: fee,
      paymentHash: hash, paid: true, cached: false };
  }

  async totalSpent(): Promise<number> {
    return this.paid.reduce((s, r) => s + r.amountSats + r.feeSats, 0);
  }

  async receipts(): Promise<Receipt[]> {
    return [...this.paid];
  }
}

function defaultBody(url: string): string {
  const id = decodeURIComponent(new URL(url).pathname.split("/").pop() ?? "");
  return JSON.stringify({ doc_id: id, title: `Note ${id}`, body: `Body of ${id}.`, source: "test" });
}
