/**
 * The lesson has to ask. `step.ask` reached this component for months, was
 * mapped into every move, and was never read: the student only ever watched.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import GuidedOpeningLesson from "./GuidedOpeningLesson";

let mockBoard = null;
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/LichessBoard", () => (props) => {
  mockBoard = props;
  return <div data-testid="guided-board" />;
}, { virtual: true });
jest.mock("framer-motion", () => ({
  motion: { div: ({ children, initial, animate, exit, transition, ...p }) => <div {...p}>{children}</div> },
  AnimatePresence: ({ children }) => <>{children}</>,
}));

const ASK = "What would you play?";
const plan = (color) => ({
  player_color: color,
  chapters: [
    { key: "your_game", title: "Yours", kind: "walkthrough", play: [
      { move: "e4", say: "One." },
      { move: "e5", say: "Two.", ask: ASK, if_wrong: "Look again." },
      { move: "Nf3", say: "Three." },
    ] },
    { key: "main_line", title: "Main", kind: "walkthrough", play: [{ move: "e4" }, { move: "e5" }] },
    { key: "close", title: "What to remember", kind: "close", play: [], remember: ["Centre first."] },
  ],
});
const OPENING = { color: "white", main_line: [] };

let container;
let root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  jest.useRealTimers();
  container.remove();
  delete global.ResizeObserver;
  delete global.fetch;
});

const render = (p, props = {}) => act(async () => root.render(
  <GuidedOpeningLesson openingKey="k" opening={OPENING} plan={p} {...props} />
));
const q = (id) => container.querySelector(`[data-testid="${id}"]`);
const click = (el) => act(async () => el.click());
const wait = (ms) => act(async () => { jest.advanceTimersByTime(ms); });
const start = async () => click([...container.querySelectorAll("button")].find((b) => b.textContent.includes("Start Lesson")));

test("it stops at the student's move and waits, however long", async () => {
  const p = plan("black");
  await render(p);
  await start();
  for (let i = 0; i < 5; i += 1) await wait(5000);
  expect(q("lesson-ask").textContent).toBe(ASK);
  expect(mockBoard.movableColor).toBe("black");
  expect(mockBoard.orientation).toBe("black");
  expect(container.textContent).not.toContain("Two.");
});

const judge = (verdict, message = null) => {
  global.fetch = jest.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ verdict, message }) }));
};

test("a sound move is never called wrong: it is also good, and the question stays", async () => {
  judge("also_good", "That is also good.");
  await render(plan("black"));
  await start();
  await act(async () => mockBoard.onMove({ from: "d7", to: "d5", fen: "try" }));
  expect(q("lesson-wrong")).toBeNull();
  expect(container.textContent).not.toContain("Look again.");
  expect(q("lesson-also-good").textContent).toBe("That is also good.");
  const sent = JSON.parse(global.fetch.mock.calls[0][1].body);
  expect(global.fetch.mock.calls[0][0]).toBe("https://api.test/openings/lesson/try");
  expect(sent).toMatchObject({ move: "d7d5", expected: "e5" });
  await wait(1000);
  expect(q("lesson-question")).not.toBeNull();
});

test("a move we could not judge is not called wrong either", async () => {
  global.fetch = jest.fn(() => Promise.reject(new Error("offline")));
  await render(plan("black"));
  await start();
  await act(async () => mockBoard.onMove({ from: "d7", to: "d5", fen: "try" }));
  expect(q("lesson-wrong")).toBeNull();
  expect(q("lesson-also-good").textContent).toMatch(/may be good/);
});

test("while a try is being judged nothing is said about it, and Show me drops it", async () => {
  let reply;
  global.fetch = jest.fn(() => new Promise((r) => { reply = r; }));
  await render(plan("black"));
  await start();
  await act(async () => mockBoard.onMove({ from: "d7", to: "d5", fen: "try" }));
  expect(q("lesson-judging")).not.toBeNull();
  await click(q("lesson-show-me"));
  await act(async () => reply({ ok: true, json: () => Promise.resolve({ verdict: "wrong" }) }));
  expect(q("lesson-wrong")).toBeNull();
  expect(container.textContent).toContain("Two.");
});

test("a wrong move is shown, explained and taken back; the right one moves on", async () => {
  judge("wrong");
  const p = plan("black");
  await render(p);
  await start();
  const before = mockBoard.fen;
  await act(async () => mockBoard.onMove({ from: "d7", to: "d5", fen: "wrong-fen" }));
  expect(mockBoard.fen).toBe("wrong-fen");
  expect(q("lesson-wrong").textContent).toBe("Look again.");
  await wait(1000);
  expect(mockBoard.fen).toBe(before);
  await act(async () => mockBoard.onMove({ from: "e7", to: "e5", fen: "x" }));
  expect(q("lesson-found")).not.toBeNull();
  expect(container.textContent).toContain("Two.");
  expect(q("lesson-question")).toBeNull();
});

test("show me plays the move without claiming the student found it", async () => {
  const p = plan("black");
  await render(p);
  await start();
  await click(q("lesson-show-me"));
  expect(container.textContent).toContain("Two.");
  expect(q("lesson-found")).toBeNull();
});

test("a question about the other side's move is never put to this student", async () => {
  const p = plan("white");
  await render(p);
  await start();
  for (let i = 0; i < 4; i += 1) await wait(3500);
  expect(q("lesson-question")).toBeNull();
  expect(container.textContent).toContain("Three.");
});

test("a chapter of the student's own mistakes is played into, not left empty", async () => {
  const p = { player_color: "white", chapters: [{
    key: "your_game", title: "The move that cost you", kind: "your_game", play: [],
    ask: "Same position. What would you play now?",
    mistakes: [{ moves_before: ["e4", "e5"], your_move: "a3", best_move: "Nf3" }],
  }] };
  await render(p);
  await start();
  await wait(2000);
  expect(q("lesson-ask").textContent).toBe("Same position. What would you play now?");
});

test("the closing chapter says what to remember and finishes the lesson", async () => {
  const onComplete = jest.fn();
  const onStartPractice = jest.fn();
  const p = { player_color: "white", chapters: plan("white").chapters.slice(1) };
  await render(p, { onComplete, onStartPractice });
  await start();
  await wait(1500);
  await click(q("lesson-next-chapter"));
  expect(q("lesson-closing").textContent).toContain("Centre first.");
  expect(onComplete).toHaveBeenCalledTimes(1);
  await click(q("lesson-pawn-shape"));
  expect(mockBoard.fen.split(" ")[0]).toBe("4k3/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/4K3");
});

test("each move says whose it is, and never promises a reason it does not give", async () => {
  await render(plan("white"));
  await start();
  expect(q("lesson-mover").textContent).toBe("You play");
  await wait(3500);
  expect(q("lesson-mover").textContent).toBe("Black plays");
  expect(container.textContent).not.toMatch(/reason for this move|key idea\.\.\.|Why this move/i);
});

test("on a phone the question sits with the board, not down in the coach's panel", async () => {
  window.matchMedia = (query) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} });
  const seen = [];
  Element.prototype.scrollIntoView = function scrolled(opts) { seen.push(opts.block); };
  try {
    await render(plan("black"));
    await start();
    const question = q("lesson-question");
    const board = q("guided-board");
    expect(board.compareDocumentPosition(question) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(question.compareDocumentPosition(q("lesson-mover")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.querySelectorAll('[data-testid="lesson-question"]')).toHaveLength(1);
    expect(seen).toContain("nearest");
  } finally {
    delete window.matchMedia;
    delete Element.prototype.scrollIntoView;
  }
});
