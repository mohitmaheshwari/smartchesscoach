/**
 * The board must not move.
 *
 * That is the whole exercise. If the pieces follow the clicks, the player is
 * looking at the position instead of calculating it, and the test measures
 * nothing it was built to measure. Everything else here is secondary.
 */
import { createRoot } from "react-dom/client";
import { act } from "react";
import CalculationTest, { depthWords } from "@/pages/CalculationTest";

jest.mock("@/App", () => ({ API: "http://test/api" }));
jest.mock("react-router-dom", () => ({
  Link: ({ to, children, ...rest }) => <a href={to} {...rest}>{children}</a>,
}), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>);

let boardProps = null;
jest.mock("@/components/LichessBoard", () => (props) => {
  boardProps = props;
  return <div data-testid="board" data-fen={props.fen} />;
});

// Rook swings to e1 and the knight on e5 is pinned to the king on e8.
const FEN = "4k3/8/8/4n3/8/8/8/R5K1 w - - 0 1";
const POSITIONS = {
  positions: [{
    position_id: "g1:12", fen: FEN, game_id: "g1", move_number: 12,
    you_played: "Kf1", needs_half_moves: 3,
  }, {
    position_id: "g2:30", fen: FEN, game_id: "g2", move_number: 30,
    you_played: "a3", needs_half_moves: 3,
  }],
};

let container, root;
const boardFen = () => container.querySelector('[data-testid="board"]').getAttribute("data-fen");
const text = () => container.textContent;
const clickButton = async (label) => {
  const b = Array.from(container.querySelectorAll("button"))
    .find((x) => x.textContent.includes(label));
  await act(async () => b.click());
};

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  boardProps = null;
  global.fetch = jest.fn().mockResolvedValue({ ok: true, status: 200, json: async () => POSITIONS });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); delete global.fetch; });

const render = async () => {
  await act(async () => root.render(<CalculationTest />));
};
const playMove = async (fromSq, toSq) => {
  await act(async () => boardProps.onSquareClick(fromSq));
  await act(async () => boardProps.onSquareClick(toSq));
};


test("THE BOARD DOES NOT MOVE when a move is entered", async () => {
  await render();
  expect(boardFen()).toBe(FEN);
  await playMove("a1", "e1");
  expect(text()).toContain("Re1");
  expect(boardFen()).toBe(FEN);
});

test("the board still does not move after several half-moves", async () => {
  await render();
  await playMove("a1", "e1");
  await playMove("e8", "d8");
  expect(boardFen()).toBe(FEN);
});

test("the pieces are not draggable, only selectable", async () => {
  await render();
  expect(boardProps.selectionOnly).toBe(true);
});


// ── entering a line ───────────────────────────────────────────────────

test("two clicks name a move, so nobody has to write notation", async () => {
  await render();
  await playMove("a1", "e1");
  expect(text()).toContain("Re1");
});

test("an illegal pair of squares is not recorded as a move", async () => {
  // a1 to b3 is not a rook move. The first attempt here used a1 to a8, which
  // IS legal in this position -- the a-file is empty -- so the test failed and
  // the code was right. Fixtures get verified, not reasoned about.
  await render();
  await playMove("a1", "b3");
  expect(text()).not.toContain("Rb3");
  expect(text()).toContain("Nothing yet.");
});

test("the line alternates you and them", async () => {
  await render();
  await playMove("a1", "e1");
  await playMove("e8", "d8");
  const rows = Array.from(container.querySelectorAll('[data-testid="line"] li')).map((li) => li.textContent);
  expect(rows).toEqual(["YouRe1", "ThemKd8"]);
});

test("taking a move back removes only the last one", async () => {
  await render();
  await playMove("a1", "e1");
  await playMove("e8", "d8");
  await clickButton("Take back");
  expect(text()).toContain("Re1");
  expect(text()).not.toContain("Kd8");
});

test("the line may be a single move", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({ plies: [{ ply: 1, by: "you", move: "Re1", verdict: "sound" }],
                         sound_through: 1, stopped_early: false }),
  });
  await clickButton("Check my line");
  const body = JSON.parse(global.fetch.mock.calls[0][1].body);
  expect(body.moves).toEqual(["Re1"]);
});

test("how deep the position runs is shown, so stopping short is avoidable", async () => {
  // In words: no number reaches the student (Mohit, 25 Sep).
  await render();
  expect(text()).toContain("This one goes a few moves deep.");
  expect(text()).not.toContain("half-moves");
});

test("depth words never carry a number", () => {
  for (const n of [1, 2, 3, 5, 6, 9, 15]) {
    const w = depthWords(n);
    expect(w).not.toBe("");
    expect(w).not.toMatch(/\d/);
  }
  expect(depthWords(null)).toBe("");
});

test("the hint under the board never carries a number", async () => {
  await render();
  const hint = () => container.querySelector('[data-testid="line-hint"]').textContent;
  expect(hint()).not.toMatch(/\d/);
  await act(async () => boardProps.onSquareClick("a1"));
  expect(hint()).toContain("Now tap the square it goes to");
  expect(hint()).not.toMatch(/\d/);
});

test("a picked piece is marked as picked, not as a lost piece", async () => {
  // A bare square string draws the red 'piece lost' mark.
  await render();
  await act(async () => boardProps.onSquareClick("a1"));
  expect(boardProps.highlights).toEqual([{ square: "a1", kind: "picked" }]);
});

test("the hint says whose move it is in the line", async () => {
  await render();
  const hint = () => container.querySelector('[data-testid="line-hint"]').textContent;
  expect(hint()).toContain("Your move");
  await playMove("a1", "e1");
  expect(hint()).toContain("Their best answer");
});


// ── the verdict ───────────────────────────────────────────────────────

test("a line that holds all the way says so", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({ plies: [{ ply: 1, by: "you", move: "Re1", verdict: "sound" }],
                         sound_through: 1, stopped_early: false }),
  });
  await clickButton("Check my line");
  expect(container.querySelector('[data-testid="verdict"]')).not.toBeNull();
  expect(text()).toContain("That is the line");
});

test("stopping short is told apart from going wrong", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({ plies: [{ ply: 1, by: "you", move: "Re1", verdict: "sound" }],
                         sound_through: 1, stopped_early: true }),
  });
  await clickButton("Check my line");
  expect(text()).toContain("more to see past where you stopped");
});

test("a misjudged ending is reported even when the line was right", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({
      plies: [{ ply: 1, by: "you", move: "Re1", verdict: "sound" }],
      sound_through: 1, stopped_early: false,
      judged_the_end: { said: "level", actually: "winning", right: false },
    }),
  });
  await clickButton("Check my line");
  expect(text()).toContain("You thought it was about equal at the end. In fact you are better.");
});

test("a player with no position is told so rather than shown a made-up one", async () => {
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({ positions: [], reason: "no position from your games needs working out yet" }),
  });
  await render();
  expect(text()).toContain("Nothing to work out yet");
  expect(container.querySelector('[data-testid="board"]')).toBeNull();
});


// ── the four things Mohit found on the live page ─────────────────────

test("the board does not label every square", async () => {
  // Coordinates in all 64 cells made the board unreadable.
  await render();
  expect(boardProps.showCoordinates).toBe(false);
  // Letters and numbers along the edge only, as every chess site shows them:
  // the line is written in square names, so the edge must name the squares.
  expect(boardProps.edgeCoordinates).toBe(true);
});

test("a wrong FIRST move is not described as holding up", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({
      plies: [{ ply: 1, by: "you", move: "h4", best: "c6", verdict: "unsound" }],
      sound_through: 0, sound_continuation: ["c6", "b5", "cxb5"],
    }),
  });
  await clickButton("Check my line");
  expect(text()).toContain("That first move does not work here");
  expect(text()).not.toContain("holds up");
});

test("being told the right move comes with the line that works", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({
      plies: [{ ply: 1, by: "you", move: "h4", best: "c6", verdict: "unsound" }],
      sound_through: 0, sound_continuation: ["c6", "b5", "cxb5"],
    }),
  });
  await clickButton("Check my line");
  expect(text()).toContain("What works instead");
  expect(text()).toContain("c6  b5  cxb5");
});

test("the whose-turn hint disappears once the line has been checked", async () => {
  await render();
  await playMove("a1", "e1");
  expect(container.querySelector('[data-testid="line-hint"]')).not.toBeNull();
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({ plies: [{ ply: 1, by: "you", move: "Re1", verdict: "sound" }],
                         sound_through: 1, sound_continuation: [] }),
  });
  await clickButton("Check my line");
  expect(container.querySelector('[data-testid="line-hint"]')).toBeNull();
});

test("a line that holds is not given a correction", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({ plies: [{ ply: 1, by: "you", move: "Re1", verdict: "sound" }],
                         sound_through: 1, sound_continuation: [] }),
  });
  await clickButton("Check my line");
  expect(text()).not.toContain("What works instead");
});

// ── Step 8A: every good move, a lost position said plainly, no verdict
//    without evidence ─────────────────────────────────────────────────

test("a wrong move lists every good move, not one engine move as 'the move'", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({
      plies: [{ ply: 1, by: "you", move: "h4", best: "c6", good_moves: ["c6", "Nf3"], verdict: "unsound" }],
      sound_through: 0, sound_continuation: ["c6", "b5", "cxb5"],
    }),
  });
  await clickButton("Check my line");
  expect(text()).toContain("c6 or Nf3 work here");
  expect(text()).not.toContain("was the move");
  expect(text()).toContain("One line that works");
});

test("a position that was already lost is said to be lost (G-S09-18)", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({
      plies: [{ ply: 1, by: "you", move: "f5", best: "Qxa2", good_moves: ["Qxa2"],
                verdict: "unsound", already_lost: true }],
      lost_before_you_moved: true,
      sound_through: 0, sound_continuation: ["Qxa2"],
    }),
  });
  await clickButton("Check my line");
  expect(text()).toContain("Qxa2 holds on better");
  expect(text()).toContain("This position was already lost before you moved");
  expect(text()).not.toContain("Rf8");
});

test("a pawn move keeps its small letter in the verdict", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({
      plies: [{ ply: 1, by: "you", move: "Re1", best: "g5", good_moves: ["g5"], verdict: "unsound" }],
      sound_through: 0, sound_continuation: ["g5"],
    }),
  });
  await clickButton("Check my line");
  expect(text()).toContain("g5 works here");
  expect(text()).not.toContain("G5");
});

test("a move the engine could not check gets no verdict", async () => {
  await render();
  await playMove("a1", "e1");
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    json: async () => ({
      plies: [{ ply: 1, by: "you", move: "Re1", best: null, good_moves: [], gave_up_cp: null,
                verdict: "could_not_check" }],
      not_checked: true, found_the_idea: null, sound_through: 0, sound_continuation: [],
    }),
  });
  await clickButton("Check my line");
  expect(text()).toContain("I could not check this move");
  expect(text()).toContain("I am not giving a verdict");
  expect(text()).not.toContain("That is the line");
  expect(text()).not.toContain("does not work here");
});
