import { act } from "react";
import { createRoot } from "react-dom/client";
import FindFirst, { FindResult, findMoment, guessUci, resultLine, scrollToReason } from "./FindFirst";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
jest.mock("@/App", () => ({ API: "/api" }));
jest.mock("@/components/LichessBoard", () => function FakeBoard({ fen, onMove, interactive }) {
  return (
    <button type="button" data-testid="fake-board" data-fen={fen} data-interactive={String(!!interactive)}
            onClick={() => onMove({ from: "g1", to: "f3", san: "Nf3" })}>board</button>
  );
});

const FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2";
const ANALYSIS = { stockfish_analysis: { move_evaluations: [
  { move_number: 2, is_opponent_move: true, fen_before: "x", move: "Nc6" },
  { move_number: 2, fen_before: FEN, move: "Qh5" },
] } };

let host; let root;
beforeEach(() => { host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); delete global.fetch; });
const byId = (id) => host.querySelector(`[data-testid="${id}"]`);

test("the moment is his own move, from the stored analysis", () => {
  expect(findMoment(ANALYSIS, "2")).toEqual({ fen: FEN, played: "Qh5" });
  expect(findMoment(ANALYSIS, "9")).toBeNull();
  expect(findMoment(null, "2")).toBeNull();
});

test("a promotion is sent with its piece", () => {
  expect(guessUci({ from: "e7", to: "e8", san: "e8=Q+" })).toBe("e7e8q");
  expect(guessUci({ from: "g1", to: "f3", san: "Nf3" })).toBe("g1f3");
});

test("no reply ends at wrong: every one leads to the better move", () => {
  expect(resultLine({ kind: "wrong", san: "Qh5" })).toBe("Not Qh5. Here is the better move, and why.");
  expect(resultLine({ kind: "right", san: "Nf3", best: "Nf3" })).toBe("Yes. Nf3 is the better move. Here is why.");
  expect(resultLine({ kind: "right", san: "Nc3", best: "Nf3" })).toContain("works too");
  expect(resultLine({ kind: "unchecked", san: "Nf3" })).toContain("Here is the better move");
});

test("the board asks first, then his guess goes to the verified grader", async () => {
  const onGuessed = jest.fn();
  global.fetch = jest.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ is_correct: false, best_move_san: "Nf3" }) }));
  await act(async () => {
    root.render(<FindFirst gameId="g1" analysis={ANALYSIS} moveNumber="2" userColor="white" onGuessed={onGuessed} />);
  });
  expect(byId("find-first").textContent).toContain("You played Qh5");
  expect(byId("fake-board").dataset.fen).toBe(FEN);
  await act(async () => { byId("fake-board").click(); });
  const [url, init] = global.fetch.mock.calls.find(([u]) => u === "/api/lab/evaluate-move");
  expect(url).toBe("/api/lab/evaluate-move");
  const body = JSON.parse(init.body);
  expect(body.puzzle_id).toBe("g1_m2");
  expect(body.user_move).toBe("g1f3");
  expect(body.submission_id).toBeTruthy();
  // The guess is asked for before anything names the answer (services/answer_memory).
  expect(body.asked_first).toBe(true);
  expect(onGuessed).toHaveBeenCalledWith({ kind: "wrong", san: "Nf3", best: "Nf3", played: "Qh5" });
  // Not a lesson step: it asks as before, and no hint was used.
  expect(byId("find-first-question")).toBeNull();
  expect(body.hint_used).toBeUndefined();
});

test("a grader that cannot check it still leads on, unticked", async () => {
  const onGuessed = jest.fn();
  global.fetch = jest.fn(() => Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({}) }));
  await act(async () => {
    root.render(<FindFirst gameId="g1" analysis={ANALYSIS} moveNumber="2" userColor="white" onGuessed={onGuessed} />);
  });
  await act(async () => { byId("fake-board").click(); });
  expect(onGuessed).toHaveBeenCalledWith({ kind: "unchecked", san: "Nf3", played: "Qh5" });
});

test("guessing the move he played is said as that, not as a plain no", () => {
  const line = "That is the move you played. Here is the better move, and why.";
  expect(resultLine({ kind: "wrong", san: "Nxe5", played: "Nxe5" })).toBe(line);
  expect(resultLine({ kind: "unchecked", san: "Qh5+", played: "Qh5" })).toBe(line);
  expect(resultLine({ kind: "wrong", san: "Nc3", played: "Nxe5" })).toBe("Not Nc3. Here is the better move, and why.");
});

test("on a phone the reason card is brought into view once it is drawn", () => {
  jest.useFakeTimers();
  try {
    const card = document.createElement("div");
    card.setAttribute("data-testid", "move-coaching-card-v5");
    card.scrollIntoView = jest.fn();
    scrollToReason(document, 200, 40);
    jest.advanceTimersByTime(600);
    expect(card.scrollIntoView).not.toHaveBeenCalled();     // not drawn yet
    document.body.appendChild(card);
    jest.advanceTimersByTime(200);
    expect(card.scrollIntoView).toHaveBeenCalledWith({ block: "start", behavior: "smooth" });
    jest.advanceTimersByTime(2000);
    expect(card.scrollIntoView).toHaveBeenCalledTimes(1);
    card.remove();
  } finally {
    jest.useRealTimers();
  }
});

test("the result line is shown above the review", async () => {
  await act(async () => { root.render(<FindResult result={{ kind: "wrong", san: "Qh5" }} />); });
  expect(byId("find-first-result").dataset.kind).toBe("wrong");
});

test("a lesson step asks its own question; the hint is behind a button and counts as help", async () => {
  const onGuessed = jest.fn();
  global.fetch = jest.fn((url) => Promise.resolve(url.includes("/lab/ai-lesson-step/")
    ? { ok: true, json: () => Promise.resolve({ step: { title: "Endgames: push the passed pawn",
        question: "You are winning, with little time left. What is the simplest plan?",
        hint: "Your passed pawn wants to move." } }) }
    : { ok: true, json: () => Promise.resolve({ is_correct: true, best_move_san: "Nf3" }) }));
  await act(async () => {
    root.render(<FindFirst gameId="g1" analysis={ANALYSIS} moveNumber="2" userColor="white" onGuessed={onGuessed} />);
  });
  expect(global.fetch.mock.calls[0][0]).toBe("/api/lab/ai-lesson-step/g1_m2");
  expect(byId("find-first-question").textContent).toBe("You are winning, with little time left. What is the simplest plan?");
  expect(byId("find-first").textContent).toContain("Endgames: push the passed pawn");
  expect(byId("find-first-hint")).toBeNull();                 // hidden until asked for
  await act(async () => { byId("find-first-hint-button").click(); });
  expect(byId("find-first-hint").textContent).toBe("Your passed pawn wants to move.");
  await act(async () => { byId("fake-board").click(); });
  const [, init] = global.fetch.mock.calls.find(([u]) => u === "/api/lab/evaluate-move");
  expect(JSON.parse(init.body)).toMatchObject({ puzzle_id: "g1_m2", user_move: "g1f3", hint_used: true });
});

// Lesson 1 "Punish their mistake": "Is there something here for you?" first.
const PREV_FEN = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";
const SPOT_ANALYSIS = { stockfish_analysis: { move_evaluations: [
  { move_number: 1, fen_before: "x", fen_after: PREV_FEN, move: "e4" },
  { move_number: 2, fen_before: FEN, move: "Qh5" },
] } };
const spotFetch = (spotReply) => jest.fn((url) => Promise.resolve(url.includes("/lab/ai-lesson-step/")
  ? { ok: true, json: () => Promise.resolve({ step: { title: "Punish their mistake",
      question: "Find the move that punishes it.", hint: null, spot: true,
      spot_question: "Is there something here for you?" } }) }
  : url.endsWith("/lab/ai-lesson-spot")
    ? { ok: true, json: () => Promise.resolve(spotReply) }
    : { ok: true, json: () => Promise.resolve({ is_correct: true, best_move_san: "Nf3" }) }));

test("their last move is found on the board, from his previous position", () => {
  expect(findMoment(SPOT_ANALYSIS, "2").their).toBe("e5");
});

test("a spot step asks yes or no first, with the board locked; a chance then asks for the move", async () => {
  const onGuessed = jest.fn();
  global.fetch = spotFetch({ correct: true, chance: true, next: "find" });
  await act(async () => {
    root.render(<FindFirst gameId="g1" analysis={SPOT_ANALYSIS} moveNumber="2" userColor="white" onGuessed={onGuessed} />);
  });
  expect(byId("find-first-their-move").textContent).toBe("They just played e5.");
  expect(byId("find-first-spot-question").textContent).toBe("Is there something here for you?");
  expect(byId("fake-board").dataset.interactive).toBe("false");
  expect(byId("find-first-question")).toBeNull();
  await act(async () => { byId("find-first-spot-yes").click(); });
  const [, init] = global.fetch.mock.calls.find(([u]) => u === "/api/lab/ai-lesson-spot");
  expect(JSON.parse(init.body)).toEqual({ puzzle_id: "g1_m2", answer: "yes" });
  expect(byId("find-first-spot-result").textContent).toBe("Yes. Their move gave you a chance. Now find the move.");
  expect(byId("find-first-question").textContent).toBe("Find the move that punishes it.");
  expect(byId("fake-board").dataset.interactive).toBe("true");
  await act(async () => { byId("fake-board").click(); });
  expect(onGuessed).toHaveBeenCalledWith(expect.objectContaining({ kind: "right" }));
});

test("on a proved nothing-here position the answer itself ends the step", async () => {
  const onGuessed = jest.fn();
  global.fetch = spotFetch({ correct: true, chance: false, next: "done" });
  await act(async () => {
    root.render(<FindFirst gameId="g1" analysis={SPOT_ANALYSIS} moveNumber="2" userColor="white" onGuessed={onGuessed} />);
  });
  await act(async () => { byId("find-first-spot-no").click(); });
  expect(onGuessed).toHaveBeenCalledWith({ kind: "spot_right", played: "Qh5" });
  expect(global.fetch.mock.calls.some(([u]) => u === "/api/lab/evaluate-move")).toBe(false);
  expect(resultLine({ kind: "spot_right" })).toBe("Right. Their move gave you nothing new this time.");
  expect(resultLine({ kind: "spot_wrong" })).toBe("Not this time. Their move gave you nothing new here.");
});

test("a spot answer the server cannot check says so and asks for the move", async () => {
  global.fetch = jest.fn((url) => Promise.resolve(url.includes("/lab/ai-lesson-step/")
    ? { ok: true, json: () => Promise.resolve({ step: { question: "Find it.", spot: true, spot_question: "Is there something here for you?" } }) }
    : { ok: false, status: 500, json: () => Promise.resolve({}) }));
  await act(async () => {
    root.render(<FindFirst gameId="g1" analysis={SPOT_ANALYSIS} moveNumber="2" userColor="white" onGuessed={jest.fn()} />);
  });
  await act(async () => { byId("find-first-spot-yes").click(); });
  expect(byId("find-first-spot-error").textContent).toContain("I could not check that answer");
  expect(byId("fake-board").dataset.interactive).toBe("true");
});
