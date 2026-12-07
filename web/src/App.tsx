import { useEffect, useState, type FormEvent } from "react";
import { Board, Brand, ConnBadge } from "./board.tsx";
import type { View } from "./reduce.ts";
import { startTask, useTaskStream, type Conn } from "./stream.ts";

const EXAMPLES = [
  "How does an L402 paywall challenge a client with HTTP 402, and how does the preimage prove that the invoice was paid?",
  "Why can a payment cross several channels without trusting the nodes in between?",
];
const DEFAULT_BUDGET = 200;

const taskFromHash = () => new URLSearchParams(window.location.hash.slice(1)).get("task");

export default function App() {
  const [taskId, setTaskId] = useState<string | null>(taskFromHash);
  const [picked, setPicked] = useState<string | null>(null);
  const { view, conn } = useTaskStream(taskId);
  // A lost task never sends task_finished, so view.status stays "running".
  // Nothing more will arrive: stop showing work in progress.
  const live = view.status === "running" && conn.state !== "lost";

  useEffect(() => {
    const onHash = () => setTaskId(taskFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const begin = (id: string) => {
    window.location.hash = `task=${id}`;
    setTaskId(id);
  };

  return (
    <div className="app">
      <Header view={view} conn={conn} picked={picked} onStart={begin} />
      {taskId ? (
        <Board view={view} live={live} />
      ) : (
        <Empty onPick={setPicked} />
      )}
    </div>
  );
}

// -- header -------------------------------------------------------------------

function Header(props: { view: View; conn: Conn; picked: string | null; onStart: (id: string) => void }) {
  const { view, conn, picked, onStart } = props;
  const [question, setQuestion] = useState("");
  const [budget, setBudget] = useState(DEFAULT_BUDGET);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (picked) setQuestion(picked);
  }, [picked]);
  useEffect(() => {
    if (view.question) setQuestion(view.question);
  }, [view.question]);
  const taskTotal = view.budget?.total;
  useEffect(() => {
    if (taskTotal !== undefined) setBudget(taskTotal);
  }, [taskTotal]);

  const running = view.status === "running" && conn.state !== "lost"; // same as App's `live`
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (question.trim().length < 3 || busy) return;
    setBusy(true);
    setError(null);
    try {
      onStart(await startTask(question.trim(), budget));
    } catch (err) {
      setError(`Could not start the task: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <header className="header">
      <Brand />
      <form className="ask" onSubmit={submit}>
        <input
          className="question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask a question for the agent to research…"
          maxLength={500}
          aria-label="Question"
        />
        <label className="budget-in">
          Budget
          <input
            type="number"
            min={0}
            max={DEFAULT_BUDGET}
            step={5}
            value={budget}
            onChange={(e) => setBudget(Math.max(0, Math.min(DEFAULT_BUDGET, Number(e.target.value) || 0)))}
          />
          sats
        </label>
        <button type="submit" disabled={busy || running || question.trim().length < 3}>
          {running ? "Running…" : busy ? "Starting…" : "Start task"}
        </button>
      </form>
      <ConnBadge conn={conn} />
      {error && <div className="form-error" role="alert">{error}</div>}
    </header>
  );
}

function Empty({ onPick }: { onPick: (q: string) => void }) {
  return (
    <main className="empty">
      <h1>No task yet</h1>
      <p>
        Ask a question. The agent searches the seller's notes for free, reads each title and summary, and decides note by
        note whether it is worth <b>25 sats</b>. Every buy and every skip is shown with its reason, and every payment lands
        in the ledger with its Lightning payment hash.
      </p>
      <p className="hint">Pick a question, or set the budget to 30 sats to watch the wallet refuse a payment:</p>
      <div className="examples">
        {EXAMPLES.map((q) => (
          <button key={q} onClick={() => onPick(q)}>{q}</button>
        ))}
      </div>
    </main>
  );
}
