// A recorded run must render exactly what the live page rendered for it.
//
// Both paths below end in the same viewReducer and the same panels
// (board.tsx): the live one takes the log as SSE data strings through
// acceptStreamData (with a reconnect that re-sends from the start), the
// replay one takes it in replaySchedule order. The markup must match.
import { readFileSync, readdirSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Board, Ledger } from "./board.tsx";
import { QUICK_START_URL, ReplayBanner } from "./Replay.tsx";
import { emptyView, reduceAll, type AgentEvent, type View } from "./reduce.ts";
import { RUNS, parseReplay, playEvents, replaySchedule, type ReplayLog } from "./replay.ts";
import { acceptStreamData, viewReducer } from "./stream.ts";

const DIR = new URL("../public/replays/", import.meta.url);
const load = (id: string): ReplayLog => parseReplay(JSON.parse(readFileSync(new URL(`${id}.json`, DIR), "utf8")));

function viaLiveStream(events: AgentEvent[]): View {
  let view = viewReducer(emptyView(), { type: "reset", taskId: events[0].task_id });
  let last = 0;
  const deliver = (data: string) => {
    const event = acceptStreamData(data, last);
    if (!event) return;
    last = event.seq;
    view = viewReducer(view, { type: "event", event });
  };
  const sse = events.map((e) => JSON.stringify(e));
  sse.slice(0, Math.floor(sse.length / 2)).forEach(deliver);
  deliver("{not json");
  sse.forEach(deliver); // reconnect: the agent re-sends from the start
  return view;
}

function viaReplay(log: ReplayLog): View {
  let view = viewReducer(emptyView(), { type: "reset", taskId: log.events[0].task_id });
  for (const { event } of replaySchedule(log.events)) view = viewReducer(view, { type: "event", event });
  return view;
}

describe("recorded replays", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("ships exactly the runs the page offers", () => {
    const files = readdirSync(DIR).filter((f) => f.endsWith(".json")).sort();
    expect(files).toEqual(RUNS.map((r) => `${r.id}.json`).sort());
  });

  for (const run of RUNS) {
    describe(run.id, () => {
      const log = load(run.id);

      it("is a complete regtest run in llm mode, seq 1..n", () => {
        expect(log.network).toBe("regtest");
        expect(log.mode).toBe("llm");
        expect(log.events.map((e) => e.seq)).toEqual(log.events.map((_, i) => i + 1));
        expect(log.events[0].type).toBe("task_started");
        expect(log.events.at(-1)).toMatchObject({ type: "task_finished", status: "done" });
      });

      it("plays with the original timing", () => {
        const sched = replaySchedule(log.events);
        const t0 = log.events[0].ts;
        sched.forEach(({ atMs, event }, i) => {
          expect(event).toBe(log.events[i]);
          expect(atMs).toBe(Math.round((event.ts - t0) * 1000));
          if (i > 0) expect(atMs).toBeGreaterThanOrEqual(sched[i - 1].atMs);
        });
      });

      it("plays each event at its recorded offset (fake clock)", () => {
        vi.useFakeTimers();
        const start = Date.now();
        const got: { seq: number; at: number }[] = [];
        playEvents(log.events, (e) => got.push({ seq: e.seq, at: Date.now() - start }));
        const sched = replaySchedule(log.events);
        const end = sched.at(-1)!.atMs;
        vi.advanceTimersByTime(end - 1);
        expect(got.length).toBe(sched.filter((s) => s.atMs < end).length); // nothing early
        vi.advanceTimersByTime(1);
        expect(got).toEqual(sched.map((s) => ({ seq: s.event.seq, at: s.atMs })));
        expect(end).toBeGreaterThan(5000); // a real run's pace, not instant
      });

      it("play again: cancel mid-run, restart, same final page and no duplicates", () => {
        vi.useFakeTimers();
        let view = emptyView();
        let seqs: number[] = [];
        const play = () => {
          view = viewReducer(view, { type: "reset", taskId: log.events[0].task_id }); // as useReplay does
          seqs = [];
          return playEvents(log.events, (event) => {
            seqs.push(event.seq);
            view = viewReducer(view, { type: "event", event });
          });
        };
        const cancel = play();
        vi.advanceTimersByTime(replaySchedule(log.events).at(-1)!.atMs / 2);
        expect(seqs.length).toBeGreaterThan(0);
        expect(seqs.length).toBeLessThan(log.events.length);
        cancel();
        expect(vi.getTimerCount()).toBe(0);
        play();
        vi.advanceTimersByTime(60_000);
        expect(seqs).toEqual(log.events.map((e) => e.seq));
        expect(renderToStaticMarkup(<Board view={view} live={false} />)).toBe(
          renderToStaticMarkup(<Board view={viaReplay(log)} live={false} />),
        );
      });

      it("renders the same ledger and page as the live stream", () => {
        const live = viaLiveStream(log.events);
        const replay = viaReplay(log);
        const ledgerLive = renderToStaticMarkup(<Ledger rows={live.ledger} />);
        expect(renderToStaticMarkup(<Ledger rows={replay.ledger} />)).toBe(ledgerLive);
        expect(renderToStaticMarkup(<Board view={replay} live={false} />)).toBe(
          renderToStaticMarkup(<Board view={live} live={false} />),
        );
        // and the same rows the check scripts derive (web/scripts/ledger.ts)
        expect(replay.ledger).toEqual(reduceAll(log.events, emptyView(log.events[0].task_id)).ledger);
      });

      it("ledger shows every payment that settled on lnd-seller, with its full hash", () => {
        const view = viaReplay(log);
        const paid = view.ledger.filter((r) => r.status === "paid");
        expect(paid.map((r) => r.payment_hash)).toEqual(log.settled_on_seller.map((s) => s.payment_hash));
        expect(log.settled_on_seller.every((s) => s.seller_state === "SETTLED" && s.amt_paid_sat === 25)).toBe(true);
        const html = renderToStaticMarkup(<Ledger rows={view.ledger} />);
        for (const s of log.settled_on_seller) expect(html).toContain(`data-payment-hash="${s.payment_hash}"`);
        expect(view.budget?.spent).toBe(25 * paid.length);
      });
    });
  }

  it("the 30-sat run ends in a wallet refusal; the 200-sat run does not", () => {
    const low = viaReplay(load("budget-30"));
    expect(low.refusal).not.toBeNull();
    expect(low.ledger.some((r) => r.status === "refused" && r.payment_hash === null)).toBe(true);
    expect(viaReplay(load("budget-200")).refusal).toBeNull();
  });

  it("shows the recorded-run banner with the quick start link", () => {
    const html = renderToStaticMarkup(<ReplayBanner />);
    expect(html).toContain(
      "Recorded run. These payments were made on a local Bitcoin test network. " +
        `<a href="${QUICK_START_URL}">Run it live with one command.</a>`,
    );
    expect(QUICK_START_URL).toMatch(/#quick-start$/);
  });
});
