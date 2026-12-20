/**
 * Watch with coach: hidden without the flag; with it, the board plays to each
 * stop, asks, shows the lines, the remember line, and ends on the summary.
 * The fixture is a real worker session (public view), game id replaced.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import WatchWithCoach, { stopHelp } from "./WatchWithCoach";
import spokenChess from "./spokenChess";
import { beatPieces, stepArrows, stepsOfLine } from "./watchSteps";
import FIXTURE from "./watchSession.fixture.json";

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/LichessBoard", () => (props) => {
  global.mockBoardProps = props;
  return <div data-testid="board" data-fen={props.fen} data-interactive={String(Boolean(props.interactive))} />;
}, { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, variant, size, ...rest }) => <button {...rest}>{children}</button>,
}), { virtual: true });
jest.setTimeout(60000);   // the whole-lesson tests are slow on a busy machine
const mockTrack = jest.fn();
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: {
    WATCH_STARTED: "watch_started", WATCH_STOP_REACHED: "watch_stop_reached",
    WATCH_STOP_ANSWERED: "watch_stop_answered", WATCH_FINISHED: "watch_finished", WATCH_CLOSED: "watch_closed",
    WATCH_TRAP_LINE_SHOWN: "watch_trap_line_shown",
  },
  track: (...args) => mockTrack(...args),
}), { virtual: true });

function mockApi({ available, watch }) {
  global.fetch = jest.fn((url) => {
    const body = url.endsWith("/availability") ? { available } : watch;
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
  });
}

const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });

describe("WatchWithCoach", () => {
  let container, root;
  const q = (id) => document.querySelector(`[data-testid="${id}"]`); // the view portals to <body>
  const click = async (id) => {
    const el = q(id);
    if (!el) throw new Error(`missing ${id}: ${document.body.textContent.slice(0, 300)}`);
    await act(async () => { el.click(); });
  };

  beforeEach(() => {
    mockTrack.mockClear();
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("renders nothing without the flag", async () => {
    mockApi({ available: false });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    expect(container.innerHTML).toBe("");
  });

  it.each([[true, "letters on the edge"], [false, "a name on every square"]])("phone %s: %s", async (phone) => {
    const was = window.matchMedia;
    window.matchMedia = (query) => ({ matches: phone && query.includes("max-width"), addEventListener() {}, removeEventListener() {} });
    try {
      mockApi({ available: true, watch: FIXTURE });
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
      await flush();
      await click("watch-open");
      await flush();
      expect(global.mockBoardProps.edgeCoordinates).toBe(phone);
      expect(global.mockBoardProps.showCoordinates).toBe(!phone);
    } finally { window.matchMedia = was; }
  });

  it("says the coach is preparing when the session is not built yet", async () => {
    mockApi({ available: true, watch: { state: "preparing" } });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    expect(q("watch-status").textContent).toMatch(/preparing this game/);
  });

  it("shows the real step and the time left while preparing", async () => {
    mockApi({ available: true, watch: { state: "preparing", progress: {
      stage: "reading", worker_online: true, eta_seconds: 250, fraction: 0.3 } } });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    expect(q("watch-status").textContent).toMatch(/preparing this game/);
    expect(q("watch-eta").textContent).toBe("About 4 minutes left");
    expect(q("watch-step-waiting").getAttribute("data-state")).toBe("done");
    expect(q("watch-step-reading").getAttribute("data-state")).toBe("current");
    expect(q("watch-step-writing").getAttribute("data-state")).toBe("todo");
  });

  it("says plainly when nobody is building games", async () => {
    mockApi({ available: true, watch: { state: "preparing", progress: {
      stage: "waiting", worker_online: false, eta_seconds: 600, fraction: 0.02 } } });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    expect(q("watch-status").textContent).toMatch(/computer is off/);
    expect(q("watch-eta").textContent).toMatch(/as soon as the computer is back on/);
    expect(q("watch-preparing").textContent).not.toMatch(/minutes left/);
  });

  it("keeps checking after a server timeout instead of freezing", async () => {
    jest.useFakeTimers();
    try {
      let calls = 0;
      global.fetch = jest.fn((url) => {
        if (url.endsWith("/availability")) {
          return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ available: true }) });
        }
        calls += 1;
        if (calls === 2) return Promise.resolve({ ok: false, status: 504, json: () => Promise.resolve({}) });
        const body = calls < 3 ? { state: "preparing", progress: { stage: "waiting", worker_online: true, eta_seconds: 300, fraction: 0.02 } }
          : FIXTURE;
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
      });
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
      await flush();
      await click("watch-open");
      await flush();
      expect(q("watch-preparing")).not.toBeNull();
      await act(async () => { jest.advanceTimersByTime(5000); });   // second check: 504
      await flush();
      expect(q("watch-preparing")).not.toBeNull();                 // still waiting, not "could not prepare"
      await act(async () => { jest.advanceTimersByTime(10000); });  // retried: ready
      await flush();
      expect(q("watch-preparing")).toBeNull();
      expect(q("watch-skip")).not.toBeNull();
    } finally {
      jest.useRealTimers();
    }
  });

  it("says Watch is for standard games when the game is a variant", async () => {
    mockApi({ available: true, watch: { state: "unsupported" } });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    expect(q("watch-status").textContent).toMatch(/standard chess games only/);
  });

  it("plays to each stop, shows the lines and the remember line, then the summary", async () => {
    mockApi({ available: true, watch: FIXTURE });
    const stops = FIXTURE.session.stops;
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    expect(global.fetch).toHaveBeenCalledWith("https://api.test/coach/watch/g", expect.objectContaining({ method: "POST" }));

    for (let i = 0; i < stops.length; i += 1) {
      await click("watch-skip");
      expect(q("watch-stop").textContent).toContain(stops[i].beats[0].say);
      expect(q("board").getAttribute("data-fen")).toBe(stops[i].fen);
      await click("watch-show-me");
      for (let b = 1; b < stops[i].beats.length - 1; b += 1) await click("watch-next-beat");
      for (const beat of stops[i].beats) expect(q("watch-stop").textContent).toContain(beat.say);
      expect(q("watch-remember").textContent).toContain(stops[i].remember);
      await click("watch-next-stop");
    }
    await click("watch-skip");
    const end = q("watch-end").textContent;
    for (const s of stops) expect(end).toContain(s.remember);

    const events = mockTrack.mock.calls.map((c) => c[0]);
    expect(events.filter((e) => e === "watch_stop_reached")).toHaveLength(stops.length);
    expect(events.filter((e) => e === "watch_stop_answered")).toHaveLength(stops.length);
    expect(events).toContain("watch_started");
    expect(events).toContain("watch_finished");
  });

  // 20 Dec: a student does not wait for the whole lesson; each stop is shown as it is written.
  describe("while the coach is still writing the stops", () => {
    const all = FIXTURE.session.stops;
    const on = { stage: "writing", worker_online: true, eta_seconds: 40, fraction: 0.8 };
    const part = (n, next, progress = on) => ({ state: "preparing", progress, session: {
      ...FIXTURE.session, stops: all.slice(0, n), partial: true, next_ply: next } });
    let answers;
    const openWith = async (first) => {
      answers = first;
      global.fetch = jest.fn((url) => Promise.resolve({ ok: true, status: 200,
        json: () => Promise.resolve(url.endsWith("/availability") ? { available: true } : answers) }));
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
      await flush();
      await click("watch-open");
      await flush();
    };
    const next = async (body) => {
      answers = body;
      await act(async () => { jest.advanceTimersByTime(2500); });
      await flush();
    };
    const finishStop = async () => {
      const i = Number(/Stop (\d+)/.exec(q("watch-stop").textContent)[1]) - 1;
      await click("watch-show-me");
      for (let b = 1; b < all[i].beats.length - 1; b += 1) await click("watch-next-beat");
      await click("watch-next-stop");
    };
    const taken = () => q("watch-captures")?.querySelectorAll("piece").length || 0;
    beforeEach(() => jest.useFakeTimers());
    afterEach(() => jest.useRealTimers());

    // R155: an old lesson is ready, but its stops wait for the server's trade check.
    it("asks again while a ready lesson's stops are still being checked, and shows them when they pass", async () => {
      const checking = { state: "ready", session: { ...FIXTURE.session, stops: [], partial: true, next_ply: all[0].ply } };
      await openWith(checking);
      expect(q("watch-running").textContent).toMatch(/getting the next stop ready/);
      const asked = global.fetch.mock.calls.length;
      await next({ state: "ready", session: FIXTURE.session });
      expect(global.fetch.mock.calls.length).toBe(asked + 1);
      await click("watch-skip");
      expect(q("watch-stop").textContent).toContain(all[0].beats[0].say);
      await next({ state: "ready", session: FIXTURE.session });
      expect(global.fetch.mock.calls.length).toBe(asked + 1);     // a finished lesson is not asked for again
    });

    it("plays to the first stop, waits there, and goes on as each is written", async () => {
      await openWith(part(0, all[0].ply));
      expect(q("watch-running").textContent).toMatch(/getting the next stop ready/);
      await click("watch-skip");
      expect(q("watch-running").textContent).toMatch(/getting this stop ready/);
      expect(q("watch-skip")).toBeNull();
      const held = q("board").getAttribute("data-fen");
      const tookBefore = taken();
      expect(tookBefore).toBeGreaterThan(0);
      await next(part(0, all[0].ply));
      expect(q("board").getAttribute("data-fen")).toBe(held);      // not a move further

      await next(part(1, all[1].ply));
      expect(q("watch-stop").textContent).toContain(all[0].beats[0].say);
      expect(q("watch-stop").textContent).toContain("Stop 1");
      expect(q("watch-stop").textContent).not.toContain("of 1");   // more may come
      expect(q("board").getAttribute("data-fen")).toBe(all[0].fen);
      expect(taken()).toBe(tookBefore);                            // same board, same pieces taken
      await finishStop();
      await click("watch-skip");
      expect(q("watch-running").textContent).toMatch(/getting this stop ready/);

      await next(FIXTURE);
      expect(q("watch-stop").textContent).toContain(all[1].beats[0].say);
      expect(q("watch-stop").textContent).toContain(`Stop 2 of ${all.length}`);
      for (let i = 1; i < all.length; i += 1) {
        await finishStop();
        await click("watch-skip");
      }
      expect(q("watch-end")).not.toBeNull();
      expect(q("watch-cut")).toBeNull();
      expect(mockTrack.mock.calls.filter((c) => c[0] === "watch_started")).toHaveLength(1);
    });

    it("does not move a student back when another stop arrives while they read this one", async () => {
      await openWith(part(1, all[1].ply));
      await click("watch-skip");
      await click("watch-show-me");
      await next(FIXTURE);
      expect(q("watch-stop").textContent).toContain(all[0].beats[1].say);
      expect(q("watch-show-me")).toBeNull();                       // still on the coach's lines
    });

    it("passes a stop whose words were held back", async () => {
      await openWith(part(0, all[0].ply));
      await click("watch-skip");
      const held = q("board").getAttribute("data-fen");
      await next(part(0, all[1].ply));
      await click("watch-skip");
      expect(q("watch-running").textContent).toMatch(/getting this stop ready/);
      expect(q("board").getAttribute("data-fen")).not.toBe(held);
    });

    it("plays the game out when the rest can't be written, and says so", async () => {
      await openWith(part(1, all[1].ply));
      await click("watch-skip");
      await finishStop();
      await next({ state: "failed" });
      await click("watch-skip");
      expect(q("watch-end").textContent).toContain(all[0].remember);
      expect(q("watch-cut").textContent).toMatch(/could not finish the later stops/);
    });

    it("never says the game had no moment when no stop could be written", async () => {
      await openWith(part(0, all[0].ply));
      await click("watch-skip");
      await next({ state: "failed" });
      expect(q("watch-status").textContent).toMatch(/could not prepare this game/);
      expect(document.body.textContent).not.toMatch(/no moment worth stopping/);
    });

    it("says so when every stop was held", async () => {
      await openWith(part(0, all[0].ply));
      await next({ state: "no_lesson", session: { ...FIXTURE.session, stops: [] } });
      expect(q("watch-status").textContent).toMatch(/can't show this lesson properly/);
    });

    it("keeps the stops on screen when the game is built again from the start", async () => {
      await openWith(part(1, all[1].ply));
      await click("watch-skip");
      await next({ state: "preparing", progress: { ...on, stage: "reading" } });
      await act(async () => { jest.advanceTimersByTime(2500); });
      await next(part(0, all[0].ply));
      expect(q("watch-stop").textContent).toContain(all[0].beats[0].say);
    });

    it("keeps the waiting card while the coach's computer is off", async () => {
      await openWith(part(0, all[0].ply, { ...on, worker_online: false }));
      expect(q("watch-status").textContent).toMatch(/computer is off/);
      expect(q("watch-running")).toBeNull();
    });
  });

  // Mohit, 2026-12-09: "when coach says Bxe6, the move is already done way back".
  it("with the voice on, each move lands when the voice names it", async () => {
    jest.useFakeTimers();
    const said = [];
    window.SpeechSynthesisUtterance = function Utterance(text) { this.text = text; };
    window.speechSynthesis = { speak: (u) => said.push(u), cancel: () => {} };
    try {
      mockApi({ available: true, watch: FIXTURE });
      const stop = FIXTURE.session.stops[0];
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
      await flush();
      await click("watch-open");
      await flush();
      await click("watch-voice");
      await click("watch-skip");
      await click("watch-show-me");
      const fen = () => q("board").getAttribute("data-fen");
      await act(async () => { jest.advanceTimersByTime(2000); });
      expect(fen()).toBe(stop.fen);                       // nothing moves before the voice says it
      const pieces = said.slice(-5);
      expect(pieces.map((u) => u.text)).toEqual([
        "In the game you played ", "pawn to e5, and they took it with ", "pawn takes on e5. After ",
        "knight to c3 and ", "bishop to d6 you are a pawn down, and your opponent is better.",
      ]);
      await act(async () => { pieces[0].onstart(); pieces[1].onstart(); });
      expect(fen()).not.toBe(stop.fen);                   // e5 lands as "pawn to e5" starts
      const afterE5 = fen();
      await act(async () => { jest.advanceTimersByTime(3000); });
      expect(fen()).toBe(afterE5);                        // and waits for the voice again
      await act(async () => { pieces[2].onstart(); pieces[3].onstart(); });
      const afterNc3 = fen();
      expect(afterNc3).not.toBe(afterE5);                 // dxe5 and Nc3 landed with their words
      await act(async () => { pieces[4].onstart(); });
      expect(fen()).not.toBe(afterNc3);                   // Bd6 lands as "bishop to d6" starts
      await act(async () => { pieces[4].onend(); });
    } finally {
      delete window.speechSynthesis;
      delete window.SpeechSynthesisUtterance;
      jest.useRealTimers();
    }
  });

  it("never labels a punishment the opponent missed as what happened in the game", async () => {
    // 2026-12-08: a costly move the opponent did not punish is now a stop; its
    // played line is the punishment that was there, and it did not happen.
    const stop = { ...FIXTURE.session.stops[0] };
    stop.lines = { ...stop.lines, played: { ...stop.lines.played, happened: false } };
    mockApi({ available: true, watch: { ...FIXTURE, session: { ...FIXTURE.session, stops: [stop] } } });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    await click("watch-show-me");
    // The labels (chips), not the fixture's sentences, which were written for a line that happened.
    const labels = Array.from(q("watch-stop").querySelectorAll("*"))
      .filter((el) => el.children.length <= 1).map((el) => el.textContent.trim());
    expect(labels).toContain("What they could have played");
    expect(labels).not.toContain("In the game");
  });

  // Section 8: the opening name, the opening note and the closing card's trap to know.
  const OPENING_SESSION = {
    state: "ready",
    session: {
      game_id: "g", user_color: "white", stops: [],
      moves: ["e2e4", "c7c5", "g1f3", "b8c6", "d2d4", "c5d4", "c2c3", "e7e5"],
      opening: "Sicilian Defense: Open",
      opening_note: { ply: 6, move_number: 4, name: "Sicilian Defense: Open", main_san: "Nxd4", played_san: "c3", is_user: true },
      trap_to_know: { name: "Caro-Kann Smothered Mate", family: "Caro-Kann Defense", setup_plies: 9,
                      moves: ["e4", "c6", "d4", "d5", "Nc3", "dxe4", "Nxe4", "Nd7", "Qe2", "Ngf6", "Nd6#"] },
    },
  };

  it("names the opening and pauses on the opening note while the game plays", async () => {
    jest.useFakeTimers();
    try {
      mockApi({ available: true, watch: OPENING_SESSION });
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
      await flush();
      await click("watch-open");
      await flush();
      expect(q("watch-opening").textContent).toContain("Sicilian Defense: Open");
      for (let i = 0; i < 6; i += 1) await act(async () => { jest.advanceTimersByTime(420); });
      await act(async () => { jest.advanceTimersByTime(0); });
      expect(q("watch-note").textContent).toContain("A main move here is Nxd4. You played c3.");
      await act(async () => { jest.advanceTimersByTime(4000); });
      expect(q("watch-note")).toBeNull();
    } finally {
      jest.useRealTimers();
    }
  });

  it("offers a trap to know from this opening on the closing card and plays its line", async () => {
    jest.useFakeTimers();
    try {
      mockApi({ available: true, watch: OPENING_SESSION });
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
      await flush();
      await click("watch-open");
      await flush();
      await click("watch-skip");
      expect(q("watch-end").textContent).toContain("A trap to know in the Caro-Kann Defense");
      expect(q("watch-end").textContent).toContain("Caro-Kann Smothered Mate");
      const before = q("board").getAttribute("data-fen");
      await click("watch-trap-line");
      for (let i = 0; i < 11; i += 1) await act(async () => { jest.advanceTimersByTime(750); });
      expect(q("board").getAttribute("data-fen")).not.toBe(before);
      expect(q("board").getAttribute("data-fen").startsWith("r1bqkb1r/pp1npppp/2pN1n2/")).toBe(true);
      expect(mockTrack.mock.calls.map((c) => c[0])).toContain("watch_trap_line_shown");
    } finally {
      jest.useRealTimers();
    }
  });

  it("ends on one 'Try one like it' link per idea the server sends, and none without", async () => {
    const NO_STOPS = { state: "ready", session: { game_id: "g", user_color: "white", stops: [],
                                                  moves: ["e2e4", "e7e5", "g1f3"] } };
    mockApi({ available: true, watch: { ...NO_STOPS, follow_up: [
      { idea: "fork", title: "Fork", url: "/training/theme/theme-fork?count=1" },
    ] } });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    expect(q("watch-follow-up").textContent).toContain("Try one like it");
    const links = document.querySelectorAll('[data-testid="watch-follow-up-link"]');
    expect(links).toHaveLength(1);
    expect(links[0].getAttribute("href")).toBe("/training/theme/theme-fork?count=1");
    expect(links[0].textContent).toContain("Fork");

    act(() => root.unmount());
    root = createRoot(container);
    mockApi({ available: true, watch: { ...NO_STOPS, follow_up: [] } });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    expect(q("watch-end")).not.toBeNull();
    expect(q("watch-follow-up")).toBeNull();
  });

  it("names at the end the moments a topic limit left out, and nothing when there are none", async () => {
    // Step 8: a topic is taught at most twice a game; the other times are named, never hidden.
    const session = { game_id: "g", user_color: "white", stops: [], moves: ["e2e4", "e7e5", "g1f3"],
                      more_moments: [
                        { topic: "safety", words: "a piece or pawn left to be taken", moves: [25, 30, 34] },
                        { topic: "missed_win", words: "a chance to win material", moves: [16] },
                      ] };
    mockApi({ available: true, watch: { state: "ready", session } });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    expect(q("watch-more-moments").textContent).toContain("The same ideas came up again");
    const items = [...document.querySelectorAll('[data-testid="watch-more-moment"]')].map((e) => e.textContent);
    expect(items).toEqual(["A piece or pawn left to be taken: moves 25, 30 and 34.",
                           "A chance to win material: move 16."]);

    act(() => root.unmount());
    root = createRoot(container);
    mockApi({ available: true, watch: { state: "ready", session: { ...session, more_moments: [] } } });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    expect(q("watch-end")).not.toBeNull();
    expect(q("watch-more-moments")).toBeNull();
  });

  it("lets the player answer by moving a piece", async () => {
    mockApi({ available: true, watch: FIXTURE });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    await click("watch-answer-move");
    expect(q("board").getAttribute("data-interactive")).toBe("true");
  });

  // Mohit, 2026-12-09: "when I play my move, it doesn't give me anything on that, that
  // should be the starting point" (scope section 12).
  it("reads the player's own move first and plays its line, then the coach's lines", async () => {
    const stop = FIXTURE.session.stops[0];
    const reading = { san: "Bb3", tier: "mistake", best_san: "d4", key: null, line: ["Bb3", "Nxe4", "Re1"],
                      say: "Bb3 is a mistake. d4 is much better. You play Bb3. Your opponent answers Nxe4, taking your pawn. Then you play Re1. At the end of this line, your opponent is better." };
    const tries = [];
    global.fetch = jest.fn((url, opts) => {
      let body = FIXTURE;
      if (url.endsWith("/availability")) body = { available: true };
      if (url.endsWith("/try")) { tries.push(JSON.parse(opts.body)); body = reading; }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
    });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    await click("watch-answer-move");
    await act(async () => { global.mockBoardProps.onMove({ san: "Bb3", fen: stop.fen }); });
    await flush();
    expect(tries).toEqual([{ ply: stop.ply, san: "Bb3", help: stopHelp(stop), attempt: 1 }]);
    expect(tries[0].help).toBe("stop_cued");              // this stop names no idea
    expect(q("watch-try-say").textContent).toBe(reading.say);
    expect(q("watch-next-beat")).toBeNull();               // the coach's lines wait
    await click("watch-try-continue");
    expect(q("watch-stop").textContent).toContain(stop.beats[1].say);
  });

  // Mohit, 2026-12-16 (Step 7): "Give a hint before the answer."
  it("after a wrong try gives a hint and one more try, then the coach's lines", async () => {
    const stop = FIXTURE.session.stops[0];
    const first = { san: "Bb3", tier: "mistake", best_san: "d4", key: null, line: ["Bb3", "Nxe4"],
                    say: "After Bb3, they can take your pawn with Nxe4.",
                    hint: "Hint: look at what your pawn on d2 can do." };
    const second = { san: "d4", tier: "best", best_san: "d4", key: null, line: ["d4"],
                     say: "Well found! d4 is the best move here.", hint: null };
    const tries = [];
    global.fetch = jest.fn((url, opts) => {
      let body = FIXTURE;
      if (url.endsWith("/availability")) body = { available: true };
      if (url.endsWith("/try")) { tries.push(JSON.parse(opts.body)); body = tries.length === 1 ? first : second; }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
    });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    await click("watch-answer-move");
    await act(async () => { global.mockBoardProps.onMove({ san: "Bb3", fen: stop.fen }); });
    await flush();
    expect(q("watch-try-say").textContent).toBe(first.say);
    expect(q("watch-try-hint").textContent).toBe(first.hint);
    expect(q("watch-stop").textContent).not.toContain("d4 is");          // the answer is not given
    await click("watch-try-again");
    expect(q("board").getAttribute("data-interactive")).toBe("true");
    expect(q("watch-hint-held").textContent).toBe(first.hint);            // the hint stays while he tries
    await act(async () => { global.mockBoardProps.onMove({ san: "d4", fen: stop.fen }); });
    await flush();
    expect(tries[1]).toEqual({ ply: stop.ply, san: "d4", help: "hint", attempt: 2 });
    expect(q("watch-try-say").textContent).toBe(second.say);
    expect(q("watch-try-again")).toBeNull();                              // one hint, one more try
    await click("watch-try-continue");
    expect(q("watch-stop").textContent).toContain(stop.beats[1].say);
  });

  it("labels a guess at the opponent's move as a guess, not your move", async () => {
    const opp = { ...FIXTURE.session.stops[0], is_user: false };
    const fixture = { ...FIXTURE, session: { ...FIXTURE.session, stops: [opp] } };
    const reading = { san: "Bb3", tier: "best", best_san: "Bb3", key: null, line: ["Bb3"],
                      say: "Well found! Bb3 is the best move for them here.", hint: null };
    global.fetch = jest.fn((url) => {
      let body = fixture;
      if (url.endsWith("/availability")) body = { available: true };
      if (url.endsWith("/try")) body = reading;
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
    });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    await click("watch-answer-move");
    await act(async () => { global.mockBoardProps.onMove({ san: "Bb3", fen: opp.fen }); });
    await flush();
    expect(q("watch-answer").textContent).toContain("Your guess");
    expect(q("watch-answer").textContent).not.toContain("Your move");
  });

  it("tells the server when Show me shows the lines of the student's own stop", async () => {
    const posts = [];
    global.fetch = jest.fn((url, opts) => {
      if (opts?.method === "POST" && url.includes("/line-shown")) posts.push([url, JSON.parse(opts.body)]);
      const body = url.endsWith("/availability") ? { available: true } : FIXTURE;
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
    });
    const stop = FIXTURE.session.stops[0];
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    await click("watch-show-me");
    expect(stop.is_user).toBe(true);
    expect(posts).toEqual([[`https://api.test/coach/watch/${FIXTURE.session.game_id}/line-shown`, { ply: stop.ply }]]);
  });

  it("sends the help each stop showed: the stop alone, a named idea, or a move to consider", () => {
    expect(stopHelp({ kinds: [] })).toBe("stop_cued");
    expect(stopHelp({ kinds: ["opening"] })).toBe("stop_cued");
    expect(stopHelp({ kinds: ["known_trap"] })).toBe("idea_named");
    expect(stopHelp({ kinds: ["looks_free"] })).toBe("hint");
    expect(stopHelp({ kinds: ["known_trap", "looks_free"] })).toBe("hint");
    expect(stopHelp(null)).toBe("stop_cued");
  });

  it("falls back to the coach's lines when the move cannot be read", async () => {
    jest.useFakeTimers();
    try {
      const stop = FIXTURE.session.stops[0];
      global.fetch = jest.fn((url) => {
        if (url.endsWith("/try")) return Promise.resolve({ ok: false, status: 504, json: () => Promise.resolve({}) });
        const body = url.endsWith("/availability") ? { available: true } : FIXTURE;
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
      });
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
      await flush();
      await click("watch-open");
      await flush();
      await click("watch-skip");
      await click("watch-answer-move");
      await act(async () => { global.mockBoardProps.onMove({ san: "d4", fen: stop.fen }); });
      await flush();
      await act(async () => { jest.advanceTimersByTime(1000); });
      expect(q("watch-stop").textContent).toContain(stop.beats[1].say);
    } finally {
      jest.useRealTimers();
    }
  });
});

// Mohit, 2026-12-04: the voice says "bishop to g4", never "B g 4".
describe("spokenChess", () => {
  const cases = [
    ["A natural move here is Bg4.", "A natural move here is bishop to g4."],
    ["Then Nc6+ is check, and Nxd8 takes their queen.", "Then knight to c6 is check, and knight to d8 takes their queen."],
    ["In the game you played Qa4+, and it is a fork.", "In the game you played queen to a4, and it is a fork."],
    ["Suppose you play Nxd4.", "Suppose you play knight takes on d4."],
    ["You answered e5, you took a pawn with cxd4.", "You answered pawn to e5, you took a pawn with pawn takes on d4."],
    ["Your knight on f3 and the e5 pawn.", "Your knight on f3 and the e5 pawn."],
    ["Castling first with O-O kept it level; O-O-O was slower.", "Castling first with castles short kept it level; castles long was slower."],
    ["Then e8=Q wins.", "Then pawn to e8, promoting to a queen wins."],
    ["QGA Greedy ...b5 Trap (Qf3)", "QGA Greedy pawn to b5 Trap (queen to f3)"],
    ["Your king must go to Kf1.", "Your king must go to f1."],
    ["In the game you pushed e5.", "In the game you pushed the pawn to e5."],
    ["Rxe7 would take the queen, and Qxe1+ is a fork.", "rook to e7 would take the queen, and queen takes on e1 is a fork."],
  ];
  it.each(cases)("%s", (text, spoken) => {
    expect(spokenChess(text)).toBe(spoken);
  });
  // The fixture stop's own position (stop 1, the "trap" line and the played line).
  const FEN = FIXTURE.session.stops[0].fen;
  const pieces = (say, line, from, upto) => beatPieces(say, stepsOfLine(say, FEN, line, from, upto, "x").steps)
    .map((p) => [p.spoken, p.upto]);
  it("splits a beat at the moves the board plays", () => {
    const line = ["d4", "Nxe4", "Re1", "Be7", "Rxe4", "Nf6"];
    expect(pieces("Then you play Re1, and after Be7 you take with Rxe4, a free piece.", line, 2, 5)).toEqual([
      ["Then you play ", 0],
      ["rook to e1, and after ", 1],
      ["bishop to e7 you take with ", 2],
      ["rook takes on e4, a free piece.", 3],
    ]);
  });
  it("plays a move the words skip with the next one they name, and ignores moves off the line", () => {
    const line = ["e5", "dxe5", "Nc3", "Bd6"];
    expect(pieces("Instead of Qh5, you played e5 and later Nc3.", line, 0, 3)).toEqual([
      ["Instead of queen to h5, you played ", 0],
      ["pawn to e5 and later ", 1],
      ["knight to c3.", 3],
    ]);
    expect(pieces("Nothing named here.", line, 0, 0)).toEqual([["Nothing named here.", 0]]);
  });
  it("leaves words that look like squares alone", () => {
    expect(spokenChess("Before you take, look at a8 from the side.")).toBe("Before you take, look at a8 from the side.");
  });
});

describe("CaptureTray", () => {
  // eslint-disable-next-line global-require
  const { CaptureTray } = require("./watchEffects");
  const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
  // Black has lost the g8 knight; White has lost the a1 rook and a pawn.
  const AFTER = "rnbqkb1r/pppppppp/8/8/8/8/1PPPPPPP/1NBQKBNR w Kkq - 0 1";

  it("shows what each side took, from the viewer's side", () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    const root = createRoot(el);
    act(() => { root.render(<CaptureTray baseFen={START} fen={AFTER} userColor="white" />); });
    const rows = el.querySelectorAll('[data-testid="watch-captures"] > div');
    expect(rows[0].textContent).toContain("You took");
    expect(rows[0].querySelectorAll("piece.knight.black")).toHaveLength(1);
    expect(rows[1].textContent).toContain("They took");
    expect([...rows[1].querySelectorAll("piece")].map((p) => p.className)).toEqual(["rook white", "pawn white"]);
    // Side by side in one row that can wrap, each on a light square so a black piece is seen.
    expect(el.querySelector('[data-testid="watch-captures"]').className).toContain("flex-wrap");
    expect(rows[0].querySelector("piece").closest("[class*='--cg-sq-light']")).toBeTruthy();
    act(() => root.unmount());
    el.remove();
  });
});

// Mohit, 2026-12-09: "c3 and d5 could have been with arrows"; mate gets an arrow too.
describe("stepArrows", () => {
  const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
  const steps = (moves, from = 0) => stepsOfLine("", START, moves, from, moves.length, "x").steps;
  it("numbers every move of the beat, the reply side in grey", () => {
    expect(stepArrows(steps(["e4", "e5", "Nf3"]), 0, START, "green")).toEqual([
      ["e2", "e4", "green", "1"], ["e7", "e5", "paleGrey", "2"], ["g1", "f3", "green", "3"]]);
    expect(stepArrows(steps(["e4", "e5", "Nf3"], 2), 0, START, "blue")).toEqual([["g1", "f3", "blue", undefined]]);
  });
  it("adds a red arrow from the checking piece to the king on check and mate", () => {
    const mate = steps(["f3", "e5", "g4", "Qh4#"]);
    const arrows = stepArrows(mate, 4, START, "red");
    expect(arrows[arrows.length - 1]).toEqual(["h4", "e1", "red"]);
    expect(stepArrows(mate, 3, START, "red").some((a) => a[1] === "e1")).toBe(false);   // not yet check
  });
  it("draws only the moves since the board last went back", () => {
    const run = [...steps(["e4", "e5"]), { at: 0, fen: START, move: null, line: "position" }, ...steps(["d4"])];
    expect(stepArrows(run, 1, START, "blue").map((a) => a[1])).toEqual(["e4", "e5"]);
    expect(stepArrows(run, 3, START, "blue").map((a) => a[1])).toEqual(["d4"]);
  });
});

// Mohit, 2026-12-10, 93caa134 move 11: "suppose you answered with g3" and nothing moved.
describe("the board plays what the coach says", () => {
  // eslint-disable-next-line global-require
  const PIRC = require("./watchPirc.fixture.json");
  let container, root;
  const q = (id) => document.querySelector(`[data-testid="${id}"]`);
  const click = async (id) => { await act(async () => { q(id).click(); }); };
  const start = async (watch) => {
    mockApi({ available: true, watch });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    await click("watch-open");
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
  };
  const fen = () => q("board").getAttribute("data-fen");
  const seen = () => [...q("watch-say").children].filter((el) => !el.classList.contains("invisible"))
    .map((el) => el.textContent).join("");

  beforeEach(() => {
    jest.useFakeTimers();
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });
  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    jest.useRealTimers();
  });

  it("plays each move as it is said, one at a time, and no mark is left behind", async () => {
    await start({ state: "ready", session: PIRC });
    await click("watch-skip");
    const stop = PIRC.stops[0];
    expect(global.mockBoardProps.lastMove).toEqual([]);          // clears what was lit before
    const shown = [];
    for (let b = 1; b < stop.beats.length; b += 1) {
      await click(b === 1 ? "watch-show-me" : "watch-next-beat");
      let last = fen();
      const steps = stop.beats[b].steps;
      for (let ms = 0; ms < 12000 && !(shown.length && last === steps[steps.length - 1]?.fen && seen() === stop.beats[b].say); ms += 150) {
        await act(async () => { jest.advanceTimersByTime(150); });
        if (fen() !== last) {
          last = fen();
          const step = steps.find((s) => s.fen === last);
          expect(step).toBeTruthy();
          shown.push(last);
          expect(global.mockBoardProps.lastMove).toEqual(step.move);
          // The words that belong to this move are out by the time it is on the board.
          expect(seen().length).toBeGreaterThan(step.at);
        }
      }
      expect(seen()).toBe(stop.beats[b].say);
    }
    expect(shown).toEqual(stop.beats.flatMap((b) => b.steps.map((s) => s.fen)));
  });

  it("says so plainly when no stop of the game can be shown", async () => {
    await start({ state: "no_lesson", session: { ...PIRC, stops: [] } });
    expect(q("watch-status").textContent).toMatch(/nothing to watch for this game/);
    expect(q("board")).toBeNull();
  });
});
