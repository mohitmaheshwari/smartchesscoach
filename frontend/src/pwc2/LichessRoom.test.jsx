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
jest.mock("./LichessBoard", () => (props) => { mockBoard = props; return null; });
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

  it("freezes the pieces on their turn and on an earlier move", async () => {
    server["/live/state"] = live({ our_turn: false });
    const page = await open();
    expect([mockBoard.viewOnly, mockBoard.movableColor]).toEqual([true, null]);
    server["/live/state"] = live();
    await settle(2000);
    expect([mockBoard.viewOnly, mockBoard.movableColor]).toEqual([false, "white"]);
    await page.click("live-nav-prev");
    expect([mockBoard.viewOnly, mockBoard.movableColor]).toEqual([true, null]);
    asked.length = 0;
    await act(async () => { mockBoard.onMove({ from: "g1", to: "f3" }); });
    expect(asked.filter((a) => a.includes("/move"))).toEqual([]);
    await page.click("live-back-to-live");
    await act(async () => { mockBoard.onMove({ from: "g1", to: "f3" }); });
    expect(asked.filter((a) => a.includes("/move"))).toHaveLength(1);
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
