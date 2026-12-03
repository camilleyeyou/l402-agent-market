import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The page and the agent share one origin: /api/* is proxied to the buyer
// agent, so the browser needs no CORS and the SSE stream stays same-origin.
// Used by both `vite` (dev) and `vite preview` (built page).
const agent = process.env.AGENT_URL ?? "http://127.0.0.1:8090";
const proxy = {
  "/api": {
    target: agent,
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/api/, ""),
  },
};

export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 5173, strictPort: true, proxy },
  preview: { host: "127.0.0.1", port: 4173, strictPort: true, proxy },
});
