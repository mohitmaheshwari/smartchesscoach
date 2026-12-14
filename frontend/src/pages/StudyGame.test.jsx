/**
 * The teaching-game walk-through (docs/daily_coach_plan_scope.md, section 9):
 * replay, stop at the moment, ask, and only then show the idea.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import StudyGame from "./StudyGame";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: new Proxy({}, { get: (_t, k) => k }), track: jest.fn() }), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
// The page now renders the product's own board. Mocked for the same reason
jest.mock("@/components/LichessBoard", () => ({ fen, onMove, arrows, lastMove }) => (
  <div data-testid="board" data-arrows={JSON.stringify(arrows || [])} data-last={JSON.stringify(lastMove)}>
    {fen}<button type="button" data-testid="board-move" onClick={() => onMove && onMove({ from: "g5", to: "g2" })} />
  </div>
), { virtual: true });
jest.mock("lucide-react", () => new Proxy({}, { get: () => () => <span /> }), { virtual: true });
jest.mock("react-router-dom", () => ({
  useParams: () => ({ puzzleId: "p1" }),
  useSearchParams: () => [new URLSearchParams("from=today")],
  useNavigate: () => jest.fn(),
}), { virtual: true });

const STUDY = {
  puzzle_id: "p1", position_id: "lichess_puzzles:p1", topic: "study-p1",
  idea_title: "Fork", idea_text: "One piece attacks two things at once.",
  opening: "Italian Game: Blackburne Shilling Gambit", solver: "black",
  moves_before: ["e4", "e5", "Nf3", "Nc6", "Bc4", "Nd4", "Nxe5", "Qg5", "Nxf7"],
  pause_fen: "r1b1kbnr/pppp1Npp/8/6q1/2BnP3/8/PPPP1PPP/RNBQK2R b KQkq - 0 5",
  solution: ["Qxg2", "Rf1", "Qxe4+", "Be2", "Nf3#"], game_after: ["Qxg2", "Rf1"], found_in_game: true, result: "0-1",
  solution_steps: [
    { san: "Qxg2", from: "g5", to: "g2", side: "black", note: "Black takes the pawn on g2. Now the queen attacks the rook on h1.", arrows: [["g2", "h1"]] },
    { san: "Rf1", from: "h1", to: "f1", side: "white", note: "White saves the rook. It goes to f1.", arrows: [] },
    { san: "Qxe4+", from: "g2", to: "e4", side: "black", note: "Black takes the pawn on e4. It gives check.", arrows: [["e4", "e1"]] },
    { san: "Be2", from: "c4", to: "e2", side: "white", note: "White has to answer the check.", arrows: [] },
    { san: "Nf3#", from: "d4", to: "f3", side: "black", note: "Checkmate.", arrows: [["f3", "e1"]] },
  ],
  outcome: "Black gives checkmate.",
};

async function render(study = STUDY) {
  global.fetch = jest.fn((url) => Promise.resolve({
    ok: true,
    json: () => Promise.resolve(String(url).includes("/attempt") ? { correct: true, answer_san: "Qxg2" } : study),
  }));
  const host = document.createElement("div");
  document.body.appendChild(host);
  await act(async () => { createRoot(host).render(<StudyGame user={{}} />); });
  return host;
}

afterEach(() => { document.body.innerHTML = ""; delete global.fetch; });

test("replays the game, then stops and asks before showing anything about the answer", async () => {
  const host = await render();
  expect(global.fetch.mock.calls[0][0]).toBe("/api/study/p1");
  expect(host.querySelector('[data-testid="study-replay"]').textContent).toContain("stops at the moment");
  await act(async () => { host.querySelector('[data-testid="study-skip"]').click(); });
  const ask = host.querySelector('[data-testid="study-ask"]');
  expect(ask.textContent).toContain("What would you play here?");
  expect(host.textContent).not.toContain("Qxg2");
  expect(host.querySelector('[data-testid="board"]').textContent).toBe(STUDY.pause_fen);
});

test("names every move of the idea, says what it does, draws what it attacks, and ends on what it won", async () => {
  const host = await render();
  const click = async (id) => { await act(async () => { host.querySelector(`[data-testid="${id}"]`).click(); }); };
  await click("study-skip");
  await click("board-move");
  expect(host.querySelector('[data-testid="study-verdict"]').textContent).toContain("That is the move.");
  await click("study-to-idea");
  expect(host.querySelector('[data-testid="study-step-2"]').dataset.state).toBe("current");
  await click("study-idea-next");
  expect(host.querySelector('[data-testid="study-idea-note"]').textContent).toBe(STUDY.solution_steps[0].note);
  expect(host.querySelector('[data-testid="study-idea"]').textContent).toContain("5... Qxg2");
  const board = host.querySelector('[data-testid="board"]');
  expect(JSON.parse(board.dataset.arrows)).toEqual([["g2", "h1", "red"]]);
  expect(JSON.parse(board.dataset.last)).toEqual(["g5", "g2"]);
  for (let i = 1; i < STUDY.solution.length; i += 1) await click("study-idea-next");
  const end = host.querySelector('[data-testid="study-idea-end"]');
  expect(end.textContent).toContain("Black gives checkmate.");
  expect(end.textContent).toContain(STUDY.idea_text);
  expect(host.textContent).not.toContain("That is the idea at work.");
  await click("study-idea-back");
  expect(host.querySelector('[data-testid="study-idea-note"]').textContent).toBe(STUDY.solution_steps[3].note);
});


// teaching_games.find_contrast + contrast_words, checked with Stockfish on the
// Fried Liver line (5...Na5 instead of 5...Nxd5: 6.Nxf7 Kxf7 loses the knight).
const CONTRAST = {
  version: 1, fen: "r1bqkb1r/ppp2ppp/5n2/n2Pp1N1/2B5/8/PPPP1PPP/RNBQK2R w KQkq - 1 6",
  before_fen: "r1bqkb1r/ppp2ppp/2n2n2/3Pp1N1/2B5/8/PPPP1PPP/RNBQK2R b KQkq - 0 5",
  defence: "Na5", mistake: "Nxd5", idea: "Nxf7", reply: ["Kxf7", "Be2", "Qxd5"], material: "loses",
  question: "Suppose Black had played Na5 instead of Nxd5. Would Nxf7 still work?",
  answer: "No. After Na5, Nxf7 runs into Kxf7. It no longer wins. White would lose material.",
  lesson: "It worked in the game only because Nxd5 allowed it. Before you play an idea, check what your opponent's last move changed.",
};

test("without an engine-checked contrast there is no 'When it fails' step", async () => {
  const host = await render();
  expect(host.querySelector('[data-testid="study-steps"]').textContent).not.toContain("When it fails");
});

test("after the idea, it asks whether the move still works after a better defence, then shows why not", async () => {
  const host = await render({ ...STUDY, contrast: CONTRAST });
  const click = async (id) => { await act(async () => { host.querySelector(`[data-testid="${id}"]`).click(); }); };
  expect(host.querySelector('[data-testid="study-steps"]').textContent).toContain("When it fails");
  await click("study-skip");
  await click("board-move");
  await click("study-to-idea");
  for (let i = 0; i < STUDY.solution.length; i += 1) await click("study-idea-next");
  await click("study-to-contrast");
  expect(host.querySelector('[data-testid="study-step-3"]').dataset.state).toBe("current");
  expect(host.querySelector('[data-testid="study-contrast-question"]').textContent).toBe(CONTRAST.question);
  // Asked before anything is revealed: the board shows the defence, not the answer.
  expect(host.querySelector('[data-testid="board"]').textContent).toBe(CONTRAST.fen);
  expect(host.querySelector('[data-testid="study-contrast-answer"]')).toBeNull();
  await click("study-contrast-fails");
  expect(host.querySelector('[data-testid="study-contrast-answer"]').textContent).toContain("Right.");
  expect(host.querySelector('[data-testid="study-contrast-answer"]').textContent).toContain(CONTRAST.answer);
  for (let i = 0; i < 1 + CONTRAST.reply.length; i += 1) await click("study-contrast-next");
  expect(host.querySelector('[data-testid="study-contrast-lesson"]').textContent).toBe(CONTRAST.lesson);
  await click("study-to-game");
  expect(host.querySelector('[data-testid="study-step-4"]').dataset.state).toBe("current");
});
