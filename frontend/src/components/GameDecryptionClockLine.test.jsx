import React, { act } from "react";
import { createRoot } from "react-dom/client";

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

const LINE = { move_number: 35, ply: 70, colour: "black", outcome: "missed",
  text: "Your clock: they had far more time than you here, and the clock ran out." };

describe("the clock line on the review (9H)", () => {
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

  const open = async (search, line, props = {}) => {
    window.history.replaceState({}, "", `/game/g1${search}`);
    mockSearchParams = new URLSearchParams(search);
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/")) return Promise.resolve(response({ decryption_data: plies() }));
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/clock-practice/review-line/g1")) return Promise.resolve(response({ game_id: "g1", line }));
      return Promise.resolve(response({}));
    });
    await act(async () => root.render(<GameDecryptionV5 gameId="g1" userColor="black" {...props} />));
    await act(async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve(); });
  };

  const clockLine = () => container.querySelector('[data-testid="clock-review-line"]');

  test("the student's move at the habit's move carries the watch's line", async () => {
    await open("?move=35", LINE);
    expect(clockLine()?.textContent).toBe(LINE.text);
    expect(clockLine()?.getAttribute("data-outcome")).toBe("missed");
    expect(container.textContent).toContain("CARD U35");
  });

  test("other moves carry no clock line", async () => {
    await open("?move=34", LINE);
    expect(clockLine()).toBeNull();
  });

  test("no verdict, no line, and the review still loads", async () => {
    await open("?move=35", null);
    expect(clockLine()).toBeNull();
    expect(container.textContent).toContain("CARD U35");
  });
});
