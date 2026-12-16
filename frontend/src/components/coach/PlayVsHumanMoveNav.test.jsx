/**
 * Clicking a move, and the prev/next buttons, must move the BOARD.
 *
 * Reported from a real Lichess game: tapping a move in the list on the right
 * stopped the board following, and the prev/next buttons did nothing. This
 * mocks the board and records the position handed to it, so a click that does
 * not reach the board fails here.
 *
 * House style for this repo: createRoot + act, no @testing-library.
 */

import React, { act } from "react";
import { createRoot } from "react-dom/client";

import PlayVsHuman from "./PlayVsHuman";

let lastBoardProps = null;
jest.mock("@/components/LichessBoard", () => (props) => {
  lastBoardProps = props;
  return null;
}, { virtual: true });

// 1.e4 e5 2.Nf3 Nc6 -- four half-moves, so there is somewhere to step back to.
const GAME = {
  playing: true,
  seeking: false,
  game: {
    game_id: "xit0qdzB",
    color: "white",
    fen: "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 4 3",
    moves: "e2e4 e7e5 g1f3 b8c6",
    status: "started",
    winner: null,
    finished: false,
    our_turn: true,
    white_time_ms: 600000,
    black_time_ms: 594000,
    opponent: { username: "someone", rating: 1521 },
    rated: false,
    speed: "rapid",
    draw_offer_from: null,
    stream_alive: true,
    lichess_url: "https://lichess.org/xit0qdzB",
    started_at: "2026-11-25T19:00:00+00:00",
  },
};

// Where the pieces stand after each half-move. Only the placement field is
// compared: that is what the player sees.
const PLACEMENT = [
  "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR",
  "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR",
  "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR",
  "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R",
  "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R",
];

const placementOnBoard = () => String(lastBoardProps.fen || "").split(" ")[0];

function mockApi(handlers) {
  global.fetch = jest.fn((url) => {
    const path = String(url);
    for (const [fragment, make] of handlers) {
      if (path.includes(fragment)) {
        const { status = 200, body = {} } = make();
        return Promise.resolve({
          ok: status >= 200 && status < 300,
          status,
          json: () => Promise.resolve(body),
        });
      }
    }
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
  });
}

async function render(element) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(element);
  });
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
  return { host, root };
}

async function click(node) {
  await act(async () => {
    node.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
}

const movesInList = (host) =>
  Array.from(
    host.querySelectorAll('[data-testid="live-move-list"] button'),
  ).filter((button) => button.textContent.trim());

async function open() {
  mockApi([
    ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
    ["/state", () => ({ body: GAME })],
  ]);
  return render(<PlayVsHuman onExit={() => {}} />);
}

beforeEach(() => {
  lastBoardProps = null;
  jest.useFakeTimers({ doNotFake: ["nextTick", "queueMicrotask"] });
});

afterEach(() => {
  jest.useRealTimers();
  jest.restoreAllMocks();
});

describe("stepping through a live Lichess game", () => {
  it("starts on the live position", async () => {
    await open();
    expect(placementOnBoard()).toBe(PLACEMENT[4]);
  });

  it("moves the board to the move you tap in the list", async () => {
    const { host } = await open();
    const moves = movesInList(host);
    expect(moves.map((m) => m.textContent.trim())).toEqual(["e4", "e5", "Nf3", "Nc6"]);

    await click(moves[1]);                       // the second half-move: 1...e5
    expect(placementOnBoard()).toBe(PLACEMENT[2]);

    await click(moves[0]);                       // and back to 1.e4
    expect(placementOnBoard()).toBe(PLACEMENT[1]);
  });

  it("moves the board with the previous and next buttons", async () => {
    const { host } = await open();

    await click(host.querySelector('[data-testid="live-nav-prev"]'));
    expect(placementOnBoard()).toBe(PLACEMENT[3]);

    await click(host.querySelector('[data-testid="live-nav-prev"]'));
    expect(placementOnBoard()).toBe(PLACEMENT[2]);

    await click(host.querySelector('[data-testid="live-nav-next"]'));
    expect(placementOnBoard()).toBe(PLACEMENT[3]);

    await click(host.querySelector('[data-testid="live-nav-start"]'));
    expect(placementOnBoard()).toBe(PLACEMENT[0]);

    await click(host.querySelector('[data-testid="live-nav-end"]'));
    expect(placementOnBoard()).toBe(PLACEMENT[4]);
  });

  it("keeps following the game after you tap the move it is already on",
    async () => {
      // The reported bug. Tapping the newest move in the list looks like
      // "show me where we are" -- and the board IS already there, so nothing
      // appears to happen. But it parks the board on that half-move, and from
      // then on the opponent's moves never arrive on it. Worse, the screen
      // thinks you are still live, so the "Back to the game" button that
      // rescues you from every other parked position is not offered.
      let state = GAME;
      mockApi([
        ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
        ["/state", () => ({ body: state })],
      ]);
      const { host } = await render(<PlayVsHuman onExit={() => {}} />);

      const moves = movesInList(host);
      await click(moves[3]);                     // the newest move, 2...Nc6
      expect(placementOnBoard()).toBe(PLACEMENT[4]);

      // The opponent replies: 3.Bb5.
      state = {
        ...GAME,
        game: {
          ...GAME.game,
          moves: "e2e4 e7e5 g1f3 b8c6 f1b5",
          fen: "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 5 3",
          our_turn: false,
        },
      };
      await act(async () => {
        jest.advanceTimersByTime(12000);
      });
      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(movesInList(host).map((m) => m.textContent.trim()))
        .toEqual(["e4", "e5", "Nf3", "Nc6", "Bb5"]);
      expect(placementOnBoard())
        .toBe("r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R");
    });

  it("refuses to send a move dragged on a position you stepped back to",
    async () => {
      // A real rated game on the player's own Lichess account. The board does
      // not freeze its pieces for us, so this screen has to refuse.
      const { host } = await open();

      await click(host.querySelector('[data-testid="live-nav-prev"]'));
      expect(placementOnBoard()).toBe(PLACEMENT[3]);

      await act(async () => {
        lastBoardProps.onMove({ from: "d2", to: "d4", piece: "wP" });
      });

      const sent = global.fetch.mock.calls
        .filter(([url]) => String(url).includes("/move"));
      expect(sent).toHaveLength(0);
    });

  it("keeps the position you stepped back to when the game polls again",
    async () => {
      const { host } = await open();

      await click(movesInList(host)[1]);
      expect(placementOnBoard()).toBe(PLACEMENT[2]);

      // The /state poll fires every few seconds while the game is live. It
      // must not drag the board back to the live position under the player.
      await act(async () => {
        jest.advanceTimersByTime(12000);
      });
      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(placementOnBoard()).toBe(PLACEMENT[2]);
    });
});
