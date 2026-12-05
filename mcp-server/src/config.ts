/** A positive whole number of sats from the environment, or the default.
 *
 * 0 is refused: the SDK's WasmBudgetConfig reads a 0 limit as "no limit"
 * (and 0 max fee is not a useful setting), so MCP_BUDGET_TOTAL_SATS=0 would
 * silently be an unlimited wallet. */
export function satsEnv(name: string, dflt: number, env: NodeJS.ProcessEnv = process.env): number {
  const raw = env[name];
  if (raw === undefined || raw === "") return dflt;
  const n = Number(raw);
  if (!Number.isInteger(n) || n < 1) {
    throw new Error(
      `${name} must be a whole number of sats >= 1 (the SDK treats 0 as no limit), got ${JSON.stringify(raw)}`,
    );
  }
  return n;
}
