// Replay mode (VITE_REPLAY=1): play a recorded task's event log with its
// original timing, through the same reducer and panels as the live page.
// The logs are web/public/replays/*.json, written by scripts/record_replay.py
// from real regtest runs.
import { useEffect, useReducer, useState } from "react";
import { emptyView, type AgentEvent, type View } from "./reduce.ts";
import { viewReducer, type Conn } from "./stream.ts";

export const REPLAY_FORMAT = "l402-agent-market/replay@1";

export type ReplayLog = {
  format: string;
  recorded_at: string;
  network: string;
  question: string;
  budget_total_sats: number;
  mode: string;
  model: string | null;
  settled_on_seller: { payment_hash: string; seller_state: string; amt_paid_sat: number }[];
  events: AgentEvent[];
};

export const RUNS = [
  { id: "budget-200", label: "200-sat budget", blurb: "buys what it needs" },
  { id: "budget-30", label: "30-sat budget", blurb: "the wallet refuses a payment" },
] as const;
export type RunId = (typeof RUNS)[number]["id"];

export const isRunId = (id: string | null): id is RunId => RUNS.some((r) => r.id === id);

/** Check a fetched file is a replay this page can play. */
export function parseReplay(data: unknown): ReplayLog {
  const d = data as Partial<ReplayLog> | null;
  if (!d || d.format !== REPLAY_FORMAT) throw new Error(`not a ${REPLAY_FORMAT} file`);
  if (!Array.isArray(d.events) || d.events.length === 0) throw new Error("the replay has no events");
  if (d.events.at(-1)?.type !== "task_finished") throw new Error("the replay does not end with task_finished");
  return d as ReplayLog;
}

/** When each event plays, in ms from the start: the gaps of the original run. */
export function replaySchedule(events: AgentEvent[]): { atMs: number; event: AgentEvent }[] {
  const sorted = [...events].sort((a, b) => a.seq - b.seq);
  const t0 = sorted[0]?.ts ?? 0;
  return sorted.map((event) => ({ atMs: Math.max(0, Math.round((event.ts - t0) * 1000)), event }));
}

/** Deliver each event at its recorded offset from now. Returns a cancel
 * function; nothing is delivered after it is called. */
export function playEvents(events: AgentEvent[], onEvent: (event: AgentEvent) => void): () => void {
  const timers = replaySchedule(events).map(({ atMs, event }) => setTimeout(() => onEvent(event), atMs));
  return () => timers.forEach(clearTimeout);
}

/** Play `log` from the start; a new `playKey` plays it again. */
export function useReplay(log: ReplayLog | null, playKey: number): { view: View; conn: Conn } {
  const [view, dispatch] = useReducer(viewReducer, null, emptyView);
  const [conn, setConn] = useState<Conn>({ state: "idle" });

  useEffect(() => {
    dispatch({ type: "reset", taskId: null });
    if (!log) {
      setConn({ state: "idle" });
      return;
    }
    dispatch({ type: "reset", taskId: log.events[0].task_id });
    setConn({ state: "replaying" });
    return playEvents(log.events, (event) => {
      dispatch({ type: "event", event });
      if (event.type === "task_finished") setConn({ state: "finished" });
    });
  }, [log, playKey]);

  return { view, conn };
}
