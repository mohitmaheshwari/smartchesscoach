/**
 * ProbeSession: the two things the screen must never get wrong.
 *
 * 1. It must not reveal anything before the answer is in. A probe that
 *    leaks is not a measurement, and the leak would be invisible in the
 *    numbers afterwards -- they would simply be flattering.
 * 2. Confidence must be asked BEFORE the verdict, and ride along in the
 *    same request. Asked afterwards it measures memory of the verdict.
 *
 * Also checked: "I'm not sure" is offered on every item, including ones
 * where the answer is yes. Offering it only on hard questions is a hint.
 */
import { act } from "react";
import { createRoot } from "react-dom/client";

// React 18+ wants this set before any act() call, including the unmount in
// afterEach; without it every test prints a warning that is not a failure
// but buries real ones.
global.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("react-router-dom", () => ({ Link: ({ children }) => children }), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
// The board is captured rather than discarded, because what the page
// hands the board IS the behaviour under test for arrows and coordinates.
jest.mock("@/components/LichessBoard", () => (props) => {
  global.__boardProps = props;
  return null;
}, { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, onClick, disabled }) => (
    <button onClick={onClick} disabled={disabled}>{children}</button>
  ),
}), { virtual: true });
jest.mock("lucide-react", () => new Proxy({}, {
  get: () => () => null,
}), { virtual: true });

const ProbeSession = require("./ProbeSession").default;

const ITEM = {
  item_id: "p0801r-abc",
  task: "concept_discrimination",
  fen: "r3k2r/ppp2ppp/8/3N4/8/8/PPP2PPP/R3K2R w - - 0 1",
  side_to_move: "white",
  max_taps: 1,
  imposed_time_s: null,
  prompt: "Can you win material with a knight fork here?",
  may_answer_unsure: true,
  may_answer_none: true,
  asks_confidence: true,
};

// An opponent_reply item: the prompt names a move the board must show.
// The FEN is the one verified by backfill_probe_context_move.py against
// Lichess puzzle 03ysU, where moves[1] is g4f4 (Rgxf4).
const REPLY_ITEM = {
  item_id: "p1506-03ysU",
  task: "opponent_reply",
  fen: "3q1k1r/5p2/4p2p/p2pP2Q/5R2/P1r5/6PP/5RK1 b - - 0 32",
  side_to_move: "black",
  max_taps: 2,
  imposed_time_s: null,
  prompt: "You played Rgxf4. What is the opponent's strongest reply?",
  context_move: "g4f4",
  may_answer_unsure: true,
  may_answer_none: false,
  asks_confidence: true,
};

let container;
let root;
let calls;
let served;

function mockFetch() {
  calls = [];
  served = ITEM;
  global.__boardProps = null;
  global.fetch = jest.fn(async (url, options = {}) => {
    calls.push({ url, body: options.body ? JSON.parse(options.body) : null });
    if (String(url).includes("/probe/next")) {
      return { ok: true, json: async () => ({ item: served, remaining: 7 }) };
    }
    return {
      ok: true,
      json: async () => ({
        verdict: "correct",
        counted: true,
        why_not_counted: "",
        accepted_answers: ["yes"],
        truth_source: "lichess_puzzles/abc",
        was_a_control: false,
        remaining: 6,
      }),
    };
  });
}

async function mount() {
  container = document.createElement("div");
  document.body.appendChild(container);
  await act(async () => {
    root = createRoot(container);
    root.render(<ProbeSession />);
  });
}

function buttonsByText() {
  return Array.from(container.querySelectorAll("button"));
}

async function clickText(text) {
  const btn = buttonsByText().find((b) => b.textContent.trim() === text);
  if (!btn) throw new Error(`no button "${text}" in: ` +
    buttonsByText().map((b) => b.textContent.trim()).join(" | "));
  await act(async () => {
    btn.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
}

beforeEach(mockFetch);

afterEach(async () => {
  await act(async () => root && root.unmount());
  container?.remove();
  jest.clearAllMocks();
});

test("the fetched URL is exactly right, prefix and all", async () => {
  // THE BUG THIS EXISTS FOR. `API` from @/App is already "/api", and the
  // first version of this page passed "/api/diagnostic/probe/next" on top
  // of it, so the browser fetched "/api/api/diagnostic/probe/next" and got
  // a 404. Every other test here passed, because they all asserted that
  // the url CONTAINED "/probe/next" -- which a doubled prefix also does.
  // Deployed, it rendered an empty "Not Found" page.
  await mount();
  expect(calls[0].url).toBe("https://api.test/diagnostic/probe/next");
});

test("the Develop row's ?row= asks only that row's questions", async () => {
  // The day card opens /probe?row=CG-15-06 so every question asks for the
  // opponent's move, as the row's title says.
  window.history.pushState({}, "", "/probe?row=CG-15-06");
  try {
    await mount();
    expect(calls[0].url).toBe("https://api.test/diagnostic/probe/next?row_id=CG-15-06");
  } finally {
    window.history.pushState({}, "", "/");
  }
});

test("an opponent_reply control can be answered 'There is no reply'", async () => {
  // S11, 17 Dec: "You played Qxg2#" was checkmate, so no reply existed, and
  // the page offered no way to say so.
  served = { ...REPLY_ITEM, item_id: "p1506c-004yJ", may_answer_none: true,
             prompt: "You played Qxg2. What is the opponent's strongest reply?" };
  await mount();
  await clickText("There is no reply");
  await clickText("Certain");
  const answer = calls.find((c) => String(c.url).includes("/probe/answer"));
  expect(answer.body.answered_none).toBe(true);
  expect(answer.body.answer).toBeUndefined();
});

test("a move question that cannot be 'none' shows no such button", async () => {
  served = REPLY_ITEM;                       // may_answer_none: false
  await mount();
  expect(buttonsByText().some((b) => b.textContent.includes("There is no reply"))).toBe(false);
});

test("the answer URL is exactly right too", async () => {
  await mount();
  await clickText("Yes");
  await clickText("Certain");
  const post = calls.find((c) => c.body !== null);
  expect(post.url).toBe("https://api.test/diagnostic/probe/answer");
});

test("nothing on screen reveals the answer before it is given", async () => {
  await mount();
  const text = container.textContent;
  expect(text).toContain("Can you win material with a knight fork here?");
  // The accepted answer, the truth source and the word "control" must be
  // nowhere on the page yet.
  expect(text).not.toContain("Accepted");
  expect(text).not.toContain("lichess_puzzles");
  expect(text.toLowerCase()).not.toContain("control");
  expect(text).not.toContain("That works");
});

test("answering does not send until he says how sure he is", async () => {
  await mount();
  await clickText("Yes");
  // Still no POST: only the initial GET has happened.
  expect(calls.filter((c) => c.body !== null)).toHaveLength(0);
  expect(container.textContent).toContain("How sure are you?");
  // And the verdict is still not on screen.
  expect(container.textContent).not.toContain("That works");
});

test("the confidence rides along in the same request as the answer", async () => {
  await mount();
  await clickText("Yes");
  await clickText("Fairly sure");
  const post = calls.find((c) => c.body !== null);
  expect(post.body.item_id).toBe("p0801r-abc");
  expect(post.body.answer).toBe("yes");
  expect(post.body.confidence).toBe(0.7);
  // The client never claims the timing itself; the server decides.
  expect(post.body).not.toHaveProperty("confidence_before_feedback");
});

test("the verdict and the truth appear only after the answer is sent", async () => {
  await mount();
  await clickText("Yes");
  await clickText("Certain");
  expect(container.textContent).toContain("That works");
  expect(container.textContent).toContain("Accepted");
});

test("he can change his answer before committing", async () => {
  await mount();
  await clickText("Yes");
  const change = Array.from(container.querySelectorAll("button"))
    .find((b) => b.textContent.includes("change my answer"));
  await act(async () => {
    change.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
  expect(container.textContent).not.toContain("How sure are you?");
  expect(calls.filter((c) => c.body !== null)).toHaveLength(0);
});

test("not-sure is offered on every item and carries no confidence", async () => {
  await mount();
  await clickText("I'm not sure");
  const post = calls.find((c) => c.body !== null);
  expect(post.body.unsure).toBe(true);
  // No probability, because declining to judge is not a judgment.
  expect(post.body.confidence).toBeUndefined();
});

test("skip sends a skip and no confidence", async () => {
  await mount();
  await clickText("Skip this one");
  const post = calls.find((c) => c.body !== null);
  expect(post.body.skipped).toBe(true);
  expect(post.body.confidence).toBeUndefined();
});

test("the elapsed time is reported but never used as the answer", async () => {
  await mount();
  await clickText("Yes");
  await clickText("Not sure");
  const post = calls.find((c) => c.body !== null);
  expect(typeof post.body.elapsed_s).toBe("number");
  expect(post.body.confidence).toBe(0.35);
});

test("an exhausted bank is a clean end, not an error", async () => {
  global.fetch = jest.fn(async () => ({
    ok: true,
    json: async () => ({ item: null, remaining: 0 }),
  }));
  await mount();
  expect(container.textContent).toContain("Nothing left to ask");
});

// =====================================================================
// THE BOARD ITSELF
//
// Mohit, 2026-12-02: "the board is very bad, and no arrow for the move
// that is under question... make it our board with a1 and a2 thing and
// the arrow that's there."
// =====================================================================

test("the board is labelled a-h and 1-8, like every chess site", async () => {
  // The page shipped with no coordinates of any kind, which is most of
  // why the board read as bare. Edge coordinates, not the all-64-square
  // overlay -- the same choice MotifFindDrill made for the same reason.
  await mount();
  expect(global.__boardProps.edgeCoordinates).toBe(true);
  expect(global.__boardProps.showCoordinates).toBe(false);
});

test("the move the question names is drawn as an arrow", async () => {
  served = REPLY_ITEM;
  await mount();
  const p = global.__boardProps;
  expect(p.arrows).toEqual([["g4", "f4", "blue"]]);
  // "blue" + vividArrows is the navy engine-line brush. Passing the
  // brush NAME as the colour would silently fall through to plain blue.
  expect(p.vividArrows).toBe(true);
  expect(p.disableArrows).toBe(false);
  // And the two squares highlighted, the way a real board shows a move.
  expect(p.lastMove).toEqual(["g4", "f4"]);
});

test("an item with no context move gets no arrow of ours at all", async () => {
  await mount(); // the default ITEM has no context_move
  const p = global.__boardProps;
  expect(p.arrows).toEqual([]);
  expect(p.disableArrows).toBe(true);
  expect(p.lastMove).toBe(null);
});

test("a find-the-move item is never given an arrow", async () => {
  // Belt and braces: the server already empties context_move for this
  // task, but if one ever arrived the page must not draw the answer.
  served = { ...REPLY_ITEM, task: "board_move", context_move: "" };
  await mount();
  expect(global.__boardProps.arrows).toEqual([]);
  expect(global.__boardProps.disableArrows).toBe(true);
});

test("the arrow does not make the board answerable on a reply item", async () => {
  // opponent_reply is still a move task: he taps his answer on the same
  // board that carries the context arrow.
  served = REPLY_ITEM;
  await mount();
  expect(global.__boardProps.interactive).toBe(true);
  expect(global.__boardProps.orientation).toBe("black");
});
