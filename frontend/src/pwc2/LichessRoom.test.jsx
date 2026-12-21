/**
 * A game against a person, in Play with Coach 2.
 *
 * The rule that matters most: while the game is live there is no coach on the
 * page and nothing but the game is asked for. Breaking it can get a student's
 * own Lichess account marked as a cheat.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import PlayWithCoach2 from "./index";

let mockSearch = "";
const mockGo = jest.fn();
jest.mock("react-router-dom", () => ({
  Navigate: ({ to }) => <div data-testid="sent-to">{to}</div>,
  useNavigate: () => mockGo,
  useSearchParams: () => [new URLSearchParams(mockSearch)],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div data-testid="app-menu">{children}</div>, { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ asChild, children, size, variant, ...p }) => (asChild ? children : <button {...p}>{children}</button>),
}), { virtual: true });
jest.mock("@/components/coach/ResignConfirm", () => ({ open, onResign }) => (
  open ? <button data-testid="resign-yes" onClick={onResign}>yes</button> : null), { virtual: true });
jest.mock("@/components/BoardSoundToggle", () => () => null, { virtual: true });
jest.mock("./CoachPlay2", () => ({ onPlayLichess }) => (
  <button data-testid="coach-page" onClick={onPlayLichess}>coach</button>));
jest.mock("./UnifiedCoachPanel", () => ({
  Speech: ({ words, after }) => <div data-testid="speech">{words} {after}</div>,
}));
let mockBoard = null;
let mockPremove = null;   // what the room can call on the board
jest.mock("./LichessBoard", () => {
  const { forwardRef, useImperativeHandle } = require("react");
  return forwardRef((props, ref) => {
    mockBoard = props;
    useImperativeHandle(ref, () => mockPremove);
    return null;
  });
});
jest.mock("sonner", () => ({ toast: { dismiss: jest.fn() } }), { virtual: true });

const { toast } = require("sonner");
const GAME = {
  game_id: "g1", color: "white", initial_fen: "startpos", moves: "e2e4 e7e5", status: "started", winner: null,
  finished: false, our_turn: true, ticking: "white", white_time_ms: 600000, black_time_ms: 590000, clock_age_ms: 0,
  opponent: { username: "someone", rating: 1500 }, rated: true, stream_alive: true, reconnecting: false,
};
const LOBBY = {
  options: ["10+0", "10+5", "15+10"], default: "10+0", default_rated: true,
  me: { username: "me", rating: 1042 }, blocker: null,
};
const GATE = { on: true, pages: ["play_2"] };
let server;
let asked;

beforeEach(() => {
  jest.useFakeTimers();
  mockSearch = ""; mockBoard = null; asked = [];
  mockPremove = { playPremove: jest.fn(() => true), cancelPremove: jest.fn() };
  mockGo.mockReset(); toast.dismiss.mockReset();
  server = { "/live/state": { playing: false, seeking: false }, "/time-controls": LOBBY, "/page-two": GATE };
  global.fetch = jest.fn((url, options = {}) => {
    const path = String(url).replace(/^.*\/api/, "");
    asked.push(`${options.method || "GET"} ${path}`);
    const hit = Object.keys(server).find((key) => path.includes(key));
    const body = hit ? server[hit] : {};
    const refused = body === "refused";
    return Promise.resolve({ ok: !refused, status: refused ? 403 : 200, json: () => Promise.resolve(refused ? {} : body) });
  });
});
afterEach(() => { jest.useRealTimers(); });

const replies = async () => { for (let i = 0; i < 12; i += 1) await Promise.resolve(); };
const settle = (ms = 0) => act(async () => {
  await replies();
  for (let gone = 0; gone < ms; gone += 250) { jest.advanceTimersByTime(250); await replies(); }
});
// A new account each time: the page gate remembers its answer per account.
let n = 0;
async function open() {
  n += 1;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => { root.render(<PlayWithCoach2 user={{ user_id: `u${n}` }} />); });
  await settle();
  const find = (id) => container.querySelector(`[data-testid="${id}"]`);
  const click = async (id) => { await act(async () => { find(id).click(); }); await settle(); };
  const rerender = async () => {
    await act(async () => { root.render(<PlayWithCoach2 user={{ user_id: `u${n}` }} />); }); await settle();
  };
  return { container, find, click, rerender, done: () => { act(() => root.unmount()); container.remove(); } };
}
const live = (more = {}) => ({ playing: true, seeking: false, game: { ...GAME, ...more } });

describe("a live game", () => {
  it("shows the game and no coach", async () => {
    mockSearch = "play=lichess";
    server["/live/state"] = live();
    const page = await open();
    expect(page.find("lichess-game")).toBeTruthy();
    expect(page.find("coach-page")).toBeNull();
    expect(page.find("speech")).toBeNull();
    expect(page.find("app-menu")).toBeNull();
    expect(mockBoard.disableArrows).toBe(true);
    expect([mockBoard.arrows, mockBoard.circles, mockBoard.highlights]).toEqual([[], [], []]);
    expect(page.container.textContent).toContain("No coaching while you play");
    expect(toast.dismiss).toHaveBeenCalled();
    page.done();
  });

  it("asks the server for nothing but the game", async () => {
    server["/live/state"] = live();
    server["/time-controls"] = "refused";
    const page = await open();
    asked.length = 0;
    await settle(10000);
    expect(new Set(asked)).toEqual(new Set(["GET /coach/play/live/state"]));
    page.done();
  });

  it("opens on a reload even though the page gate is refused", async () => {
    server["/live/state"] = live();
    server["/page-two"] = "refused";
    const page = await open();
    expect(page.find("lichess-game")).toBeTruthy();
    expect(page.find("sent-to")).toBeNull();
    page.done();
  });

  it("does not bring the coach page back when the address changes", async () => {
    mockSearch = "play=lichess";
    const page = await open();
    server["/live/state"] = live();
    await settle(2000);
    mockSearch = "";
    await page.rerender();
    expect(page.find("lichess-game")).toBeTruthy();
    expect(page.find("coach-page")).toBeNull();
    page.done();
  });

  it("takes a premove on their turn, and still sends nothing", async () => {
    // This used to assert the board was FROZEN on their clock. Premove
    // changes that on purpose: the pieces are live so a move can be queued.
    // What must not change is that nothing is sent to Lichess out of turn.
    server["/live/state"] = live({ our_turn: false });
    const page = await open();
    expect([mockBoard.viewOnly, mockBoard.movableColor, mockBoard.premoveColor])
      .toEqual([false, "white", "white"]);

    asked.length = 0;
    await act(async () => { mockBoard.onMove({ from: "g1", to: "f3" }); });
    expect(asked.filter((a) => a.includes("/move"))).toEqual([]);

    server["/live/state"] = live();
    await settle(2000);
    // Still "white" on our own turn, and that is the fix for a real bug:
    // flipping this prop with the turn made LichessBoard destroy and rebuild
    // its chessground the instant the opponent moved, taking the queued
    // premove with it. Chessground refuses to QUEUE one on our turn anyway
    // (isPremovable needs turnColor !== piece.color), so leaving it on costs
    // nothing. LichessRoom.premove.test.jsx holds that proof, with the real
    // board component.
    expect(mockBoard.premoveColor).toBe("white");
    page.done();
  });

  it("freezes the pieces on an earlier move", async () => {
    // Stepping back through the moves is the one place the board really is
    // dead: no move, and no premove either, whatever the clock says.
    server["/live/state"] = live();
    const page = await open();
    expect([mockBoard.viewOnly, mockBoard.movableColor]).toEqual([false, "white"]);
    await page.click("live-nav-prev");
    expect([mockBoard.viewOnly, mockBoard.movableColor, mockBoard.premoveColor])
      .toEqual([true, null, null]);
    asked.length = 0;
    await act(async () => { mockBoard.onMove({ from: "g1", to: "f3" }); });
    expect(asked.filter((a) => a.includes("/move"))).toEqual([]);
    await page.click("live-back-to-live");
    await act(async () => { mockBoard.onMove({ from: "g1", to: "f3" }); });
    expect(asked.filter((a) => a.includes("/move"))).toHaveLength(1);
    page.done();
  });

  it("lets you resign while your own move is still being sent", async () => {
    // The whole room ran on ONE in-flight flag, moves included, so from the
    // moment a piece was released until the move and the poll after it came
    // back, Draw and Resign were both dead. Mohit hit it in a rated game,
    // 21 Dec. Giving up a game must never wait on anything else.
    server["/live/state"] = live();
    const page = await open();
    let hung = false;
    const wasFetch = global.fetch;
    global.fetch = jest.fn((url, options = {}) => {
      const path = String(url).replace(/^.*\/api/, "");
      if (path.includes("/move")) { hung = true; return new Promise(() => {}); }
      return wasFetch(url, options);
    });
    await act(async () => { mockBoard.onMove({ from: "g1", to: "f3" }); });
    expect(hung).toBe(true);

    expect(page.find("live-resign").disabled).toBe(false);
    await act(async () => { page.find("live-resign").click(); });
    await act(async () => { page.find("resign-yes").click(); });
    await settle();
    expect(asked.some((a) => a.includes("/resign"))).toBe(true);
    global.fetch = wasFetch;
    page.done();
  });

  it("lets you give up a game that has not started while the move hangs", async () => {
    server["/live/state"] = live({ moves: "" });
    const page = await open();
    const wasFetch = global.fetch;
    global.fetch = jest.fn((url, options = {}) => (
      String(url).includes("/move") ? new Promise(() => {}) : wasFetch(url, options)));
    await act(async () => { mockBoard.onMove({ from: "e2", to: "e4" }); });
    expect(page.find("live-abort").disabled).toBe(false);
    global.fetch = wasFetch;
    page.done();
  });

  it("a request that never answers gives up instead of freezing the room", async () => {
    server["/live/state"] = live();
    const page = await open();
    const wasFetch = global.fetch;
    // A request that hangs until its signal aborts -- what a real fetch does
    // when the phone loses its signal. A promise that ignores the signal
    // would prove nothing about the timeout.
    global.fetch = jest.fn((url, options = {}) => {
      if (!String(url).includes("/draw")) return wasFetch(url, options);
      return new Promise((_ok, no) => {
        options.signal.addEventListener("abort", () => {
          const stopped = new Error("aborted");
          stopped.name = "AbortError";
          no(stopped);
        });
      });
    });
    await act(async () => { page.find("live-draw").click(); });
    expect(page.find("live-draw").disabled).toBe(true);
    // AbortController fires on a real timer; jest's fake clock drives it.
    await act(async () => { jest.advanceTimersByTime(13000); await replies(); });
    expect(page.find("live-draw").disabled).toBe(false);
    expect(page.container.textContent).toContain("took too long");
    global.fetch = wasFetch;
    page.done();
  });

  it("keeps telling you an action failed, past the next poll", async () => {
    // The poll cleared the error slot every 1.5s, and an action wrote to that
    // same slot. So a resign that failed said nothing: the word was gone
    // before anyone could read it. The link's own error still clears itself.
    server["/live/state"] = live();
    const page = await open();
    const wasFetch = global.fetch;
    global.fetch = jest.fn((url, options = {}) => (
      String(url).includes("/resign")
        ? Promise.resolve({
            ok: false, status: 400,
            json: () => Promise.resolve({ detail: "There is no game in progress." }),
          })
        : wasFetch(url, options)));
    await act(async () => { page.find("live-resign").click(); });
    await act(async () => { page.find("resign-yes").click(); });
    await settle();
    expect(page.find("live-error").textContent).toContain("no game in progress");
    await settle(5000);  // several polls later
    expect(page.find("live-error")).toBeTruthy();
    global.fetch = wasFetch;
    page.done();
  });

  it("fetches the board the moment the push says it moved", async () => {
    // The room learned the opponent had moved from a 1.5s poll, so the board
    // could sit more than a second behind the real game -- and a premove
    // fired 1.5s late is not a premove.
    const feeds = [];
    global.EventSource = function (url) {
      this.url = url;
      this.listeners = {};
      this.addEventListener = (k, fn) => { this.listeners[k] = fn; };
      this.close = () => { this.closed = true; };
      feeds.push(this);
    };
    server["/live/state"] = live();
    const page = await open();

    expect(feeds).toHaveLength(1);
    expect(feeds[0].url).toContain("/coach/play/live/events");

    const before = asked.filter((a) => a.includes("/live/state")).length;
    // No timers advanced: the poll has not come round.
    await act(async () => { feeds[0].listeners.message({ data: "board" }); });
    await settle();
    const after = asked.filter((a) => a.includes("/live/state")).length;
    expect(after).toBeGreaterThan(before);

    page.done();
    delete global.EventSource;
  });

  it("still polls when the push cannot be opened", async () => {
    // A browser or a proxy that cannot hold the connection loses speed and
    // nothing else. The poll is the safety net and it stays.
    global.EventSource = function () { throw new Error("blocked"); };
    server["/live/state"] = live();
    const page = await open();
    const before = asked.filter((a) => a.includes("/live/state")).length;
    await settle(4000);
    const after = asked.filter((a) => a.includes("/live/state")).length;
    expect(after).toBeGreaterThan(before);
    page.done();
    delete global.EventSource;
  });

  it("plays the premove the moment their move lands", async () => {
    server["/live/state"] = live({ our_turn: false });
    const page = await open();

    // Queue one while they think.
    await act(async () => { mockBoard.onPremoveSet("g1", "f3"); });
    expect(mockPremove.playPremove).not.toHaveBeenCalled();

    // Their move arrives.
    server["/live/state"] = live({ our_turn: true });
    await settle(2000);
    expect(mockPremove.playPremove).toHaveBeenCalled();
    page.done();
  });

  it("drops a premove that their move made illegal", async () => {
    // playPremove returns false when the queued move is no longer legal.
    // It must be cleared, not left to fire into a position it was never
    // meant for.
    mockPremove.playPremove = jest.fn(() => false);
    server["/live/state"] = live({ our_turn: false });
    const page = await open();
    await act(async () => { mockBoard.onPremoveSet("g1", "f3"); });
    server["/live/state"] = live({ our_turn: true });
    await settle(2000);
    expect(mockPremove.playPremove).toHaveBeenCalled();
    expect(mockPremove.cancelPremove).toHaveBeenCalled();
    page.done();
  });

  it("drops a premove when the student steps back through the moves", async () => {
    server["/live/state"] = live({ our_turn: false });
    const page = await open();
    await act(async () => { mockBoard.onPremoveSet("g1", "f3"); });
    await page.click("live-nav-prev");
    expect(mockPremove.cancelPremove).toHaveBeenCalled();
    expect(mockPremove.playPremove).not.toHaveBeenCalled();
    page.done();
  });

  it("does not fire a premove after the game is over", async () => {
    server["/live/state"] = live({ our_turn: false });
    const page = await open();
    await act(async () => { mockBoard.onPremoveSet("g1", "f3"); });
    server["/live/state"] = live({ our_turn: true, finished: true, status: "resign", winner: "black" });
    await settle(2000);
    expect(mockPremove.playPremove).not.toHaveBeenCalled();
    page.done();
  });

  it("asks once before it resigns", async () => {
    server["/live/state"] = live();
    const page = await open();
    await page.click("live-resign");
    expect(asked.some((a) => a.includes("/resign"))).toBe(false);
    await page.click("resign-yes");
    expect(asked.some((a) => a.includes("/resign"))).toBe(true);
    page.done();
  });

  it("does not say the link is lost before there was one", async () => {
    server["/live/state"] = live({ white_time_ms: null, black_time_ms: null, reconnecting: true });
    const page = await open();
    expect(page.container.textContent).not.toContain("lost the link");
    server["/live/state"] = live({ reconnecting: true });
    await settle(2000);
    expect(page.container.textContent).toContain("lost the link");
    page.done();
  });
});

describe("when the game is over", () => {
  const over = live({ finished: true, status: "resign", winner: "black", our_turn: false, ticking: null });

  it("opens the review with the coach", async () => {
    server["/live/state"] = over;
    server["/review/"] = { ready: true, imported: true, review_url: "/game/x" };
    mockSearch = "play=lichess";
    const page = await open();
    expect(page.find("live-modal-review").getAttribute("href")).toBe("/game/x");
    await page.click("live-modal-close");
    expect(page.find("live-open-review").getAttribute("href")).toBe("/game/x");
    page.done();
  });

  it("does not show an old result again to a student who comes back", async () => {
    mockSearch = "play=lichess";
    server["/live/state"] = live({ ...over.game, last_event_at: new Date(Date.now() - 3600e3).toISOString() });
    const page = await open();
    expect(page.find("live-result-modal")).toBeNull();
    expect(page.find("lichess-find")).toBeTruthy();
    expect(asked.filter((a) => a.includes("/finish"))).toHaveLength(1);
    page.done();
  });

  it("shows a result that is only minutes old after a reload", async () => {
    mockSearch = "play=lichess";
    server["/live/state"] = live({ ...over.game, last_event_at: new Date(Date.now() - 60e3).toISOString() });
    const page = await open();
    expect(page.find("live-result-modal")).toBeTruthy();
    page.done();
  });

  it("offers no review of a game that was called off", async () => {
    server["/live/state"] = live({ finished: true, status: "aborted", moves: "", our_turn: false });
    mockSearch = "play=lichess";
    const page = await open();
    expect(page.find("live-result-modal")).toBeNull();
    expect(page.container.textContent).toContain("nothing to look at");
    page.done();
  });

  it("asks the page gate again after a game, and goes back to the coach", async () => {
    server["/live/state"] = live();
    server["/page-two"] = "refused";
    const page = await open();
    server["/live/state"] = over;
    server["/page-two"] = GATE;
    await settle(2000);
    await page.click("live-exit");
    expect(page.find("coach-page")).toBeTruthy();
    page.done();
  });
});

describe("before the game", () => {
  beforeEach(() => { mockSearch = "play=lichess"; });

  it("is reached from the coach's page", async () => {
    mockSearch = "";
    const page = await open();
    await page.click("coach-page");
    expect(mockGo).toHaveBeenCalledWith("/play-with-coach-2?play=lichess");
    page.done();
  });

  it("looks for the game that was chosen", async () => {
    const page = await open();
    await page.click("lichess-time-15+10");
    await page.click("lichess-casual");
    await page.click("lichess-find");
    const call = global.fetch.mock.calls.find(([url]) => String(url).endsWith("/live/seek"));
    expect(JSON.parse(call[1].body)).toEqual({ time_control: "15+10", rated: false });
    page.done();
  });

  it("says that rated counts", async () => {
    const page = await open();
    expect(page.find("lichess-rated-note").textContent).toBe("This counts on your Lichess rating, now 1042.");
    page.done();
  });

  it("sends a student with no Lichess account to connect, and back here", async () => {
    server["/time-controls"] = { ...LOBBY, me: {}, blocker: { reason: "lichess_not_connected", message: "You need a free Lichess account." } };
    const page = await open();
    expect(page.find("lichess-find")).toBeNull();
    expect(page.find("lichess-connect").getAttribute("href")).toContain("/oauth/lichess/connect?next=play_2");
    expect(page.container.textContent).toContain("Make a free Lichess account");
    page.done();
  });

  it("stays shut for an account without version 2", async () => {
    server["/page-two"] = { on: false, pages: [] };
    const page = await open();
    expect(page.find("sent-to").textContent).toBe("/play-with-coach");
    page.done();
  });
});
