import { describe, expect, it } from "vitest";

import { satsEnv } from "../src/config.js";

describe("satsEnv", () => {
  it("uses the default when unset or empty", () => {
    expect(satsEnv("MCP_BUDGET_TOTAL_SATS", 100, {})).toBe(100);
    expect(satsEnv("MCP_BUDGET_TOTAL_SATS", 100, { MCP_BUDGET_TOTAL_SATS: "" })).toBe(100);
  });

  it("accepts a positive whole number", () => {
    expect(satsEnv("MCP_BUDGET_TOTAL_SATS", 100, { MCP_BUDGET_TOTAL_SATS: "30" })).toBe(30);
  });

  it("refuses 0, which the SDK would read as an unlimited budget", () => {
    expect(() => satsEnv("MCP_BUDGET_TOTAL_SATS", 100, { MCP_BUDGET_TOTAL_SATS: "0" })).toThrow(/>= 1.*no limit/);
  });

  it("refuses negatives, fractions and words", () => {
    for (const bad of ["-5", "2.5", "lots"]) {
      expect(() => satsEnv("X", 1, { X: bad })).toThrow();
    }
  });
});
