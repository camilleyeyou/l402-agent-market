import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.tsx";
import Replay from "./Replay.tsx";
import "./styles.css";

// Fixed at build time: VITE_REPLAY=1 builds the backend-free replay page
// (vercel.json); otherwise the live page that talks to the agent via /api.
const REPLAY = import.meta.env.VITE_REPLAY === "1";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {REPLAY ? <Replay /> : <App />}
  </StrictMode>,
);
