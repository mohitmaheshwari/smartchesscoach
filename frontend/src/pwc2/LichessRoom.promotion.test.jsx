/**
 * Promotion in the live Lichess room, with the REAL board component.
 *
 * Two things are under test, and the second is the one that was broken on
 * prod. The student may now pick the piece. And whatever they pick -- queen
 * included -- the move must leave as a legal UCI: the fifth letter used to be
 * worked out in useLiveLichessGame from `moveData.piece`, a field no board has
 * ever sent, so `promoting` was always false and a promotion went to Lichess
 * as "e7e8". Lichess needs "e7e8q".
 *
 * chessground is mocked one level down, as in LichessRoom.premove.test.jsx,
 * so the board component and its own effects are the real thing.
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

// This project runs with resetMocks on, which wipes a factory's implementation
// before every test -- hence the install in beforeEach.
jest.mock("chessground", () => ({ Chessground: jest.fn() }));

const Chessground = () => require("chessground").Chessground;
const makeGround = (el, config) => ({
  config,
  premove: null,
  destroyed: false,
  state: { movable: { dests: new Map() }, pieces: new Map() },
  set: jest.fn(function (next) { this.config = { ...this.config, ...next }; }),
  setAutoShapes: jest.fn(),
  selectSquare: jest.fn(),
  getKeyAtDomPos: jest.fn(),
  destroy: jest.fn(function () { this.destroyed = true; }),
  playPremove: jest.fn(() => false),
  cancelPremove: jest.fn(),
});
const grounds = () => Chessground().mock.results.map((r) => r.value).filter(Boolean);
const liveGround = () => grounds().filter((g) => !g.destroyed).pop();

// A white pawn one square from promoting, and White to move. Kings only
// besides, so every legal move here is the pawn's or the king's. Their king
// stands on g8, OFF the promotion square: on e8 it would block the pawn and
// there would be no promotion to test (it did, the first time).
const ONE_SQUARE_SHORT = "6k1/4P3/8/8/8/8/8/4K3 w - - 0 1";

const GAME = {
  game_id: "g1", color: "white", initial_fen: ONE_SQUARE_SHORT, moves: "",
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
    "/live/state": { playing: true, seeking: false, game: GAME },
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

/** Every move this page has sent to the server, in order. */
const sent = () => global.fetch.mock.calls
  .filter(([url]) => String(url).includes("/live/move"))
  .map(([, options]) => JSON.parse(options.body).uci);

/** What chessground does when the student drags a piece. */
const drag = (orig, dest) => act(async () => {
  liveGround().config.movable.events.after(orig, dest, {});
  await replies();
});

describe("the student picks the piece", () => {
  it("asks instead of queening, and sends what was picked", async () => {
    const page = await open();
    await drag("e7", "e8");

    // Nothing has been played: the picker is up and the move is not out.
    expect(page.container.querySelector('[data-testid="promotion-choice"]')).toBeTruthy();
    expect(sent()).toEqual([]);

    await act(async () => {
      page.container.querySelector('[data-testid="promote-r"]').click();
      await replies();
    });
    await settle();

    // A rook, and a UCI Lichess will take. Before the fix this was "e7e8".
    expect(sent()).toEqual(["e7e8r"]);
    expect(page.container.querySelector('[data-testid="promotion-choice"]')).toBeFalsy();
    page.done();
  });

  it("offers all four pieces, queen first", async () => {
    const page = await open();
    await drag("e7", "e8");
    const offered = ["q", "r", "b", "n"].map(
      (piece) => page.container.querySelector(`[data-testid="promote-${piece}"]`));
    expect(offered.every(Boolean)).toBe(true);
    // Queen first, so the common answer is where the hand already is.
    expect(offered[0].getAttribute("aria-label")).toBe("Queen");
    page.done();
  });

  it("takes the move back if the student clicks away", async () => {
    const page = await open();
    await drag("e7", "e8");
    await act(async () => {
      page.container.querySelector('[data-testid="promotion-choice"]').click();
      await replies();
    });
    expect(sent()).toEqual([]);
    expect(page.container.querySelector('[data-testid="promotion-choice"]')).toBeFalsy();
    page.done();
  });

  it("does not ask about a move that is not a promotion", async () => {
    const page = await open();
    await drag("e1", "d1");
    await settle();
    expect(page.container.querySelector('[data-testid="promotion-choice"]')).toBeFalsy();
    expect(sent()).toEqual(["e1d1"]);
    page.done();
  });
});
