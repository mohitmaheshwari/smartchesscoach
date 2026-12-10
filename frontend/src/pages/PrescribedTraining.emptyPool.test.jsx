/**
 * The coaching panel (framing text + Socratic question + Show-the-solution/
 * Skip links) was gated only on `puzzleState`, never on `currentPuzzle`
 * actually existing. With an empty puzzle pool, currentPuzzle is undefined
 * and puzzleState stays at its initial "thinking" — so the panel rendered
 * anyway, falling through to static per-weakness copy
 * ("Which of your pieces has no defender?" for piece_safety) as if a real
 * puzzle were loaded, right next to a board that correctly said "No puzzle
 * available". Reported live 2026-09-09 on /training/pattern/piece_safety.
 *
 * Fix: render an honest empty state in the coaching panel too when there's
 * no currentPuzzle, instead of falling through to fabricated content.
 */
import { act } from "react";
import { createRoot } from "react-dom/client";

const mockNavigate = jest.fn();

jest.mock("react-router-dom", () => ({
  useNavigate: () => mockNavigate,
  useSearchParams: () => [new URLSearchParams(""), jest.fn()],
  useParams: () => ({ pattern: "piece_safety" }),
  Link: ({ children }) => children,
}), { virtual: true });

jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });
jest.mock("framer-motion", () => ({
  motion: new Proxy({}, { get: () => ({ children }) => children }),
}), { virtual: true });
jest.mock("@/components/LichessBoard", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/components/training/PICPieceSafetyLesson", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/components/training/CanonicalTrainingAssignment", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/components/training/DifficultySelector", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/components/training/PersonalizedLessonWorkspace", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/hooks/useMoveCaption", () => ({
  __esModule: true, default: () => ({}),
}), { virtual: true });

const PrescribedTraining = require("./PrescribedTraining").default;

let container;
let root;

const emptyPoolPayload = { puzzles: [], weakness: "piece_safety", pool_thin: true };

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  window.posthog = { capture: jest.fn() };
  global.fetch = jest.fn(() =>
    Promise.resolve({ ok: true, json: () => Promise.resolve(emptyPoolPayload) })
  );
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete window.posthog;
  delete global.fetch;
});

test("an empty puzzle pool never fabricates a Socratic question", async () => {
  act(() => root.render(<PrescribedTraining user={{ id: "u1" }} />));
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });

  expect(container.textContent).toContain("No puzzle available");
  // The per-weakness fallback copy, whatever it currently says. Asserting
  // the old wording would keep passing for the wrong reason once it changes,
  // which is how a lock goes hollow -- so both the retired string and the
  // one that replaced it are named here.
  expect(container.textContent).not.toContain("Which of your pieces has no defender?");
  expect(container.textContent).not.toContain(
    "Something of yours can be taken here. Find the best move.");
  expect(container.textContent).not.toContain("Find the move this position asks for.");
  expect(container.textContent).not.toContain("Show the solution");
  expect(container.textContent).not.toContain("Show the move"); // renamed 2026-11-17
  expect(container.textContent).not.toContain("Skip this one");
});

test("with no puzzle on the idea just taught, it says so and offers a game", async () => {
  Object.assign(emptyPoolPayload, {
    idea: "mate_first",
    coaching_intro: { what_to_look_for: "Look at every check. One of them may be checkmate." },
  });
  act(() => root.render(<PrescribedTraining user={{ id: "u1" }} />));
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });

  expect(container.textContent).toContain("No puzzles on this idea yet");
  expect(container.textContent).toContain("Look at every check.");
  act(() => container.querySelector("button").click());
  expect(mockNavigate).toHaveBeenCalledWith("/play-with-coach");
});
