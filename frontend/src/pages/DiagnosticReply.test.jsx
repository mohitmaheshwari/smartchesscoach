/**
 * The coach answers after every position, and the result is the reader's.
 *
 * Since the mate-in-two fix of September 2026 the page treated every
 * "in_progress" reply as a half-finished line, so a student saw no answer at
 * all until the very last position.
 *
 * December 2026: the page wears the first lesson's look. After a miss the board
 * shows the student's move in grey and the right one in green; the line under it
 * is only what the server proved (why_right), and the next position waits for
 * the student.
 */
import { act } from "react";
import { createRoot } from "react-dom/client";

const mockNavigate = jest.fn();
let mockMove;
let mockBoard;

jest.mock("react-router-dom", () => ({ useNavigate: () => mockNavigate }), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: {}, track: jest.fn() }), { virtual: true });
jest.mock("@/components/LichessBoard", () => {
  const { forwardRef } = require("react");
  return forwardRef((props, _ref) => { mockMove = props.onMove; mockBoard = props; return null; });
}, { virtual: true });

import DiagnosticPuzzles from "./DiagnosticPuzzles";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const OTHER = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";
const puzzle = (id, fen = START) => ({ puzzle_id: id, fen, user_color: fen === START ? "white" : "black" });

describe("the diagnostic page", () => {
  let container; let root; let reply;

  beforeEach(async () => {
    jest.useFakeTimers();
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockNavigate.mockReset();
    global.fetch = jest.fn((url) => Promise.resolve({
      ok: true,
      json: () => Promise.resolve(String(url).includes("/attempt") ? reply
        : { status: "in_progress", current_index: 1, puzzle: puzzle("a"), concept_number: 1, concepts_total: 7 }),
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
  const $ = (id) => container.querySelector(`[data-testid="${id}"]`);
  const next = (extra = {}) => ({ status: "in_progress", puzzle: puzzle("b", OTHER), current_index: 2, ...extra });

  test("a miss shows their move in grey, the right one in green, on the position asked", async () => {
    await play(next({ verdict: "MISSING", best_move_uci: "d2d4", why_right: "d4 wins the knight, and it can't be won back." }));
    expect($("diagnostic-reply").textContent).toContain("Not quite. Here’s the move.");
    expect($("diagnostic-why").textContent).toBe("d4 wins the knight, and it can't be won back.");
    expect(mockBoard.arrows).toEqual([["e2", "e4", "palegrey"], ["d2", "d4", "green"]]);
    expect(mockBoard.fen).toBe(START);
    expect(mockBoard.orientation).toBe("white");
  });

  test("nothing proved, nothing said: no reason line, and the old explanation is not shown", async () => {
    await play(next({ verdict: "MISSING", best_move_uci: "d2d4", why_right: null, explanation: "That loses the knight." }));
    expect($("diagnostic-reply").textContent).toBe("Not quite. Here’s the move.");
    expect($("diagnostic-why")).toBeNull();
    expect(container.textContent).not.toContain("That loses the knight.");
  });

  test("a miss with no move to show does not promise one", async () => {
    await play(next({ verdict: "MISSING" }));
    expect($("diagnostic-reply").textContent).toBe("Not quite.");
    expect(mockBoard.arrows).toEqual([]);
  });

  test("the older question set gets a reply too", async () => {
    await play(next({ is_correct: true }));
    expect($("diagnostic-reply").textContent).toContain("That’s it.");
  });

  test("a different good move is welcomed, and the engine's one shown", async () => {
    await play(next({ verdict: "UNDERSTOOD", best_move_uci: "d2d4" }));
    expect($("diagnostic-reply").textContent).toContain("That works too.");
    expect(mockBoard.arrows.map((a) => a[2])).toEqual(["palegrey", "green"]);
  });

  test("a half-finished line still says nothing", async () => {
    await play({ status: "in_progress", verdict: null, multi_move: { step: 2 }, explanation: "quiet", puzzle: puzzle("a") });
    expect(container.textContent).not.toContain("quiet");
    expect($("diagnostic-reply")).toBeNull();
    expect(container.textContent).toContain("No timer.");
  });

  test("a move we cannot grade is not called wrong", async () => {
    await play(next({ verdict: "UNGRADED", explanation: "Let's try another position." }));
    expect(container.textContent).toContain("I’m not sure about that one");
    expect(container.textContent).not.toContain("Not quite");
  });

  test("the next position waits for the student, then comes from Black's side", async () => {
    await play(next({ verdict: "MISSING", best_move_uci: "d2d4", concept_number: 2, concepts_total: 7 }));
    await act(async () => { jest.advanceTimersByTime(10000); });
    expect($("diagnostic-reply")).not.toBeNull();
    expect($("diagnostic-progress").textContent).toBe("Idea 1 of 7");
    await act(async () => $("diagnostic-next-btn").click());
    expect($("diagnostic-reply")).toBeNull();
    expect(mockBoard.fen).toBe(OTHER);
    expect(mockBoard.orientation).toBe("black");
    expect($("diagnostic-progress").textContent).toBe("Idea 2 of 7");
  });

  test("the answer is saved with how long it took", async () => {
    await act(async () => { jest.advanceTimersByTime(4000); });
    await play(next({ verdict: "UNDERSTOOD" }));
    const [, opts] = global.fetch.mock.calls.find(([u]) => String(u).includes("/attempt"));
    const body = JSON.parse(opts.body);
    expect(body.user_move_san).toBe("e4");
    expect(body.elapsed_s).toBeGreaterThanOrEqual(4);
  });

  test("finishing for now asks first, in the same look", async () => {
    await act(async () => $("diagnostic-skip-btn").click());
    expect(container.textContent).toContain("Finish for now?");
    await act(async () => $("diagnostic-exit-cancel").click());
    expect(container.textContent).not.toContain("Finish for now?");
  });

  test("the result shows the next step and goes where it says", async () => {
    await play({ status: "complete", verdict: "UNDERSTOOD", diagnosis: {
      summary: "Forks went well. Next, we'll work on pins.", headline_gap: "pin",
      per_concept: { fork: { level: "solid", display_name: "Forks" }, skewer: { level: "question", display_name: "Skewers" } },
      next: { kind: "lesson", idea: "pin", name: "Pins", say: "Let's learn how to find a pin.", practice_href: "/training/pattern/pin" },
    } });
    expect($("diagnostic-next-btn").textContent).toBe("See what I found");
    await act(async () => $("diagnostic-next-btn").click());
    expect(container.textContent).toContain("Let's learn how to find a pin.");
    expect(container.textContent).toContain("I’d like to ask this again");
    await act(async () => $("diagnostic-start-training").click());
    expect(mockNavigate).toHaveBeenCalledWith("/training/pattern/pin");
  });

  test("no positions at this level is said plainly, not as a failure", async () => {
    await act(async () => root.unmount());
    global.fetch = jest.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "no_pool", message: "Not enough yet." }) }));
    root = createRoot(container);
    await act(async () => { root.render(<DiagnosticPuzzles />); });
    expect(container.textContent).toContain("Let’s start from your games instead.");
    expect(container.textContent).not.toContain("went wrong");
  });
});
