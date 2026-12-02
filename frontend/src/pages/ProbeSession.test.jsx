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
jest.mock("@/components/LichessBoard", () => () => null, { virtual: true });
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

let container;
let root;
let calls;

function mockFetch() {
  calls = [];
  global.fetch = jest.fn(async (url, options = {}) => {
    calls.push({ url, body: options.body ? JSON.parse(options.body) : null });
    if (String(url).includes("/probe/next")) {
      return { ok: true, json: async () => ({ item: ITEM, remaining: 7 }) };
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
