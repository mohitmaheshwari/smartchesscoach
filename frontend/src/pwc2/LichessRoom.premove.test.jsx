/**
 * Premove, with the REAL board component.
 *
 * LichessRoom.test.jsx mocks LichessBoard, so it can prove the room asks for a
 * premove and never sees whether the board survives long enough to play one.
 * This file mocks chessground instead -- one level lower -- so the board
 * component is the real thing and its own effects run.
 *
 * What it is here to catch: the board is re-created whenever its interactivity
 * props change. If a premove prop flips when the turn changes, the whole
 * chessground is destroyed and rebuilt the moment the opponent moves, taking
 * the queued premove with it -- and the room then "plays" a premove on a board
 * that has never heard of it. React runs child effects before parent ones, so
 * that happens first and nothing in the room can see it.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import PlayWithCoach2 from "./index";

global.IS_REACT_ACT_ENVIRONMENT = true;

let mockSearch = "";
jest.mock("react-router-dom", () => ({
  Navigate: ({ to }) => <div data-testid="sent-to">{to}</div>,
  useNavigate: () => jest.fn(),
  useSearchParams: () => [new URLSearchParams(mockSearch)],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ asChild, children, size, variant, ...p }) => (asChild ? children : <button {...p}>{children}</button>),
}), { virtual: true });
jest.mock("@/components/coach/ResignConfirm", () => () => null, { virtual: true });
jest.mock("@/components/BoardSoundToggle", () => ({
  __esModule: true,
  default: () => null,
  useAudibleBoard: () => false,
}), { virtual: true });
jest.mock("@/components/BoardCoordinates", () => () => null, { virtual: true });
jest.mock("./CoachPlay2", () => () => null);
jest.mock("./UnifiedCoachPanel", () => ({ Speech: () => null }));
jest.mock("sonner", () => ({ toast: { dismiss: jest.fn() } }), { virtual: true });

// The board library itself. Two jest facts shape this: the factory may not
// reach out of its own scope (it is hoisted), and this project runs with
// resetMocks on, which WIPES a factory's implementation before every test --
// which is why the implementation is installed in beforeEach instead. The
// mock's own call record is the record; `grounds()` reads it back.
jest.mock("chessground", () => ({ Chessground: jest.fn() }));

const Chessground = () => require("chessground").Chessground;
const makeGround = (el, config) => ({
  config,
  premove: null,
  destroyed: false,
  played: [],
  state: { movable: { dests: new Map() }, pieces: new Map() },
  set: jest.fn(),
  setAutoShapes: jest.fn(),
  selectSquare: jest.fn(),
  getKeyAtDomPos: jest.fn(),
  destroy: jest.fn(function () { this.destroyed = true; }),
  playPremove: jest.fn(function () {
    this.played.push(this.premove);
    const had = Boolean(this.premove);
    this.premove = null;
    return had;
  }),
  cancelPremove: jest.fn(function () { this.premove = null; }),
});
/** Every board built so far, in order. */
const grounds = () => Chessground().mock.results.map((r) => r.value).filter(Boolean);
/** The board that is on screen right now. */
const liveGround = () => grounds().filter((g) => !g.destroyed).pop();

const GAME = {
  game_id: "g1", color: "white", initial_fen: "startpos", moves: "e2e4 e7e5",
  status: "started", winner: null, finished: false, our_turn: true,
  ticking: "white", white_time_ms: 600000, black_time_ms: 590000, clock_age_ms: 0,
  opponent: { username: "someone", rating: 1500 }, rated: true,
  stream_alive: true, reconnecting: false,
};
const LOBBY = {
  options: ["10+0", "10+5", "15+10"], default: "10+0", default_rated: true,
  me: { username: "me", rating: 1042 }, blocker: null,
};
let server;

beforeEach(() => {
  jest.useFakeTimers();
  mockSearch = "play=lichess";
  Chessground().mockClear();
  Chessground().mockImplementation(makeGround);
  server = {
    "/live/state": { playing: false, seeking: false },
    "/time-controls": LOBBY,
    "/page-two": { on: true, pages: ["play_2"] },
  };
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
const live = (more = {}) => ({ playing: true, seeking: false, game: { ...GAME, ...more } });

let n = 0;
async function open() {
  n += 1;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => { root.render(<PlayWithCoach2 user={{ user_id: `p${n}` }} />); });
  await settle();
  return { container, done: () => { act(() => root.unmount()); container.remove(); } };
}

describe("a premove survives the opponent's move", () => {
  it("does not rebuild the board when the turn changes", async () => {
    server["/live/state"] = live({ our_turn: false });
    const page = await open();
    const built = grounds().length;
    const onScreen = liveGround();
    expect(onScreen).toBeTruthy();

    server["/live/state"] = live({ our_turn: true });
    await settle(2000);

    // No NEW board, and the one the student was looking at is still the one
    // they are looking at. Before the fix this was built + 1, and the old
    // board -- holding the premove -- was destroyed.
    expect(grounds().length).toBe(built);
    expect(onScreen.destroyed).toBe(false);
    expect(liveGround()).toBe(onScreen);
    page.done();
  });

  it("plays the queued premove on the same board the student queued it on", async () => {
    server["/live/state"] = live({ our_turn: false });
    const page = await open();

    const ground = liveGround();
    // What chessground does when the student drags on the opponent's clock.
    await act(async () => {
      ground.premove = "g1f3";
      ground.config.premovable.events.set("g1", "f3");
    });

    server["/live/state"] = live({ our_turn: true });
    await settle(2000);

    expect(ground.destroyed).toBe(false);
    expect(ground.playPremove).toHaveBeenCalled();
    expect(ground.played).toEqual(["g1f3"]);
    page.done();
  });

  it("has premove enabled on the board while the game is live", async () => {
    server["/live/state"] = live({ our_turn: false });
    const page = await open();
    expect(liveGround().config.premovable.enabled).toBe(true);

    // Still enabled on our own turn: chessground itself refuses to queue one
    // there (isPremovable needs turnColor !== piece.color), so leaving it on
    // costs nothing and keeps the board from being rebuilt every move.
    server["/live/state"] = live({ our_turn: true });
    await settle(2000);
    expect(liveGround().config.premovable.enabled).toBe(true);
    page.done();
  });
});
