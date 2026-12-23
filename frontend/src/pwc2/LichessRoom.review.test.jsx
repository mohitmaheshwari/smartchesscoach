/**
 * After the game: the room keeps looking for the review, and never takes it
 * back once it has been offered.
 *
 * Mohit, 2026-12-23, on the result card: "this ux SUCKS, it should be quick on
 * the review". Measured on his own game oywlkXd3, which ended at 07:53:53:
 * the first read copy of it appeared at 07:54:45, and the room's old poll gave
 * up after about sixty seconds. He scraped in with five seconds to spare; the
 * three live games before his did not, so those cards sat on "Analysing your
 * game..." for as long as anyone looked at them.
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
jest.mock("./LichessBoard", () => {
  const { forwardRef } = require("react");
  return forwardRef(() => null);
});

const OVER = {
  game_id: "oywlkXd3", color: "black", initial_fen: "startpos",
  moves: "e2e4 e7e5 g1f3 b8c6", status: "mate", winner: "black", finished: true,
  our_turn: false, ticking: null, white_time_ms: 421000, black_time_ms: 388000,
  clock_age_ms: 0, opponent: { username: "Opponent", rating: 1467 }, rated: true,
  stream_alive: true, reconnecting: false,
  our_rating: 1451, our_rating_diff: 7, opponent_rating_after: 1467,
  last_event_at: new Date().toISOString(),
  opponent_gone: false, claim_win_in_ms: null, takeback_from: null, move_deadline_ms: null,
};
const LOBBY = {
  options: ["10+0"], default: "10+0", default_rated: true,
  me: { username: "you", rating: 1451 }, blocker: null,
};
let server;
let reviewAsks;

beforeEach(() => {
  jest.useFakeTimers().setSystemTime(new Date("2026-12-23T07:53:53Z"));
  mockSearch = "play=lichess";
  reviewAsks = 0;
  server = {
    "/live/review": { ready: false, imported: true },
    "/live/state": { playing: true, seeking: false, game: OVER },
    "/time-controls": LOBBY,
    "/page-two": { on: true, pages: ["play_2"] },
  };
  global.fetch = jest.fn((url) => {
    const path = String(url).replace(/^.*\/api/, "");
    if (path.includes("/live/review")) reviewAsks += 1;
    const hit = Object.keys(server).find((key) => path.includes(key));
    const body = hit ? server[hit] : {};
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
  });
});
afterEach(() => { jest.useRealTimers(); });

const replies = async () => { for (let i = 0; i < 12; i += 1) await Promise.resolve(); };
/** Advance the clock, in `step` slices, flushing promises each time. */
const settle = (ms = 0, step = 250) => act(async () => {
  await replies();
  for (let gone = 0; gone < ms; gone += step) { jest.advanceTimersByTime(step); await replies(); }
});

let n = 0;
async function open() {
  n += 1;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => { root.render(<PlayWithCoach2 user={{ user_id: `r${n}` }} />); });
  await settle();
  const find = (id) => container.querySelector(`[data-testid="${id}"]`);
  return { container, find, done: () => { act(() => root.unmount()); container.remove(); } };
}

describe("waiting for the review", () => {
  it("is still looking well past the old one-minute cliff", async () => {
    const page = await open();
    expect(page.find("live-review-pending")).toBeTruthy();

    // Two and a half minutes: the old code had stopped asking at about sixty
    // seconds and would never have seen this.
    await settle(150000, 1000);
    const byNow = reviewAsks;
    server["/live/review"] = { ready: true, imported: true, game_id: "abc", review_url: "/game/abc" };
    await settle(20000, 1000);

    expect(reviewAsks).toBeGreaterThan(byNow);
    expect(page.find("live-open-review")).toBeTruthy();
    page.done();
  });

  it("keeps asking at three seconds while the answer is plausibly close", async () => {
    const page = await open();
    await settle(30000, 500);
    // Thirty seconds at one ask per three seconds, give or take the first.
    expect(reviewAsks).toBeGreaterThanOrEqual(8);
    expect(reviewAsks).toBeLessThanOrEqual(14);
    page.done();
  });

  it("never takes the review back once it has offered it", async () => {
    server["/live/review"] = { ready: true, imported: true, game_id: "abc", review_url: "/game/abc" };
    const page = await open();
    expect(page.find("live-open-review")).toBeTruthy();

    // The server can still answer with a copy that has only just arrived and
    // has not been read yet. That must not unmake the button.
    server["/live/review"] = { ready: false, imported: true };
    await settle(30000, 1000);

    expect(page.find("live-open-review")).toBeTruthy();
    expect(page.find("live-review-pending")).toBeNull();
    page.done();
  });

  it("stops asking the moment it is ready", async () => {
    server["/live/review"] = { ready: true, imported: true, game_id: "abc", review_url: "/game/abc" };
    const page = await open();
    const atReady = reviewAsks;
    await settle(60000, 2000);
    expect(reviewAsks).toBe(atReady);
    page.done();
  });

  it("says where the game will be instead of spinning for ever", async () => {
    const page = await open();
    await settle(11 * 60 * 1000, 5000);

    expect(page.find("live-review-gave-up")).toBeTruthy();
    expect(page.container.textContent).toContain("on your Games page");
    expect(page.find("live-review-pending")).toBeNull();
    page.done();
  });

  it("stops asking once it has said so", async () => {
    const page = await open();
    await settle(11 * 60 * 1000, 5000);
    const atGiveUp = reviewAsks;
    await settle(60000, 5000);
    expect(reviewAsks).toBe(atGiveUp);
    page.done();
  });
});

describe("the coach's first words", () => {
  const SAID = {
    lines: ["You finished it with the queen.", "That was the Italian Game."],
    text: "You finished it with the queen. That was the Italian Game.",
    opening: "Italian Game",
  };

  it("are on the card straight away, before the engine has read anything", async () => {
    server["/live/review"] = { ready: false, imported: false, first_words: SAID };
    const page = await open();

    const said = page.find("live-first-words");
    expect(said).toBeTruthy();
    expect(said.textContent).toContain("finished it with the queen");
    // The engine has said nothing yet, and the card is still waiting for it.
    expect(page.find("live-review-pending")).toBeTruthy();
    page.done();
  });

  it("carry no digits, which is the standing rule for anything a player reads", async () => {
    server["/live/review"] = { ready: false, imported: false, first_words: SAID };
    const page = await open();
    expect(page.find("live-first-words").textContent).not.toMatch(/\d/);
    page.done();
  });

  it("stay on the card once the review is ready", async () => {
    server["/live/review"] = { ready: false, imported: true, first_words: SAID };
    const page = await open();
    expect(page.find("live-first-words")).toBeTruthy();

    server["/live/review"] = {
      ready: true, imported: true, game_id: "abc", review_url: "/game/abc", first_words: SAID,
    };
    await settle(10000, 1000);

    expect(page.find("live-first-words")).toBeTruthy();
    expect(page.find("live-open-review")).toBeTruthy();
    page.done();
  });

  it("are simply absent when the coach has nothing true to say", async () => {
    server["/live/review"] = { ready: false, imported: false, first_words: null };
    const page = await open();
    expect(page.find("live-first-words")).toBeNull();
    page.done();
  });
});

describe("the finding fills in behind the first words", () => {
  const SAID = { lines: ["You finished it with the queen."], text: "x", opening: null };
  const READY = {
    ready: true, imported: true, game_id: "abc", review_url: "/game/abc", first_words: SAID,
  };
  // Shaped like the stored captions of a real game: the move that cost the
  // most carries a real reason, and the fallback line does not.
  const CAPTIONS = {
    captions: [
      {
        move_number: 5, move_san: "Nf6", is_user_move: true, cp_loss: 473,
        text: "In the Scotch Game, Nf6 lets Nxc6 win your knight on c6. Qf6 was better.",
        source: "R12_blunder→OPENING", severity_word: "blunder", turned_the_game: false,
      },
      {
        move_number: 14, move_san: "Rae8", is_user_move: true, cp_loss: 33,
        text: "You played Rae8; Rxe1+ was stronger.",
        source: "R_FALLBACK→REASON_NONE", severity_word: "inaccuracy", turned_the_game: false,
      },
    ],
  };

  const withCaptions = (body) => {
    server["/live/review"] = READY;
    server["/coach/decryption/per-move/"] = body;
  };

  it("lands in the coach's own box, not a second one", async () => {
    withCaptions(CAPTIONS);
    const page = await open();
    await settle(3000, 500);

    const box = page.find("live-first-words");
    expect(box).toBeTruthy();
    expect(box.textContent).toContain("finished it with the queen");
    expect(box.textContent).toContain("lets Nxc6 win your knight");
    // One box on screen, carrying both halves.
    expect(page.container.querySelectorAll('[data-testid="live-first-words"]').length).toBe(1);
    page.done();
  });

  it("opens the game at that very move, not at the top", async () => {
    withCaptions(CAPTIONS);
    const page = await open();
    await settle(3000, 500);

    expect(page.find("live-open-review").getAttribute("href")).toBe("/game/abc?move=5");
    page.done();
  });

  it("is not asked for until the review is actually ready", async () => {
    server["/live/review"] = { ready: false, imported: true, first_words: SAID };
    server["/coach/decryption/per-move/"] = CAPTIONS;
    const page = await open();
    await settle(5000, 500);

    const asked = global.fetch.mock.calls
      .filter(([url]) => String(url).includes("/decryption/per-move/"));
    expect(asked.length).toBe(0);
    page.done();
  });

  it("shows no finding, and still opens the game, when nothing qualifies", async () => {
    withCaptions({ captions: [CAPTIONS.captions[1]] });   // the fallback line alone
    const page = await open();
    await settle(3000, 500);

    const box = page.find("live-first-words");
    expect(box.textContent).not.toContain("Rxe1");
    expect(page.find("live-first-words-finding")).toBeNull();
    expect(page.find("live-open-review").getAttribute("href")).toBe("/game/abc");
    page.done();
  });

  it("leaves the card alone when the captions cannot be fetched", async () => {
    server["/live/review"] = READY;
    const was = global.fetch;
    global.fetch = jest.fn((url) => (String(url).includes("/decryption/per-move/")
      ? Promise.reject(new Error("down"))
      : was(url)));
    const page = await open();
    await settle(3000, 500);

    expect(page.find("live-first-words").textContent).toContain("finished it with the queen");
    expect(page.find("live-open-review")).toBeTruthy();
    page.done();
  });
});
