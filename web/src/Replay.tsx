// The page in replay mode: no backend. Offers the recorded runs and plays
// one with its original timing, rendered by the live page's own panels.
import { useEffect, useState } from "react";
import { Board, Brand, ConnBadge } from "./board.tsx";
import { RUNS, isRunId, parseReplay, useReplay, type ReplayLog, type RunId } from "./replay.ts";

export const QUICK_START_URL = "https://github.com/camilleyeyou/l402-agent-market#quick-start";

const runFromHash = (): RunId => {
  const id = new URLSearchParams(window.location.hash.slice(1)).get("replay");
  return isRunId(id) ? id : RUNS[0].id;
};

export function ReplayBanner() {
  return (
    <div className="replay-banner" role="note">
      Recorded run. These payments were made on a local Bitcoin test network.{" "}
      <a href={QUICK_START_URL}>Run it live with one command.</a>
    </div>
  );
}

export default function Replay() {
  const [runId, setRunId] = useState<RunId>(runFromHash);
  const [log, setLog] = useState<ReplayLog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [playKey, setPlayKey] = useState(0);
  const { view, conn } = useReplay(log, playKey);
  const live = view.status === "running";

  useEffect(() => {
    const onHash = () => setRunId(runFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    const ctl = new AbortController();
    setLog(null);
    setError(null);
    fetch(`${import.meta.env.BASE_URL}replays/${runId}.json`, { signal: ctl.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((d) => setLog(parseReplay(d)))
      .catch((err: unknown) => {
        if (!ctl.signal.aborted) setError(`Could not load the recorded run: ${err instanceof Error ? err.message : String(err)}`);
      });
    return () => ctl.abort();
  }, [runId]);

  const pick = (id: RunId) => {
    window.location.hash = `replay=${id}`;
    setRunId(id);
  };

  return (
    <div className="app">
      <ReplayBanner />
      <header className="header">
        <Brand />
        <div className="replay-controls">
          <div className="runs" role="group" aria-label="Recorded runs">
            {RUNS.map((r) => (
              <button key={r.id} className="run" aria-pressed={r.id === runId} onClick={() => pick(r.id)}>
                <b>{r.label}</b> · {r.blurb}
              </button>
            ))}
          </div>
          <button className="again" onClick={() => setPlayKey((k) => k + 1)} disabled={!log}>
            ↻ Play again
          </button>
        </div>
        <ConnBadge conn={conn} />
        {log && (
          <div className="replay-meta">
            <span className="rq">“{log.question}”</span>
            <span>
              Recorded {log.recorded_at.slice(0, 10)} on {log.network} · {log.model ?? log.mode} · budget {log.budget_total_sats} sats ·
              played with its original timing
            </span>
          </div>
        )}
        {error && <div className="form-error" role="alert">{error}</div>}
      </header>
      <Board view={view} live={live} />
    </div>
  );
}
