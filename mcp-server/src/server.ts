/** MCP wiring: two tools over a NotesService. index.ts connects it to stdio. */

import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

import { DOC_PRICE_SATS, type NotesService } from "./notes.js";

export const SERVER_NAME = "l402-notes";
export const SERVER_VERSION = "0.1.0";

type ToolResult = { content: Array<{ type: "text"; text: string }>; isError?: boolean };

function result(value: unknown, isError = false): ToolResult {
  return { content: [{ type: "text", text: JSON.stringify(value, null, 2) }], ...(isError ? { isError } : {}) };
}

export function buildServer(notes: NotesService): McpServer {
  const server = new McpServer({ name: SERVER_NAME, version: SERVER_VERSION });

  server.registerTool(
    "search_notes",
    {
      title: "Search the notes (free)",
      description:
        "Search a small paid knowledge base of notes about Lightning, L402 and agent payments " +
        "(regtest demo). Free. Returns doc_id, title and a one-line summary per match. " +
        `Reading a full note costs ${DOC_PRICE_SATS} sats with buy_note.`,
      inputSchema: { query: z.string().min(1).max(200).describe("What to look for, in plain words.") },
      annotations: { readOnlyHint: true, openWorldHint: true },
    },
    async ({ query }) => {
      try {
        return result(await notes.searchNotes(query));
      } catch (err) {
        return result({ error: err instanceof Error ? err.message : String(err) }, true);
      }
    },
  );

  server.registerTool(
    "buy_note",
    {
      title: `Buy one note (${DOC_PRICE_SATS} sats)`,
      description:
        `Pay ${DOC_PRICE_SATS} sats over Lightning (L402) for one note and return its title, body and source. ` +
        "The doc_id must come from search_notes in this session. This server has its own small budget; " +
        "when a purchase would exceed it the result has status \"budget_refused\" and nothing is paid. " +
        "Buying a note already bought in this session reuses the token and costs nothing.",
      inputSchema: { doc_id: z.string().min(1).max(200).describe("A doc_id returned by search_notes.") },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    async ({ doc_id }) => {
      const r = await notes.buyNote(doc_id);
      // A budget refusal is a normal outcome, not an error.
      return result(r, r.status === "failed");
    },
  );

  return server;
}
