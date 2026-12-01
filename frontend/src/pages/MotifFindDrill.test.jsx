/**
 * The find-a-pin/skewer drill.
 *
 * Written 2026-12-01, because the page header had claimed since it was built
 * that "a test asserts" the no-numbers rule and there was no test file for
 * this page at all.
 *
 * Each test is a rule the drill ships under, not a styling check.
 */
import { createRoot } from "react-dom/client";
import { act } from "react";
import MotifFindDrill from "@/pages/MotifFindDrill";

let mockParams = { motif: "skewer" };
jest.mock("react-router-dom", () => ({
  useParams: () => mockParams,
  useNavigate: () => jest.fn(),
  useSearchParams: () => [new URLSearchParams("")],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "http://test/api" }));
jest.mock("@/components/Layout", () => ({
  __esModule: true,
  default: ({ children }) => <div data-testid="layout">{children}</div>,
}));
jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: {}, track: () => {} }));

// The board stands in for chessground, and records what it was handed.
jest.mock("@/components/LichessBoard", () => (props) => (
  <div
    data-testid="board"
    data-fen={props.fen}
    data-arrows={JSON.stringify(props.arrows || [])}
    data-show-coordinates={String(props.showCoordinates)}
    data-edge-coordinates={String(Boolean(props.edgeCoordinates))}
  >
    {/* Nxd4 -- legal, natural, and not the answer. An ILLEGAL square here
      would be silently swallowed by onDrop and the test would pass nothing. */}
  <button data-testid="play-wrong" onClick={() => props.onMove && props.onMove({ from: "f3", to: "d4" })} />
    <button data-testid="play-right" onClick={() => props.onMove && props.onMove({ from: "c1", to: "e3" })} />
  </div>
));

// The real position Mohit was served on 2026-12-01, from his own game.
const FEN = "r2qkbnr/ppp2pp1/3p3p/4p3/2BnP1b1/P1NP1N2/1PP2PPP/R1BQK2R w KQkq - 1 7";
const POSITION = {
  position_id: "community_training_positions:abc",
  fen: FEN,
  to_move: "white",
  source: "own_game",
  question: "Two of their pieces are on one line, and the bigger one is in front. Find the move that attacks the line.",
  task_line: "Play the move on the board.",
  reason_prompt: "Why that move?",
  reason_options: [],
};

let container;
let root;
let responses;

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  global.fetch = jest.fn(() => {
    const body = responses.shift();
    return Promise.resolve({ ok: true, status: 200, json: async () => body });
  });
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete global.fetch;
});

const render = async (listBody, ...rest) => {
  responses = [listBody, ...rest];
  await act(async () => { root.render(<MotifFindDrill user={{ user_id: "u" }} />); });
  await act(async () => { await Promise.resolve(); });
};

const click = async (testid) =>
  act(async () => {
    container.querySelector(`[data-testid="${testid}"]`)
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await Promise.resolve();
  });

const board = () => container.querySelector('[data-testid="board"]');

const READY = { ok: true, motif: "skewer", state: "ready", positions: [POSITION] };

test("no number reaches the screen while he is solving", async () => {
  // Not a score, not a count, not "3 of 10". An authored string that drifts
  // never errors on its own, which is why this is a test and not a comment.
  await render(READY);
  const onScreen = container.textContent.replace(/\s+/g, " ");
  expect(onScreen).toContain("Find the move that attacks the line");
  expect(onScreen).not.toMatch(/\d/);
});

test("the board is not covered in square names", async () => {
  // LichessBoard defaults showCoordinates to true, which labels all 64
  // squares; its own comment calls that clutter on a board being played on.
  await render(READY);
  expect(board().getAttribute("data-show-coordinates")).toBe("false");
  expect(board().getAttribute("data-edge-coordinates")).toBe("true");
});

test("a wrong move puts the original position back and draws both moves", async () => {
  // The fault Mohit hit: the answer was named in prose over a board still
  // showing HIS move, so he had to find the answer a second time, unaided.
  await render(READY, {
    ok: true, correct: false, answer_san: "Be3", answer_uci: "c1e3",
    teaching: "Look for the line before you look for the move.",
  });

  await click("play-wrong");
  await act(async () => { await Promise.resolve(); });

  expect(container.querySelector('[data-testid="motif-find-drill-verdict"]')).not.toBeNull();
  expect(container.textContent).toContain("Not this one.");
  expect(container.textContent).toContain("Be3");

  // Back to the position the question was asked about: the answer is a legal
  // move on that board and on no other.
  expect(board().getAttribute("data-fen")).toBe(FEN);

  const arrows = JSON.parse(board().getAttribute("data-arrows"));
  expect(arrows).toEqual([["f3", "d4", "red"], ["c1", "e3", "green"]]);
});

test("a right move is not corrected, and nothing is drawn over it", async () => {
  await render(READY, { ok: true, correct: true, accepted_as: "best", answer_san: "Be3", answer_uci: "c1e3" });

  await click("play-right");
  await act(async () => { await Promise.resolve(); });

  expect(container.textContent).toContain("That is the move.");
  expect(container.textContent).not.toContain("Not this one.");
  expect(JSON.parse(board().getAttribute("data-arrows"))).toEqual([]);
});

test("a different move that makes the same line is accepted on its own terms", async () => {
  await render(READY, { ok: true, correct: true, accepted_as: "also_works", answer_san: "Be3", answer_uci: "c1e3" });

  await click("play-wrong");
  await act(async () => { await Promise.resolve(); });

  expect(container.textContent).toContain("That works too.");
  expect(container.textContent).toContain("It makes the same line.");
});

test("an empty pool says which kind of empty it is", async () => {
  // A migration that has not run must not read as a finished drill.
  await render({ ok: true, motif: "skewer", state: "not_tagged", positions: [] });
  expect(container.querySelector('[data-testid="motif-find-drill-empty"]').textContent)
    .toContain("not ready yet");

  await act(async () => root.unmount());
  container.remove();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await render({ ok: true, motif: "skewer", state: "exhausted", positions: [] });
  expect(container.querySelector('[data-testid="motif-find-drill-empty"]').textContent)
    .toContain("worked through the ones we have");
});
