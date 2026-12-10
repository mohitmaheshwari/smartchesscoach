/**
 * The coach answers after every position, and the result is the reader's.
 *
 * Since the mate-in-two fix of September 2026 the page treated every
 * "in_progress" reply as a half-finished line, so a student saw no answer at
 * all until the very last position.
 */
import { act } from "react";
import { createRoot } from "react-dom/client";

const mockNavigate = jest.fn();
let mockMove;

jest.mock("react-router-dom", () => ({ useNavigate: () => mockNavigate }), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: {}, track: jest.fn() }), { virtual: true });
jest.mock("@/components/LichessBoard", () => (props) => { mockMove = props.onMove; return null; }, { virtual: true });
jest.mock("@/components/ChessLoader", () => () => null, { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => children, { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, onClick, ...p }) => <button onClick={onClick} data-testid={p["data-testid"]}>{children}</button>,
}), { virtual: true });

import DiagnosticPuzzles from "./DiagnosticPuzzles";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const puzzle = (id) => ({ puzzle_id: id, fen: START, user_color: "white" });

describe("the diagnostic page", () => {
  let container; let root; let reply;

  beforeEach(async () => {
    jest.useFakeTimers();
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockNavigate.mockReset();
    global.fetch = jest.fn((url) => Promise.resolve({
      ok: true,
      json: () => Promise.resolve(String(url).includes("/attempt") ? reply
        : { status: "in_progress", current_index: 1, puzzle: puzzle("a") }),
    }));
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    await act(async () => { root.render(<DiagnosticPuzzles />); });
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    jest.useRealTimers();
  });

  const play = async (r) => {
    reply = r;
    await act(async () => { await mockMove({ from: "e2", to: "e4" }); });
  };

  test("a graded answer gets its reply before the next position", async () => {
    await play({ status: "in_progress", verdict: "MISSING", explanation: "That loses the knight.", puzzle: puzzle("b"), current_index: 2 });
    expect(container.textContent).toContain("That loses the knight.");
  });

  test("the older question set gets one too", async () => {
    await play({ status: "in_progress", is_correct: true, puzzle: puzzle("b"), current_index: 2 });
    expect(container.textContent).toContain("Yes—that idea works");
  });

  test("a half-finished line still says nothing", async () => {
    await play({ status: "in_progress", verdict: null, multi_move: { step: 2 }, explanation: "quiet", puzzle: puzzle("a") });
    expect(container.textContent).not.toContain("quiet");
    expect(container.textContent).toContain("Take your time");
  });

  test("a move we cannot grade is not called wrong", async () => {
    await play({ status: "in_progress", verdict: "UNGRADED", explanation: "Let's try another position.", puzzle: puzzle("b"), current_index: 2 });
    expect(container.textContent).toContain("I’m not sure about that one");
    expect(container.textContent).not.toContain("Not this one");
  });

  test("the result shows the next step and goes where it says", async () => {
    await play({ status: "complete", verdict: "UNDERSTOOD", diagnosis: {
      summary: "Forks went well. Next, we'll work on pins.", headline_gap: "pin",
      per_concept: { fork: { level: "solid", display_name: "Forks" }, skewer: { level: "question", display_name: "Skewers" } },
      next: { kind: "lesson", idea: "pin", name: "Pins", say: "Let's learn how to find a pin.", practice_href: "/training/pattern/pin" },
    } });
    await act(async () => { jest.advanceTimersByTime(2500); });
    expect(container.textContent).toContain("Let's learn how to find a pin.");
    expect(container.textContent).toContain("I’d like to ask this again");
    await act(async () => container.querySelector('[data-testid="diagnostic-start-training"]').click());
    expect(mockNavigate).toHaveBeenCalledWith("/training/pattern/pin");
  });
});
