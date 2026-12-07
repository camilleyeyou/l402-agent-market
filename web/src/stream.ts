import { useEffect, useReducer, useRef, useState } from "react";
import { emptyView, reduce, type AgentEvent, type View } from "./reduce.ts";

// The agent sends named SSE events (`event: <type>`), so `onmessage` never
// fires: listen for each type from buyer-agent/agent/events.py.
const EVENT_TYPES = [
  "task_started", "step", "plan", "search", "candidates", "decision", "payment",
  "budget", "refusal", "purchase_failed", "error", "report", "task_finished",
] as const;

export type Conn =
  | { state: "idle" }
  | { state: "connecting" }
  | { state: "live" }
  | { state: "reconnecting"; attempt: number; inSeconds: number }
  | { state: "replaying" }
  | { state: "finished" }
  | { state: "lost"; why: string };

export type StreamAction = { type: "reset"; taskId: string | null } | { type: "event"; event: AgentEvent };

/** The one path from events to the View, for the live stream and for replay. */
export function viewReducer(view: View, a: StreamAction): View {
  return a.type === "reset" ? emptyView(a.taskId) : reduce(view, a.event);
}

/** One SSE message's data, as the live page takes it: the parsed event, or
 * null for unparsable data or a seq already applied (a replay after a
 * reconnect). */
export function acceptStreamData(data: string, lastSeq: number): AgentEvent | null {
  let event: AgentEvent;
  try {
    event = JSON.parse(data) as AgentEvent;
  } catch {
    return null;
  }
  return typeof event.seq === "number" && event.seq > lastSeq ? event : null;
}

/** Follow one task's event stream. Replays from the start, then live;
 * after a drop it resumes after the last seq it applied. */
export function useTaskStream(taskId: string | null): { view: View; conn: Conn } {
  const [view, dispatch] = useReducer(viewReducer, taskId, emptyView);
  const [conn, setConn] = useState<Conn>({ state: taskId ? "connecting" : "idle" });
  const lastSeq = useRef(0);

  useEffect(() => {
    dispatch({ type: "reset", taskId });
    lastSeq.current = 0;
    if (!taskId) {
      setConn({ state: "idle" });
      return;
    }
    let es: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;
    let stopped = false;

    const close = () => {
      es?.close();
      es = null;
    };

    const connect = () => {
      if (stopped) return;
      if (attempt === 0) setConn({ state: "connecting" });
      es = new EventSource(`/api/tasks/${encodeURIComponent(taskId)}/events?after=${lastSeq.current}`);
      es.onopen = () => {
        attempt = 0;
        setConn({ state: "live" });
      };
      for (const type of EVENT_TYPES) {
        es.addEventListener(type, (msg) => {
          const event = acceptStreamData((msg as MessageEvent<string>).data, lastSeq.current);
          if (!event) return;
          lastSeq.current = event.seq;
          dispatch({ type: "event", event });
          if (event.type === "task_finished") {
            // The log ends here. Left open, EventSource would reconnect
            // after the last seq and wait for an event that never comes.
            stopped = true;
            close();
            setConn({ state: "finished" });
          }
        });
      }
      es.onerror = () => {
        if (stopped) return;
        // Reconnect ourselves (with ?after=) so a dead agent, a proxy error
        // or a forgotten task each end in a state the page can name.
        close();
        void retry();
      };
    };

    const retry = async () => {
      try {
        const r = await fetch(`/api/tasks/${encodeURIComponent(taskId)}`);
        if (r.status === 404) {
          stopped = true;
          setConn({ state: "lost", why: "The agent no longer knows this task (it was restarted). Start a new one." });
          return;
        }
      } catch {
        // Agent or proxy unreachable: keep trying.
      }
      if (stopped) return;
      attempt += 1;
      const delay = Math.min(1000 * 2 ** (attempt - 1), 10_000);
      setConn({ state: "reconnecting", attempt, inSeconds: Math.round(delay / 1000) });
      timer = setTimeout(connect, delay);
    };

    connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      close();
    };
  }, [taskId]);

  return { view, conn };
}

export async function startTask(question: string, budgetTotalSats: number): Promise<string> {
  const r = await fetch("/api/tasks", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ question, budget_total_sats: budgetTotalSats }),
  });
  if (!r.ok) {
    let detail = `HTTP ${r.status}`;
    try {
      const body = (await r.json()) as { detail?: unknown };
      if (body.detail) detail += `: ${typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)}`;
    } catch {
      // not JSON (e.g. the proxy's own error page)
    }
    throw new Error(detail);
  }
  return ((await r.json()) as { task_id: string }).task_id;
}
