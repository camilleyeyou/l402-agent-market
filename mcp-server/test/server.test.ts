// The two tools over the MCP protocol (in-memory transport), with
// FakePaymentClient: names, schemas, isError and JSON content as a client sees them.
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { describe, expect, it } from "vitest";

import { NotesService } from "../src/notes.js";
import { FakePaymentClient } from "../src/payment.js";
import { buildServer } from "../src/server.js";

async function connect(totalMaxSats: number, search: () => Promise<unknown>) {
  const pay = new FakePaymentClient({ limits: { perRequestMaxSats: 50, totalMaxSats } });
  const server = buildServer(new NotesService(pay, search, "http://seller.test"));
  const [a, b] = InMemoryTransport.createLinkedPair();
  const client = new Client({ name: "test", version: "0.0.0" });
  await Promise.all([server.connect(a), client.connect(b)]);
  return { client, pay };
}

const hits = async () => ({
  results: [
    { doc_id: "macaroons", title: "Macaroons", preview: "Bearer credentials." },
    { doc_id: "invoices", title: "Invoices", preview: "BOLT11." },
  ],
});

async function call(client: Client, name: string, args: Record<string, unknown>) {
  const r = await client.callTool({ name, arguments: args });
  const content = r.content as Array<{ type: string; text: string }>;
  return { isError: r.isError === true, body: JSON.parse(content[0]!.text) };
}

describe("MCP server", () => {
  it("lists exactly search_notes and buy_note", async () => {
    const { client } = await connect(100, hits);
    const { tools } = await client.listTools();
    expect(tools.map((t) => t.name).sort()).toEqual(["buy_note", "search_notes"]);
    const buy = tools.find((t) => t.name === "buy_note")!;
    expect(buy.inputSchema.required).toEqual(["doc_id"]);
    expect(buy.description).toContain("25 sats");
  });

  it("search, buy, then a budget refusal that is not an error", async () => {
    const { client, pay } = await connect(30, hits);
    const s = await call(client, "search_notes", { query: "macaroons" });
    expect(s.isError).toBe(false);
    expect(s.body.results[0]).toEqual({ doc_id: "macaroons", title: "Macaroons", summary: "Bearer credentials." });

    const b = await call(client, "buy_note", { doc_id: "macaroons" });
    expect(b.isError).toBe(false);
    expect(b.body.status).toBe("bought");
    expect(b.body.payment_hash).toMatch(/^[0-9a-f]{64}$/);

    const refused = await call(client, "buy_note", { doc_id: "invoices" });
    expect(refused.isError).toBe(false);
    expect(refused.body.status).toBe("budget_refused");
    expect(refused.body.message).toContain("Nothing was paid");
    expect(await pay.totalSpent()).toBe(25);
  });

  it("a search failure is a tool error, not a crash", async () => {
    const { client } = await connect(100, async () => { throw new Error("search failed: HTTP 503"); });
    const s = await call(client, "search_notes", { query: "x" });
    expect(s.isError).toBe(true);
    expect(s.body.error).toContain("503");
  });

  it("rejects a missing doc_id at the schema", async () => {
    const { client } = await connect(100, hits);
    const r = await client.callTool({ name: "buy_note", arguments: {} });
    expect(r.isError).toBe(true);
  });
});
