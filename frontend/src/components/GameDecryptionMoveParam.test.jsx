import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { toast } from "sonner";

import GameDecryptionV5 from "./GameDecryptionV5";

let mockLine = null;   // the last line the page asked the board to play
let mockSearchParams = new URLSearchParams();
const mockSetSearchParams = jest.fn();
jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
  useSearchParams: () => [mockSearchParams, mockSetSearchParams],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/LichessBoard", () => {
  const ReactModule = require("react");
  return ReactModule.forwardRef(({ fen, arrows, lastMove, moveClassification }, ref) => {
    ReactModule.useImperativeHandle(ref, () => ({
      cancelVariation: jest.fn(),
      setPosition: jest.fn(),
      playVariation: (from, moves, options) => { mockLine = { from, moves, ...options }; },
    }));
    return (
      <div data-testid="review-board" data-badge={moveClassification?.type || ""}
           data-last={(lastMove || []).join("")} data-arrows={JSON.stringify(arrows || [])}>{fen}</div>
    );
  });
}, { virtual: true });
jest.mock("@/components/EvalBar", () => () => null, { virtual: true });
jest.mock("@/components/EvalGraph", () => () => null, { virtual: true });
jest.mock("@/components/ClickableLine", () => ({
  __esModule: true,
  default: ({ text }) => <span>{text}</span>,
  extractMovesFromText: () => [],
}), { virtual: true });
jest.mock("@/components/ClickableCaption", () => ({ children, text }) => <span>{children || text}</span>, { virtual: true });
jest.mock("@/components/TruthHeadline", () => () => null, { virtual: true });
jest.mock("@/components/PlayerDecryption", () => () => null, { virtual: true });
jest.mock("@/components/PatternEvidence", () => () => null, { virtual: true });
jest.mock("@/components/GameMoments", () => () => null, { virtual: true });
jest.mock("@/components/review/PersonalizedReviewCoach", () => ({
  __esModule: true,
  default: () => null,
  boardArrowsForReviewVisual: () => [],
}), { virtual: true });
jest.mock("@/components/review/ReviewValidationPanel", () => () => null, { virtual: true });
jest.mock("@/components/shared/FlagMoveDialog", () => ({ InlineFlag: () => null }), { virtual: true });
jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn() } }));

const response = (body) => ({ ok: true, status: 200, json: () => Promise.resolve(body) });

// A game of 60 full moves; the student is Black, so each full move is the
// opponent's ply then the student's ply. fen_after is a marker per ply.
const plies = () => {
  const out = [];
  for (let n = 1; n <= 60; n += 1) {
    for (const user of [false, true]) {
      out.push({
        move_number: n, move_san: `${user ? "U" : "O"}${n}`, is_user_move: user,
        severity: [26, 29, 52].includes(n) && user ? "mistake" : "good",
        narrative: `CARD ${user ? "U" : "O"}${n}`,
        fen_before: `BEFORE-${user ? "U" : "O"}${n}`, fen_after: `AFTER-${user ? "U" : "O"}${n}`,
        eval_before: 0, eval_after: 0,
      });
    }
  }
  return out;
};

describe("?move=N on the review", () => {
  let container;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    delete global.fetch;
    window.history.replaceState({}, "", "/");
  });

  const open = async (search, extra = {}, props = {}) => {
    window.history.replaceState({}, "", `/game/g1${search}`);
    mockSearchParams = new URLSearchParams(search);
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/")) {
        return Promise.resolve(response({ decryption_data: plies(), ...extra }));
      }
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      return Promise.resolve(response({}));
    });
    await act(async () => root.render(<GameDecryptionV5 gameId="g1" userColor="black" {...props} />));
    await act(async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve(); });
  };

  const board = () => container.querySelector('[data-testid="review-board"]')?.textContent;

  test("a move that is not a moment opens on that move", async () => {
    await open("?move=37");
    expect(board()).toBe("AFTER-U37");
  });

  test("with moments 26, 29 and 52 stored, move 37 still opens on 37", async () => {
    await open("?move=37", {
      move_scoreboard: { moments: [26, 29, 52].map((n) => ({ move_number: n, severity: "mistake" })) },
      tap_moments: [26, 29, 52].map((n) => ({ key: `k${n}`, move_number: n })),
    });
    expect(board()).toBe("AFTER-U37");
  });

  test("the new review (phoneTwo) opens on move 37", async () => {
    await open("?move=37&review=new", {}, { phoneTwo: true });
    expect(board()).toBe("AFTER-U37");
    expect(container.textContent).toContain("CARD U37");
  });

  test("switching to the new review after load keeps move 37", async () => {
    await open("?move=37&review=new");
    await act(async () => root.render(<GameDecryptionV5 gameId="g1" userColor="black" phoneTwo />));
    await act(async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve(); });
    expect(board()).toBe("AFTER-U37");
  });
});
