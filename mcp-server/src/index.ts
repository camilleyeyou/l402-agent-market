/**
 * Entrypoint: the l402-notes MCP server over stdio.
 *
 * stdout carries JSON-RPC only; every log line goes to stderr.
 *
 * Environment (defaults fit the compose network; see README):
 *   SELLER_URL                  http://aperture:8081
 *   LND_REST_URL                https://lnd-buyer:8080
 *   LND_MACAROON                /agent-creds/pay.macaroon (pay-only, never admin)
 *   NODE_EXTRA_CA_CERTS         /agent-creds/ca.pem (set in the image; read by Node at start)
 *   MCP_BUDGET_TOTAL_SATS       100
 *   MCP_BUDGET_PER_REQUEST_SATS 50
 *   MAX_FEE_SATS                10
 */

import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";

import { NotesService, httpSearch } from "./notes.js";
import { RealPaymentClient } from "./payment.js";
import { buildServer } from "./server.js";

function intEnv(name: string, dflt: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw === "") return dflt;
  const n = Number(raw);
  if (!Number.isInteger(n) || n < 0) throw new Error(`${name} must be a non-negative integer, got ${raw}`);
  return n;
}

async function main(): Promise<void> {
  const sellerUrl = (process.env.SELLER_URL ?? "http://aperture:8081").replace(/\/+$/, "");
  const limits = {
    totalMaxSats: intEnv("MCP_BUDGET_TOTAL_SATS", 100),
    perRequestMaxSats: intEnv("MCP_BUDGET_PER_REQUEST_SATS", 50),
  };
  const payments = await RealPaymentClient.connect({
    lndRestUrl: process.env.LND_REST_URL ?? "https://lnd-buyer:8080",
    macaroonPath: process.env.LND_MACAROON ?? "/agent-creds/pay.macaroon",
    limits,
    maxFeeSats: intEnv("MAX_FEE_SATS", 10),
  });
  const server = buildServer(new NotesService(payments, httpSearch(sellerUrl), sellerUrl));
  await server.connect(new StdioServerTransport());
  console.error(
    `l402-notes MCP server ready: seller ${sellerUrl}, budget ${limits.totalMaxSats} sats ` +
      `(per request ${limits.perRequestMaxSats})`,
  );
}

main().catch((err) => {
  console.error("l402-notes MCP server failed to start:", err instanceof Error ? err.message : err);
  process.exit(1);
});
