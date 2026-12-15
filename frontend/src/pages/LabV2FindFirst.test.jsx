/**
 * "Find the better move" (fix:find) opens /game/<id>?move=N&find=1. Only that
 * find=1 changes the page: the move is asked for before the review shows it.
 * A plain /game/<id>?move=N opens exactly as before.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import LabV2 from "./LabV2";

let mockQuery = "";
const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({
  useNavigate: () => mockNavigate,
  useParams: () => ({ gameId: "game-1" }),
  useSearchParams: () => [new URLSearchParams(mockQuery), jest.fn()],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: {}, track: jest.fn() }), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/LichessBoard", () => ({ fen, onMove }) => (
  <button type="button" data-testid="lab-board" data-fen={fen}
          onClick={() => onMove && onMove({ from: "g1", to: "f3", san: "Nf3" })}>board</button>
), { virtual: true });
jest.mock("@/components/FeedbackModal", () => () => null, { virtual: true });
jest.mock("@/components/GameDecryptionV5", () => () => <div data-testid="decrypt-view" />, { virtual: true });
jest.mock("@/components/Lab/CoachInsightPanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/CoachSession", () => () => null, { virtual: true });
jest.mock("@/components/Lab/CoachAction", () => () => null, { virtual: true });
jest.mock("@/components/coach/CoachMovePanel", () => () => null, { virtual: true });
jest.mock("@/components/experience/CanonicalReviewFocus", () => () => null, { virtual: true });
jest.mock("@/components/shared/FlagMoveDialog", () => ({ InlineFlag: () => null }), { virtual: true });
jest.mock("@/hooks/usePuzzleSubmissionIdentity", () => () => ["submission-1", jest.fn()], { virtual: true });
jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn(), info: jest.fn() } }));
jest.mock("framer-motion", () => ({
  motion: new Proxy({}, { get: () => ({ children, ...props }) => <div {...props}>{children}</div> }),
}));

const FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2";
const response = (body, ok = true) => ({ ok, status: ok ? 200 : 404, json: () => Promise.resolve(body) });

describe("find first", () => {
  let container;
  let root;
  const el = (id) => container.querySelector(`[data-testid="${id}"]`);

  const open = async (query, grade = { is_correct: false, best_move_san: "Nf3" }) => {
    mockQuery = query;
    window.matchMedia = () => ({ matches: false, addEventListener: jest.fn(), removeEventListener: jest.fn() });
    global.fetch = jest.fn((url) => Promise.resolve(
      url.endsWith("/lab/evaluate-move") ? response(grade)
        : url.endsWith("/games/game-1") ? response({ user_color: "white", opponent_name: "Opponent", result: "1-0",
          pgn: "1. e4 e5 2. Qh5 *" })
          : url.endsWith("/enriched") ? response({ stockfish_analysis: { move_evaluations: [
            { move_number: 2, fen_before: FEN, move: "Qh5", best_move_san: "Nf3" }] } })
            : response({})));
    root = createRoot(container);
    await act(async () => root.render(<LabV2 user={{ user_id: "s1" }} />));
    await act(async () => { for (let i = 0; i < 16; i += 1) await Promise.resolve(); });
  };

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    window.scrollTo = jest.fn();
    window.localStorage.clear();
    container = document.createElement("div");
    document.body.appendChild(container);
  });
  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    delete window.matchMedia;
    delete global.fetch;
  });

  test("a plain link opens the review as before", async () => {
    await open("move=2");
    expect(el("find-first")).toBeNull();
    expect(el("decrypt-view")).not.toBeNull();
  });

  test("find=1 asks for the move first, then shows the review with the better move", async () => {
    await open("move=2&find=1");
    expect(el("find-first")).not.toBeNull();
    expect(el("decrypt-view")).toBeNull();
    expect(el("coach-narrative-strip")).toBeNull();
    expect(el("lab-board").dataset.fen).toBe(FEN);
    await act(async () => { el("lab-board").click(); });
    await act(async () => { for (let i = 0; i < 8; i += 1) await Promise.resolve(); });
    const call = global.fetch.mock.calls.find(([u]) => u.endsWith("/lab/evaluate-move"));
    expect(JSON.parse(call[1].body)).toMatchObject({ puzzle_id: "game-1_m2", user_move: "g1f3" });
    expect(el("find-first")).toBeNull();
    expect(el("find-first-result").textContent).toBe("Not Nf3. Here is the better move, and why.");
    expect(el("decrypt-view")).not.toBeNull();
  });
});
