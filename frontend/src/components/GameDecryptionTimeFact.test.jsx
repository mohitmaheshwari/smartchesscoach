/**
 * The clock fact on one big mistake, in the review (SCOPE_STEP2.md).
 *
 * The same endpoint already carried the GAME-level clock line. The review
 * used to narrow that response to `.line` as it arrived, which threw the
 * per-move facts away before anything could read them; these tests cover the
 * new key and, just as importantly, that the old line still behaves.
 *
 * The harness mirrors GameDecryptionClockLine.test.jsx on purpose: same mocks,
 * same 60-move game, student is Black. react-router-dom is always a virtual
 * mock here, as the project's jest rule requires.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import GameDecryptionV5 from "./GameDecryptionV5";

let mockSearchParams = new URLSearchParams();
const mockSetSearchParams = jest.fn();
jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
  useSearchParams: () => [mockSearchParams, mockSetSearchParams],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/LichessBoard", () => {
  const ReactModule = require("react");
  return ReactModule.forwardRef((_props, ref) => {
    ReactModule.useImperativeHandle(ref, () => ({
      cancelVariation: jest.fn(), setPosition: jest.fn(), playVariation: jest.fn(),
    }));
    return <div data-testid="review-board" />;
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

const NEARLY_OUT = "You were nearly out of time when you played this.";
const LONG_TIME = "You spent a long time on this move.";
const FACTS = [
  { move_number: 26, key: "nearly_out_of_time", text: NEARLY_OUT },
  { move_number: 29, key: "long_time", text: LONG_TIME },
];
const GAME_LINE = { move_number: 26, ply: 52, colour: "black", outcome: "missed",
  text: "By the ending they had far more time than you." };

describe("the clock fact on a big mistake", () => {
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

  const open = async (search, body) => {
    window.history.replaceState({}, "", `/game/g1${search}`);
    mockSearchParams = new URLSearchParams(search);
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/")) return Promise.resolve(response({ decryption_data: plies() }));
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/clock-practice/review-line/g1")) return Promise.resolve(response(body));
      return Promise.resolve(response({}));
    });
    await act(async () => root.render(<GameDecryptionV5 gameId="g1" userColor="black" />));
    await act(async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve(); });
  };

  const facts = () => Array.from(container.querySelectorAll('[data-testid="move-time-fact"]'));
  const fact = () => facts()[0];
  const clockLine = () => container.querySelector('[data-testid="clock-review-line"]');

  test("the mistake carries its own clock fact", async () => {
    await open("?move=26", { game_id: "g1", line: null, move_time_facts: FACTS });
    expect(fact()?.textContent).toContain(NEARLY_OUT);
    expect(fact()?.getAttribute("data-fact")).toBe("nearly_out_of_time");
    expect(container.textContent).toContain("CARD U26");
  });

  test("a different mistake carries its own different fact", async () => {
    await open("?move=29", { game_id: "g1", line: null, move_time_facts: FACTS });
    expect(fact()?.textContent).toContain(LONG_TIME);
    expect(fact()?.getAttribute("data-fact")).toBe("long_time");
  });

  test("a move with no fact of its own shows none", async () => {
    await open("?move=52", { game_id: "g1", line: null, move_time_facts: FACTS });
    expect(facts()).toHaveLength(0);
    expect(container.textContent).toContain("CARD U52");
  });

  test("the fact lands on the student's move only, never the opponent's", async () => {
    await open("?move=26", { game_id: "g1", line: null, move_time_facts: FACTS });
    expect(facts()).toHaveLength(1);
  });

  test("a move can carry the game-level line and its own fact at once", async () => {
    await open("?move=26", { game_id: "g1", line: GAME_LINE, move_time_facts: FACTS });
    expect(clockLine()?.textContent).toBe(GAME_LINE.text);
    expect(fact()?.textContent).toContain(NEARLY_OUT);
  });

  test("no facts at all, and the review still loads", async () => {
    await open("?move=26", { game_id: "g1", line: null, move_time_facts: [] });
    expect(facts()).toHaveLength(0);
    expect(container.textContent).toContain("CARD U26");
  });

  test("an older response with no facts key is still fine", async () => {
    // Backward compatibility: the endpoint returned {game_id, line} alone
    // before this change, and a cached or older build may still answer that.
    await open("?move=26", { game_id: "g1", line: GAME_LINE });
    expect(facts()).toHaveLength(0);
    expect(clockLine()?.textContent).toBe(GAME_LINE.text);
  });

  test("a fact with no text renders nothing rather than an empty line", async () => {
    await open("?move=26", { game_id: "g1", line: null,
      move_time_facts: [{ move_number: 26, key: "nearly_out_of_time", text: "" }] });
    expect(facts()).toHaveLength(0);
  });

  test("what the student reads carries no digit", async () => {
    await open("?move=26", { game_id: "g1", line: null, move_time_facts: FACTS });
    expect(fact()?.textContent).not.toMatch(/\d/);
  });
});
