/**
 * The sealed review panel must hold nothing while the game is live.
 *
 * This is the one frontend rule that protects a real person's Lichess account.
 * The server enforces it structurally (live_play_guard.py refuses the review
 * endpoint mid-game), but a component that *tried* to show something would
 * still be a bug worth catching here, and cheaply.
 *
 * Written in the house style for this repo: createRoot + act, no
 * @testing-library (it is not a dependency).
 */

import React, { act } from "react";
import { createRoot } from "react-dom/client";

import PlayVsHuman from "./PlayVsHuman";

// The board itself is react-chessboard's problem, not ours. Mock it and record
// what position we handed it.
let lastBoardProps = null;
jest.mock("@/components/LichessBoard", () => (props) => {
  lastBoardProps = props;
  return null;
}, { virtual: true });

jest.mock("@/components/ui/alert-dialog", () => {
  const Box = ({ children }) => <div>{children}</div>;
  const Btn = ({ children, ...p }) => <button {...p}>{children}</button>;
  return {
    AlertDialog: ({ open, children }) => (open ? <div>{children}</div> : null),
    AlertDialogContent: Box, AlertDialogHeader: Box, AlertDialogFooter: Box,
    AlertDialogTitle: Box, AlertDialogDescription: Box,
    AlertDialogCancel: Btn, AlertDialogAction: Btn,
  };
}, { virtual: true });

const LIVE_GAME = {
  playing: true,
  seeking: false,
  game: {
    game_id: "xit0qdzB",
    color: "white",
    fen: "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
    moves: "e2e4",
    status: "started",
    winner: null,
    finished: false,
    our_turn: false,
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

const FINISHED_GAME = {
  playing: true,
  seeking: false,
  game: { ...LIVE_GAME.game, status: "resign", winner: "white", finished: true, our_turn: false },
};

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
  // let the state poll and any follow-up fetch settle
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
  return { host, root };
}

beforeEach(() => {
  lastBoardProps = null;
  jest.useFakeTimers({ doNotFake: ["nextTick", "queueMicrotask"] });
});

afterEach(() => {
  jest.useRealTimers();
  jest.restoreAllMocks();
});

describe("while the Lichess game is live", () => {
  it("shows the sealed panel and no review anywhere", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+0", "10+5"], default: "10+5" } })],
      ["/state", () => ({ body: LIVE_GAME })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    const panel = host.querySelector('[data-testid="live-review-panel"]');
    expect(panel).not.toBeNull();
    expect(panel.textContent).toMatch(/opens the moment this game ends/i);

    // The whole point: no way into a review, and nothing about the position.
    expect(host.querySelector('[data-testid="live-open-review"]')).toBeNull();
    expect(panel.textContent).not.toMatch(/\bcp\b|centipawn|blunder|better move|eval/i);
  });

  it("never asks the server for the review while the game is live", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: LIVE_GAME })],
    ]);

    await render(<PlayVsHuman onExit={() => {}} />);

    const asked = global.fetch.mock.calls.filter(([url]) => String(url).includes("/live/review/"));
    expect(asked).toHaveLength(0);
  });

  it("hands the board our own colour and the current position", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: LIVE_GAME })],
    ]);

    await render(<PlayVsHuman onExit={() => {}} />);

    expect(lastBoardProps).not.toBeNull();
    expect(lastBoardProps.fen).toBe(LIVE_GAME.game.fen);
    expect(lastBoardProps.orientation).toBe("white");
    // Not our turn, so the pieces must not be movable.
    expect(lastBoardProps.interactive).toBe(false);
  });

  it("forces the board's arrow kill-switch on", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: LIVE_GAME })],
    ]);
    await render(<PlayVsHuman onExit={() => {}} />);

    // LichessBoard.disableArrows is documented there as the one place that
    // guarantees no coaching shape can appear whatever an upstream caller
    // forgot. During a live Lichess game it is not optional.
    expect(lastBoardProps.disableArrows).toBe(true);
    expect(lastBoardProps.arrows).toEqual([]);
    expect(lastBoardProps.circles).toEqual([]);
    // A move classification is an engine verdict; it must never be passed.
    expect(lastBoardProps.moveClassification).toBeUndefined();
  });

  it("uses edge coordinates, not a label stamped on all 64 squares", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: LIVE_GAME })],
    ]);
    await render(<PlayVsHuman onExit={() => {}} />);

    // BoardCoordinates labels every square once the board is >=420px, which
    // is right for reading annotations off a review board and clutter on a
    // board you are playing. 2026-11-25: it shipped that way and looked it.
    expect(lastBoardProps.showCoordinates).toBe(false);
    expect(lastBoardProps.edgeCoordinates).toBe(true);
  });
});

it("asks before it resigns a live game", async () => {
  mockApi([
    ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
    ["/resign", () => ({ body: {} })],
    ["/state", () => ({ body: LIVE_GAME })],
  ]);
  const { host } = await render(<PlayVsHuman onExit={() => {}} />);
  const resigned = () => global.fetch.mock.calls.some(([url]) => String(url).includes("/resign"));

  await act(async () => host.querySelector('[data-testid="live-resign"]').click());
  expect(host.textContent).toContain("Resign this game?");
  expect(resigned()).toBe(false);

  await act(async () => host.querySelector('[data-testid="resign-confirm-yes"]').click());
  expect(resigned()).toBe(true);
});

describe("stepping back through the moves", () => {
  // Reported live on 2026-12-01: "the moves should be clickable so I can see
  // what moves are on the board". They were not -- the move list was dead
  // until the game ended. Reading your own game back is not outside help;
  // every chess client does it, Lichess's own board included. What must not
  // happen is a move being SENT from a position that is not the live one.
  const TWO_MOVES = {
    ...LIVE_GAME,
    game: {
      ...LIVE_GAME.game,
      moves: "e2e4 e7e5",
      fen: "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
      our_turn: true,
    },
  };

  const mount = async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: TWO_MOVES })],
    ]);
    return render(<PlayVsHuman onExit={() => {}} />);
  };

  it("lets the player click a move WHILE the game is live", async () => {
    const { host } = await mount();
    const cells = host
      .querySelector('[data-testid="live-move-list"]')
      .querySelectorAll("button");
    expect(cells.length).toBe(2);
    for (const cell of cells) expect(cell.disabled).toBe(false);

    const live = lastBoardProps.fen;
    await act(async () => {
      cells[0].click();
    });
    // The board went back to the position after 1.e4, not the live one.
    expect(lastBoardProps.fen).not.toBe(live);
    expect(lastBoardProps.fen).toContain("4P3");
    expect(lastBoardProps.fen).not.toContain("4p3");
  });

  it("freezes the pieces while the board is not on the live position", async () => {
    const { host } = await mount();
    // It is our turn, so the pieces start movable.
    expect(lastBoardProps.interactive).toBe(true);

    const cells = host
      .querySelector('[data-testid="live-move-list"]')
      .querySelectorAll("button");
    await act(async () => {
      cells[0].click();
    });

    // This is the whole safety of the feature: a move can never be sent from
    // a position the game is no longer in.
    expect(lastBoardProps.interactive).toBe(false);
    expect(lastBoardProps.viewOnly).toBe(true);
  });

  it("offers one tap back to the game, and only while browsing", async () => {
    const { host } = await mount();
    expect(host.querySelector('[data-testid="live-back-to-live"]')).toBeNull();

    const cells = host
      .querySelector('[data-testid="live-move-list"]')
      .querySelectorAll("button");
    await act(async () => {
      cells[0].click();
    });

    const back = host.querySelector('[data-testid="live-back-to-live"]');
    expect(back).not.toBeNull();
    await act(async () => {
      back.click();
    });
    expect(host.querySelector('[data-testid="live-back-to-live"]')).toBeNull();
    expect(lastBoardProps.interactive).toBe(true);
  });

  it("shows the finished position when the game ends, not the start", async () => {
    // The browsing index used to start at 0 and only be read once the game
    // was over, so the board snapped to the STARTING position the moment a
    // game finished.
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: { ...FINISHED_GAME, game: { ...TWO_MOVES.game, status: "resign", winner: "white", finished: true } } })],
      ["/review/", () => ({ body: { ready: false } })],
    ]);
    await render(<PlayVsHuman onExit={() => {}} />);
    expect(lastBoardProps.fen).toContain("4p3");
  });
});

describe("once the game is over", () => {
  it("asks where the review is and offers it when ready", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: FINISHED_GAME })],
      [
        "/live/review/",
        () => ({
          body: { ready: true, imported: true, game_id: "our-uuid", review_url: "/game/our-uuid" },
        }),
      ],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    const link = host.querySelector('[data-testid="live-open-review"]');
    expect(link).not.toBeNull();
    expect(link.getAttribute("href")).toBe("/game/our-uuid");
  });

  it("says the analysis is still running rather than offering a dead link", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: FINISHED_GAME })],
      ["/live/review/", () => ({ body: { ready: false, imported: true } })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    // Once the game is over the sealed panel is replaced by the result card,
    // which carries the review button (or says why it is not ready yet).
    expect(host.querySelector('[data-testid="live-open-review"]')).toBeNull();
    expect(
      host.querySelector('[data-testid="live-result-card"]').textContent
    ).toMatch(/analysing/i);
  });
});

describe("the seek we actually send", () => {
  // 2026-11-25: the first version sent casual 10+5 and sat in a quiet pool for
  // a minute while Chessiro paired the same player in seconds at 10+0. The
  // pool you ask for is the whole feature working or not.
  it("defaults to a rated 10+0 game, the busiest pool", async () => {
    mockApi([
      [
        "/time-controls",
        () => ({
          body: { options: ["10+0", "10+5", "15+10"], default: "10+0", default_rated: true },
        }),
      ],
      ["/state", () => ({ body: { playing: false, seeking: false } })],
      ["/seek", () => ({ body: { seeking: true } })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    const button = host.querySelector('[data-testid="live-find-opponent"]');
    expect(button).not.toBeNull();

    await act(async () => {
      button.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    const seek = global.fetch.mock.calls.find(([url]) => String(url).includes("/live/seek"));
    expect(seek).toBeDefined();
    expect(JSON.parse(seek[1].body)).toEqual({ time_control: "10+0", rated: true });
  });

  it("sends casual only when the player actually picks it", async () => {
    mockApi([
      [
        "/time-controls",
        () => ({ body: { options: ["10+0"], default: "10+0", default_rated: true } }),
      ],
      ["/state", () => ({ body: { playing: false, seeking: false } })],
      ["/seek", () => ({ body: { seeking: true } })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    await act(async () => {
      host
        .querySelector('[data-testid="live-rated-casual"]')
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    await act(async () => {
      host
        .querySelector('[data-testid="live-find-opponent"]')
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    const seek = global.fetch.mock.calls.find(([url]) => String(url).includes("/live/seek"));
    expect(JSON.parse(seek[1].body).rated).toBe(false);
  });

  it("says plainly that rated moves their real Lichess rating", async () => {
    mockApi([
      [
        "/time-controls",
        () => ({ body: { options: ["10+0"], default: "10+0", default_rated: true } }),
      ],
      ["/state", () => ({ body: { playing: false, seeking: false } })],
    ]);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    expect(host.textContent).toMatch(/counts on your Lichess rating/i);
  });
});

describe("the lobby, before a seek is sent", () => {
  // 2026-11-26: the first version was a 440px column of form controls floating
  // at the top of an empty page -- no board, nothing to look at, on a screen
  // whose whole job is to make someone want to press one button.
  const LOBBY = [
    [
      "/time-controls",
      () => ({
        body: {
          options: ["10+0", "10+5", "15+10"],
          default: "10+0",
          default_rated: true,
          me: { username: "bhutramohit", rating: 1437 },
        },
      }),
    ],
    ["/state", () => ({ body: { playing: false, seeking: false } })],
  ];

  it("shows a board before a single choice is made", async () => {
    mockApi(LOBBY);
    await render(<PlayVsHuman onExit={() => {}} />);

    expect(lastBoardProps).not.toBeNull();
    expect(lastBoardProps.fen).toMatch(/^rnbqkbnr\/pppppppp/);
    // Nothing on it is playable or annotated: it is a picture of chess.
    expect(lastBoardProps.interactive).toBe(false);
    expect(lastBoardProps.disableArrows).toBe(true);
  });

  it("says who you will be playing as, with your real handle", async () => {
    mockApi(LOBBY);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    const card = host.querySelector('[data-testid="live-me"]');
    expect(card).not.toBeNull();
    expect(card.textContent).toMatch(/bhutramohit/);
    expect(card.textContent).toMatch(/1437/);
  });

  it("spells out what each time control actually means", async () => {
    mockApi(LOBBY);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    expect(host.querySelector('[data-testid="live-tc-10+0"]').textContent).toMatch(
      /10 min/
    );
    expect(host.querySelector('[data-testid="live-tc-10+5"]').textContent).toMatch(
      /10 min \+ 5s a move/
    );
    // No speed class: Lichess's Bullet/Blitz/Rapid thresholds are a table we
    // have not checked, so the screen does no classifying.
    expect(host.querySelector('[data-testid="live-tc-15+10"]').textContent).not.toMatch(
      /rapid|blitz|bullet/i
    );
  });

  it("names the chosen control on the button you are about to press", async () => {
    mockApi(LOBBY);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    const button = host.querySelector('[data-testid="live-find-opponent"]');
    expect(button.textContent).toMatch(/Find an opponent · 10\+0/);

    await act(async () => {
      host
        .querySelector('[data-testid="live-tc-15+10"]')
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(
      host.querySelector('[data-testid="live-find-opponent"]').textContent
    ).toMatch(/Find an opponent · 15\+10/);
  });

  it("leaves out the account card rather than inventing a handle", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+0"], default: "10+0" } })],
      ["/state", () => ({ body: { playing: false, seeking: false } })],
    ]);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    expect(host.querySelector('[data-testid="live-me"]')).toBeNull();
    expect(host.querySelector('[data-testid="live-find-opponent"]')).not.toBeNull();
  });
});

describe("someone who has just signed up, with no Lichess account", () => {
  // 2026-11-26: anonymous play is not possible -- Lichess accepts an anonymous
  // seek but every stream and move endpoint is Scoped(_.Board.Play), so a
  // tokenless player could join the pool and then never learn the game id,
  // see the position, or move. That makes what this screen says to a brand-new
  // user the whole experience, and it used to say "Reconnect Lichess" after
  // letting them choose a time control first.
  const BRAND_NEW = [
    [
      "/time-controls",
      () => ({
        body: {
          options: ["10+0", "10+5"],
          default: "10+0",
          default_rated: true,
          me: {},
          can_play: false,
          blocker: {
            reason: "lichess_not_connected",
            message:
              "Games against people are played on Lichess, so you need a free Lichess account.",
          },
        },
      }),
    ],
    ["/state", () => ({ body: { playing: false, seeking: false } })],
  ];

  it("says so before a single choice is made, not after", async () => {
    mockApi(BRAND_NEW);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    const panel = host.querySelector('[data-testid="live-needs-lichess"]');
    expect(panel).not.toBeNull();
    expect(panel.textContent).toMatch(/you will need a Lichess account/i);
    // Never the word that assumes they already had one.
    expect(panel.textContent).not.toMatch(/reconnect/i);
  });

  it("offers a way to get an account, not only a way to link one", async () => {
    mockApi(BRAND_NEW);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    const make = host.querySelector('[data-testid="live-make-lichess"]');
    expect(make).not.toBeNull();
    expect(make.getAttribute("href")).toBe("https://lichess.org/signup");
    expect(host.querySelector('[data-testid="live-connect-lichess"]')).not.toBeNull();
  });

  it("says what they CAN do right now", async () => {
    mockApi(BRAND_NEW);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    expect(
      host.querySelector('[data-testid="live-needs-lichess"]').textContent
    ).toMatch(/play the coach right now/i);
  });

  it("will not let them start a seek that is going to be refused", async () => {
    mockApi(BRAND_NEW);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    const button = host.querySelector('[data-testid="live-find-opponent"]');
    expect(button.disabled).toBe(true);

    await act(async () => {
      button.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    const seek = global.fetch.mock.calls.find(([url]) => String(url).includes("/live/seek"));
    expect(seek).toBeUndefined();
  });

  it("still shows the board, so the screen is worth looking at", async () => {
    mockApi(BRAND_NEW);
    await render(<PlayVsHuman onExit={() => {}} />);
    expect(lastBoardProps).not.toBeNull();
    expect(lastBoardProps.fen).toMatch(/^rnbqkbnr\/pppppppp/);
  });
});

describe("someone whose Lichess is connected but cannot move pieces yet", () => {
  const NEEDS_SCOPE = [
    [
      "/time-controls",
      () => ({
        body: {
          options: ["10+0"],
          default: "10+0",
          default_rated: true,
          me: { username: "someone", rating: 1500 },
          can_play: false,
          blocker: {
            reason: "needs_board_play_scope",
            message:
              "Reconnect your Lichess account once to let ChessGuru make your moves.",
          },
        },
      }),
    ],
    ["/state", () => ({ body: { playing: false, seeking: false } })],
  ];

  it("asks for the one permission, and does not tell them to go get an account", async () => {
    mockApi(NEEDS_SCOPE);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    const panel = host.querySelector('[data-testid="live-needs-lichess"]');
    expect(panel.textContent).toMatch(/one more permission/i);
    expect(host.querySelector('[data-testid="live-connect-lichess"]').textContent).toMatch(
      /reconnect/i
    );
    expect(host.querySelector('[data-testid="live-make-lichess"]')).toBeNull();
  });
});

describe("someone who can just play", () => {
  it("sees no permission panel at all", async () => {
    mockApi([
      [
        "/time-controls",
        () => ({
          body: {
            options: ["10+0"],
            default: "10+0",
            default_rated: true,
            me: { username: "someone", rating: 1500 },
            can_play: true,
            blocker: null,
          },
        }),
      ],
      ["/state", () => ({ body: { playing: false, seeking: false } })],
    ]);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    expect(host.querySelector('[data-testid="live-needs-lichess"]')).toBeNull();
    expect(host.querySelector('[data-testid="live-find-opponent"]').disabled).toBe(false);
  });
});

describe("when the account cannot play yet", () => {
  it("asks for the one-time Lichess permission instead of failing silently", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      [
        "/state",
        () => ({
          status: 409,
          body: {
            detail: {
              reason: "needs_board_play_scope",
              message: "Reconnect your Lichess account once to let ChessGuru make your moves.",
            },
          },
        }),
      ],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    expect(host.textContent).toMatch(/Reconnect your Lichess account once/i);
    expect(host.textContent).toMatch(/never suggest moves/i);
  });
});

describe("when the ChessGuru session has expired", () => {
  // Reported live on 2026-11-26: "lichess matching stopped again for me,
  // while chessiro found me an opponent". It was not Lichess. The server log
  // showed twelve 401s in fifteen seconds on /live/state and
  // /live/time-controls, and the lobby went on looking signed in -- the
  // time-controls call ended in a bare .catch(() => {}), so nothing was set,
  // no banner appeared, and the Play button stayed enabled. Pressing it did
  // nothing visible, which reads as broken matchmaking rather than a dead
  // session.
  const SIGNED_OUT = [
    ["/time-controls", () => ({ status: 401, body: { detail: "Not authenticated" } })],
    ["/state", () => ({ status: 401, body: { detail: "Not authenticated" } })],
  ];

  it("says you are signed out instead of looking normal", async () => {
    mockApi(SIGNED_OUT);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    expect(host.querySelector('[data-testid="live-session-expired"]')).not.toBeNull();
  });

  it("does not blame Lichess, and does not send them to reconnect it", async () => {
    mockApi(SIGNED_OUT);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    expect(host.querySelector('[data-testid="live-needs-lichess"]')).toBeNull();
    expect(host.querySelector('[data-testid="live-connect-lichess"]')).toBeNull();
    const link = host.querySelector('[data-testid="live-sign-in-again"]');
    expect(link).not.toBeNull();
    expect(link.getAttribute("href")).toBe("/login");
  });

  it("will not let them press a button that cannot work", async () => {
    mockApi(SIGNED_OUT);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    const button = host.querySelector('[data-testid="live-find-opponent"]');
    expect(button.disabled).toBe(true);

    await act(async () => {
      button.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    const seek = global.fetch.mock.calls.find(([url]) =>
      String(url).includes("/live/seek"));
    expect(seek).toBeUndefined();
  });

  it("notices even when only the time-controls call is refused", async () => {
    // This is the exact path that used to swallow it. /state answering
    // normally must not hide a dead session found by the other call.
    mockApi([
      ["/time-controls", () => ({ status: 401, body: { detail: "Not authenticated" } })],
      ["/state", () => ({ body: { playing: false, seeking: false } })],
    ]);
    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    expect(host.querySelector('[data-testid="live-session-expired"]')).not.toBeNull();
  });
});

describe("the moment a game ends", () => {
  // Mohit, 2026-11-27, after winning a rated game on time: "no popup, on
  // winning... the rating winner or lost, all should come up as soon as game
  // ends with a result."
  //
  // Before this, the result appeared only as a card in the right-hand column,
  // which on a phone is below the board. The end of the game changed nothing
  // in view.

  const RATED_FINISHED = {
    playing: true,
    seeking: false,
    game: {
      ...LIVE_GAME.game,
      status: "outoftime",
      winner: "white",
      finished: true,
      our_turn: false,
      rated: true,
      our_rating: 1430,
      our_rating_diff: 6,
    },
  };

  it("puts the result in front of the player, not off to the side", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: RATED_FINISHED })],
      ["/live/review/", () => ({ body: { ready: false, imported: false } })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    const modal = host.querySelector('[data-testid="live-result-modal"]');
    expect(modal).not.toBeNull();
    expect(
      host.querySelector('[data-testid="live-modal-headline"]').textContent
    ).toBe("You won");
    expect(modal.textContent).toContain("on time");
    expect(modal.querySelector('[data-testid="live-new-rating"]').textContent).toBe(
      "1430"
    );
    expect(modal.querySelector('[data-testid="live-rating-diff"]').textContent).toBe(
      "↑ 6"
    );
  });

  it("shows nothing of the kind while the game is still being played", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: LIVE_GAME })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    expect(host.querySelector('[data-testid="live-result-modal"]')).toBeNull();
    expect(host.querySelector('[data-testid="live-result-overlay"]')).toBeNull();
  });

  it("closes to the board, leaving the same result standing in the sidebar", async () => {
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      ["/state", () => ({ body: RATED_FINISHED })],
      ["/live/review/", () => ({ body: { ready: false, imported: false } })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    await act(async () => {
      host
        .querySelector('[data-testid="live-modal-close"]')
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    expect(host.querySelector('[data-testid="live-result-modal"]')).toBeNull();
    // Dismissing the announcement must not cost the player the result.
    const card = host.querySelector('[data-testid="live-result-card"]');
    expect(card).not.toBeNull();
    expect(card.querySelector('[data-testid="live-rating-diff"]').textContent).toBe(
      "↑ 6"
    );
  });

  it("keeps asking for the rating that arrives after the result does", async () => {
    // The server marks the game finished from the Lichess game stream, and
    // only THEN asks /game/export what the game was worth. The main poll
    // stops on the first finished payload -- the one with no rating in it --
    // so without a catch-up that empty answer is the last word the browser
    // ever gets.
    const withoutRating = {
      ...RATED_FINISHED,
      game: { ...RATED_FINISHED.game, our_rating: null, our_rating_diff: null },
    };
    let stateCalls = 0;
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      [
        "/state",
        () => {
          stateCalls += 1;
          return { body: stateCalls >= 3 ? RATED_FINISHED : withoutRating };
        },
      ],
      ["/live/review/", () => ({ body: { ready: false, imported: false } })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    // First answer: finished, but Lichess has not told us the number yet. Say
    // so rather than show a blank where a rating belongs.
    expect(
      host.querySelector('[data-testid="live-rating-pending"]')
    ).not.toBeNull();
    expect(host.querySelector('[data-testid="live-new-rating"]')).toBeNull();

    const callsBefore = stateCalls;
    for (let i = 0; i < 3; i += 1) {
      await act(async () => {
        jest.advanceTimersByTime(2000);
        await Promise.resolve();
        await Promise.resolve();
      });
    }
    expect(stateCalls).toBeGreaterThan(callsBefore);

    expect(
      host.querySelector('[data-testid="live-new-rating"]').textContent
    ).toBe("1430");
    expect(host.querySelector('[data-testid="live-rating-pending"]')).toBeNull();
  });

  it("gives up on the rating instead of asking forever", async () => {
    const withoutRating = {
      ...RATED_FINISHED,
      game: { ...RATED_FINISHED.game, our_rating: null, our_rating_diff: null },
    };
    let stateCalls = 0;
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      [
        "/state",
        () => {
          stateCalls += 1;
          return { body: withoutRating };
        },
      ],
      ["/live/review/", () => ({ body: { ready: false, imported: false } })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    for (let i = 0; i < 14; i += 1) {
      await act(async () => {
        jest.advanceTimersByTime(2000);
        await Promise.resolve();
        await Promise.resolve();
      });
    }

    // Bounded: 8 tries at 2s. Past that we stop asking and stop promising.
    expect(stateCalls).toBeLessThanOrEqual(10);
    expect(host.querySelector('[data-testid="live-rating-pending"]')).toBeNull();
    // and still no invented number
    expect(
      host.querySelector('[data-testid="live-result-modal"]').textContent
    ).not.toMatch(/↑|↓|±/);
  });

  it("does not chase a rating for a casual game, which has none", async () => {
    let stateCalls = 0;
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      [
        "/state",
        () => {
          stateCalls += 1;
          return { body: FINISHED_GAME }; // rated: false
        },
      ],
      ["/live/review/", () => ({ body: { ready: false, imported: false } })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);
    const callsAfterLoad = stateCalls;

    for (let i = 0; i < 5; i += 1) {
      await act(async () => {
        jest.advanceTimersByTime(2000);
        await Promise.resolve();
      });
    }

    expect(stateCalls).toBe(callsAfterLoad);
    expect(host.querySelector('[data-testid="live-rating-pending"]')).toBeNull();
  });
});

describe("the poll after a game is over", () => {
  // Found 2026-11-27 while wiring the result pop-up's New game button.
  //
  // Stopping the poll on a finished game stopped it for the whole session: the
  // effect that created the interval depended only on `poll`, which never
  // changes identity, so nothing ever started it again. The path that exposes
  // it is the one every player takes -- finish, New game, find an opponent --
  // and the search screen then waits for a pairing that only ever arrives on
  // a /state poll.

  it("stops while the finished board is on screen", async () => {
    let stateCalls = 0;
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      [
        "/state",
        () => {
          stateCalls += 1;
          return { body: FINISHED_GAME }; // casual, so no rating catch-up either
        },
      ],
      ["/live/review/", () => ({ body: { ready: false, imported: false } })],
    ]);

    await render(<PlayVsHuman onExit={() => {}} />);
    const settled = stateCalls;

    for (let i = 0; i < 5; i += 1) {
      await act(async () => {
        jest.advanceTimersByTime(1500);
        await Promise.resolve();
      });
    }

    expect(stateCalls).toBe(settled);
  });

  it("comes back the moment there is a new game to watch", async () => {
    let finished = true;
    let stateCalls = 0;
    mockApi([
      ["/time-controls", () => ({ body: { options: ["10+5"], default: "10+5" } })],
      [
        "/state",
        () => {
          stateCalls += 1;
          return {
            body: finished
              ? FINISHED_GAME
              : { playing: false, seeking: true, game: null },
          };
        },
      ],
      ["/live/review/", () => ({ body: { ready: false, imported: false } })],
      ["/finish", () => ({ body: { ok: true } })],
    ]);

    const { host } = await render(<PlayVsHuman onExit={() => {}} />);

    // Leaving the finished game is exactly what the pop-up's New game does.
    finished = false;
    await act(async () => {
      host
        .querySelector('[data-testid="live-modal-new-game"]')
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
      await Promise.resolve();
    });

    const afterFinish = stateCalls;
    await act(async () => {
      jest.advanceTimersByTime(1500);
      await Promise.resolve();
    });
    await act(async () => {
      jest.advanceTimersByTime(1500);
      await Promise.resolve();
    });

    expect(stateCalls).toBeGreaterThan(afterFinish);
  });
});
