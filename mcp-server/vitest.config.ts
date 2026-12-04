import { defineConfig } from "vitest/config";

// Unit tests use FakePaymentClient and a fake search: no Lightning node,
// no network, and the SDK's WASM is never loaded.
export default defineConfig({
  test: { environment: "node", include: ["test/**/*.test.ts"] },
});
