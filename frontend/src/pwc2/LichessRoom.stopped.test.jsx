/**
 * The keyboard works, and the room says why the board has stopped.
 *
 * Four things Mohit reported or that the audit of 23 Dec 2026 found missing:
 *
 *  1. The arrow keys did nothing. `boardView` in useLiveLichessGame.js says in
 *     writing that stepping back through your own moves is what every chess
 *     client does with the arrows -- and nothing was ever wired to a key.
 *  2. The opponent closing their tab was invisible. Lichess sends
 *     `opponentGone` with a countdown to claiming the win; the word appeared
 *     nowhere in the repository.
 *  3. Lichess's own "move in N seconds or the game is called off" deadline
 *     (`expiration` in gameState) was dropped.
 *  4. A takeback proposal was dropped, so it expired without the student ever
 *     hearing about it.
 *
 * `sonner` is faked WITHOUT `{virtual: true}` on purpose: it is an installed
 * package (2.0.7), and faking an installed package both ways across files
 * gives jest 27 two module ids for it and flakes late in a full run.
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
jest.mock("@/components/BoardSoundToggle", () => () => null, { virtual: true });
jest.mock("./CoachPlay2", () => () => null);
jest.mock("./UnifiedCoachPanel", () => ({ Speech: () => null }));
jest.mock("sonner", () => ({ toast: { dismiss: jest.fn() } }));
let mockBoard = null;
jest.mock("./LichessBoard", () => {
  const { forwardRef, useImperativeHandle } = require("react");
  return forwardRef((props, ref) => {
    mockBoard = props;
    useImperativeHandle(ref, () => ({ playPremove: () => false, cancelPremove: () => {} }));
    return null;
  });
});

const GAME = {
  game_id: "g1", color: "white", initial_fen: "startpos", moves: "e2e4 e7e5 g1f3",
  status: "started", winner: null, finished: false, our_turn: false,
  ticking: "black", white_time_ms: 600000, black_time_ms: 590000, clock_age_ms: 0,
  opponent: { username: "someone", rating: 1500 }, rated: true,
  stream_alive: true, reconnecting: false,
  opponent_gone: false, claim_win_in_ms: null, takeback_from: null, move_deadline_ms: null,
};
const LOBBY = {
  options: ["10+0", "10+5", "15+10"], default: "10+0", default_rated: true,
  me: { username: "me", rating: 1042 }, blocker: null,
};
let server;
let asked;

beforeEach(() => {
  jest.useFakeTimers();
  mockSearch = "play=lichess";
  mockBoard = null;
  asked = [];
  server = {
    "/live/state": { playing: false, seeking: false },
    "/time-controls": LOBBY,
    "/page-two": { on: true, pages: ["play_2"] },
  };
  global.fetch = jest.fn((url, options = {}) => {
    const path = String(url).replace(/^.*\/api/, "");
    asked.push(`${options.method || "GET"} ${path}`);
    const hit = Object.keys(server).find((key) => path.includes(key));
    const body = hit ? server[hit] : {};
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
  });
});
afterEach(() => {
  jest.useRealTimers();
  document.querySelectorAll('[role="dialog"]').forEach((el) => el.remove());
});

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
  await act(async () => { root.render(<PlayWithCoach2 user={{ user_id: `k${n}` }} />); });
  await settle();
  const find = (id) => container.querySelector(`[data-testid="${id}"]`);
  const click = async (id) => { await act(async () => { find(id).click(); }); await settle(); };
  const press = async (key, target) => {
    await act(async () => {
      (target || window).dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
    });
    await settle();
  };
  return { container, find, click, press, done: () => { act(() => root.unmount()); container.remove(); } };
}

// -------------------------------------------------------- the arrow keys

describe("the arrow keys step through the game", () => {
  it("goes back a move on the left arrow and shows the way back", async () => {
    server["/live/state"] = live();
    const page = await open();
    const liveFen = mockBoard.fen;
    // On the live position there is nothing to go back to.
    expect(page.find("live-back-to-live")).toBeNull();

    await page.press("ArrowLeft");

    expect(mockBoard.fen).not.toBe(liveFen);
    expect(page.find("live-back-to-live")).toBeTruthy();
    page.done();
  });

  it("goes forward again on the right arrow", async () => {
    server["/live/state"] = live();
    const page = await open();
    const liveFen = mockBoard.fen;
    await page.press("ArrowLeft");
    await page.press("ArrowLeft");
    const twoBack = mockBoard.fen;

    await page.press("ArrowRight");

    expect(mockBoard.fen).not.toBe(twoBack);
    expect(mockBoard.fen).not.toBe(liveFen);
    page.done();
  });

  it("jumps to the first position and back to the live game", async () => {
    server["/live/state"] = live();
    const page = await open();
    const liveFen = mockBoard.fen;

    await page.press("Home");
    expect(mockBoard.fen).toContain("rnbqkbnr/pppppppp");

    await page.press("End");
    expect(mockBoard.fen).toBe(liveFen);
    expect(page.find("live-back-to-live")).toBeNull();
    page.done();
  });

  it("never steps past either end of the game", async () => {
    server["/live/state"] = live();
    const page = await open();
    const liveFen = mockBoard.fen;

    for (let i = 0; i < 8; i += 1) await page.press("ArrowLeft");
    expect(mockBoard.fen).toContain("rnbqkbnr/pppppppp");
    for (let i = 0; i < 8; i += 1) await page.press("ArrowRight");
    expect(mockBoard.fen).toBe(liveFen);
    expect(page.find("live-back-to-live")).toBeNull();
    page.done();
  });

  it("leaves the keys alone while someone is typing", async () => {
    server["/live/state"] = live();
    const page = await open();
    const liveFen = mockBoard.fen;
    const box = document.createElement("input");
    page.container.appendChild(box);

    await page.press("ArrowLeft", box);

    expect(mockBoard.fen).toBe(liveFen);
    page.done();
  });

  it("leaves the keys alone while a dialog is open", async () => {
    server["/live/state"] = live();
    const page = await open();
    const liveFen = mockBoard.fen;
    const dialog = document.createElement("div");
    dialog.setAttribute("role", "dialog");
    document.body.appendChild(dialog);

    await page.press("ArrowLeft");

    expect(mockBoard.fen).toBe(liveFen);
    page.done();
  });

  it("sends nothing to Lichess while stepping through the game", async () => {
    server["/live/state"] = live();
    const page = await open();
    asked.length = 0;

    await page.press("ArrowLeft");
    await page.press("ArrowLeft");
    await page.press("Home");

    expect(asked.filter((a) => a.startsWith("POST"))).toEqual([]);
    page.done();
  });

  it("stops listening once the room is gone", async () => {
    server["/live/state"] = live();
    const page = await open();
    page.done();
    // No error, and nothing left behind to act on an unmounted tree.
    await act(async () => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft" }));
    });
  });
});

// ---------------------------------------------------- the opponent leaves

describe("the opponent leaves the game", () => {
  it("says so, instead of showing a board that will not move", async () => {
    server["/live/state"] = live({ opponent_gone: true, claim_win_in_ms: 30000 });
    const page = await open();
    const card = page.find("live-opponent-gone");
    expect(card).toBeTruthy();
    expect(card.textContent).toContain("left the game");
    expect(page.find("live-claim-wait")).toBeTruthy();
    expect(page.find("live-claim-win")).toBeNull();
    page.done();
  });

  it("offers the win once Lichess allows it, and takes it", async () => {
    server["/live/state"] = live({ opponent_gone: true, claim_win_in_ms: 0 });
    const page = await open();
    expect(page.find("live-claim-wait")).toBeNull();
    expect(page.find("live-claim-win")).toBeTruthy();

    await page.click("live-claim-win");

    expect(asked).toContain("POST /coach/play/live/claim-victory");
    page.done();
  });

  it("waits quietly when Lichess offers no claim at all", async () => {
    server["/live/state"] = live({ opponent_gone: true, claim_win_in_ms: null });
    const page = await open();
    const card = page.find("live-opponent-gone");
    expect(card.textContent).toContain("may come back");
    expect(page.find("live-claim-win")).toBeNull();
    page.done();
  });

  it("takes the notice away when they come back", async () => {
    server["/live/state"] = live({ opponent_gone: true, claim_win_in_ms: 30000 });
    const page = await open();
    expect(page.find("live-opponent-gone")).toBeTruthy();

    server["/live/state"] = live({ opponent_gone: false, claim_win_in_ms: null });
    await settle(2000);

    expect(page.find("live-opponent-gone")).toBeNull();
    page.done();
  });

  it("says nothing about it once the game is over", async () => {
    server["/live/state"] = live({
      opponent_gone: false, claim_win_in_ms: null, finished: true, status: "timeout", winner: "white",
    });
    const page = await open();
    expect(page.find("live-opponent-gone")).toBeNull();
    page.done();
  });
});

// ----------------------------------------------------- the other two gaps

describe("the deadline and the takeback", () => {
  it("shows how long the opponent has to move", async () => {
    server["/live/state"] = live({ move_deadline_ms: 20000, our_turn: false });
    const page = await open();
    expect(page.find("live-move-deadline").textContent).toMatch(/They have \d+s to move/);
    page.done();
  });

  it("shows our own deadline in our own words", async () => {
    server["/live/state"] = live({ move_deadline_ms: 20000, our_turn: true, ticking: "white" });
    const page = await open();
    expect(page.find("live-move-deadline").textContent).toMatch(/Move in \d+s/);
    page.done();
  });

  it("asks before giving a move back, and relays the answer", async () => {
    server["/live/state"] = live({ takeback_from: "black" });
    const page = await open();
    const card = page.find("live-takeback-offer");
    expect(card).toBeTruthy();
    expect(card.textContent).toContain("take their move back");

    await page.click("live-takeback-no");

    expect(asked).toContain("POST /coach/play/live/takeback");
    page.done();
  });

  it("does not show our own takeback back to us", async () => {
    server["/live/state"] = live({ takeback_from: "white" });
    const page = await open();
    expect(page.find("live-takeback-offer")).toBeNull();
    page.done();
  });
});

// ------------------------------------------------------------- the rule

describe("none of this is coaching", () => {
  it("still asks the server for nothing but the game", async () => {
    server["/live/state"] = live({ opponent_gone: true, claim_win_in_ms: 0, takeback_from: "black" });
    const page = await open();
    asked.length = 0;
    await settle(6000);
    const paths = asked.map((a) => a.split(" ")[1]);
    paths.forEach((path) => {
      expect(path.startsWith("/coach/play/live/")).toBe(true);
    });
    page.done();
  });

  it("keeps the board's arrows switched off while all this shows", async () => {
    server["/live/state"] = live({ opponent_gone: true, claim_win_in_ms: 0, takeback_from: "black" });
    const page = await open();
    expect(mockBoard.disableArrows).toBe(true);
    expect([mockBoard.arrows, mockBoard.circles, mockBoard.highlights]).toEqual([[], [], []]);
    page.done();
  });
});
