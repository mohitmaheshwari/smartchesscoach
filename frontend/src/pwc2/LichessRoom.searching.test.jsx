/**
 * Waiting for an opponent has to look like the product working.
 *
 * Mohit, 2026-12-22, on the live page: "there is no animation or effect when
 * finding new opponent". The page swapped one label to "Looking…" and started
 * a timer over a static start position, so a wait that can run a minute read
 * as a dead button.
 *
 * These tests hold the searching stage to what it must show. They do not test
 * the motion itself -- CSS keyframes are not jsdom's business -- they test
 * that the stage appears only while we are actually looking, that what it
 * says about the pool is the seek we really sent, and that being paired turns
 * the unknown plate into the opponent's real name.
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
jest.mock("@/components/coach/ResignConfirm", () => () => null, { virtual: true });
jest.mock("@/components/BoardSoundToggle", () => () => null, { virtual: true });
jest.mock("./CoachPlay2", () => ({ onPlayLichess }) => (
  <button data-testid="coach-page" onClick={onPlayLichess}>coach</button>));
jest.mock("./UnifiedCoachPanel", () => ({
  Speech: ({ words, after }) => <div data-testid="speech">{words} {after}</div>,
}));
jest.mock("./LichessBoard", () => {
  const { forwardRef } = require("react");
  return forwardRef(() => null);
});
// A NORMAL fake, never { virtual: true }: sonner is installed, and jest 27
// gives a virtual fake a different module id from a normal one, so faking one
// package both ways across files flakes late in a full run and passes alone.
// See noVirtualMockOfInstalledPackage.test.js.
jest.mock("sonner", () => ({ toast: { dismiss: jest.fn() } }));

const LOBBY = {
  options: ["10+0", "10+5", "15+10"], default: "10+0", default_rated: true,
  me: { username: "me", rating: 1042 }, blocker: null,
};
const GATE = { on: true, pages: ["play_2"] };
let server;

beforeEach(() => {
  jest.useFakeTimers();
  // The real page is reached as /play-with-coach-2?play=lichess. Without the
  // parameter the door renders instead of the room, and "no searching stage"
  // would pass for the wrong reason.
  mockSearch = "play=lichess";
  mockGo.mockReset();
  server = { "/live/state": { playing: false, seeking: false }, "/time-controls": LOBBY, "/page-two": GATE };
  global.fetch = jest.fn((url) => {
    const path = String(url).replace(/^.*\/api/, "");
    const hit = Object.keys(server).find((key) => path.includes(key));
    const body = hit ? server[hit] : {};
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
  });
});
afterEach(() => { jest.useRealTimers(); });

const replies = async () => { for (let i = 0; i < 12; i += 1) await Promise.resolve(); };
const settle = (ms = 0) => act(async () => {
  await replies();
  for (let gone = 0; gone < ms; gone += 250) { jest.advanceTimersByTime(250); await replies(); }
});

let n = 0;
async function open() {
  n += 1;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => { root.render(<PlayWithCoach2 user={{ user_id: `u${n}` }} />); });
  await settle();
  const find = (id) => container.querySelector(`[data-testid="${id}"]`);
  return { container, find, done: () => { act(() => root.unmount()); container.remove(); } };
}

const looking = (more = {}) => ({
  playing: false, seeking: true,
  seek: { time_control: "10+0", rated: true },
  ...more,
});

describe("while we are looking for an opponent", () => {
  it("is not on the board before anyone presses anything", async () => {
    const page = await open();
    expect(page.find("lichess-searching")).toBeNull();
    expect(page.find("lichess-find")).not.toBeNull();
    page.done();
  });

  it("puts the searching stage on the board", async () => {
    server["/live/state"] = looking();
    const page = await open();
    const stage = page.find("lichess-searching");
    expect(stage).not.toBeNull();
    expect(page.find("lichess-search-headline").textContent).toBe("Finding an opponent");
    page.done();
  });

  it("names the pool we actually asked for, not a guess", async () => {
    server["/live/state"] = looking({ seek: { time_control: "15+10", rated: false } });
    const page = await open();
    expect(page.find("lichess-searching").textContent).toContain("Casual");
    expect(page.find("lichess-searching").textContent).toContain("15 min + 10s");
    page.done();
  });

  it("turns the unknown plate into the real player when Lichess pairs us", async () => {
    server["/live/state"] = looking({ opponent: { username: "maria", rating: 1500 } });
    const page = await open();
    const stage = page.find("lichess-searching");
    expect(stage.getAttribute("data-paired")).toBe("yes");
    expect(page.find("lichess-search-headline").textContent).toBe("maria");
    page.done();
  });

  it("leaves the board alone once the game is on", async () => {
    server["/live/state"] = {
      playing: true, seeking: false,
      game: {
        game_id: "g1", color: "white", initial_fen: "startpos", moves: "", status: "started",
        winner: null, finished: false, our_turn: true, ticking: "white",
        white_time_ms: 600000, black_time_ms: 600000, clock_age_ms: 0,
        opponent: { username: "someone", rating: 1500 }, rated: true,
        stream_alive: true, reconnecting: false,
      },
    };
    const page = await open();
    expect(page.find("lichess-searching")).toBeNull();
    page.done();
  });
});
