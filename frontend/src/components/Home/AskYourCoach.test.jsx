/**
 * Ask your coach on Home 1 (ASK_YOUR_COACH_HOME1_scope.md, signed 17 Dec).
 */
import { act } from "react";
import { createRoot } from "react-dom/client";

global.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("react-router-dom", () => ({
  Link: ({ children, to, onClick, ...rest }) => (
    <a href={to} onClick={onClick} {...rest}>{children}</a>
  ),
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("lucide-react", () => new Proxy({}, { get: () => () => null }), { virtual: true });

const AskYourCoach = require("./AskYourCoach").default;
const { QUICK_ASKS } = require("./AskYourCoach");

let container;
let root;
let calls;
let reply;
let release;

beforeEach(() => {
  calls = [];
  reply = { success: true, response: "You leave a piece where it can be taken.",
            link: "/game/g1?move=20",
            next_step: { kind: "row", id: "fix:find:g1:20", label: "Practise it: Find the better move.",
                         href: "/game/g1?move=20&find=1" } };
  release = null;
  global.fetch = jest.fn((url, options = {}) => {
    calls.push({ url, body: options.body ? JSON.parse(options.body) : null });
    return new Promise((resolve) => {
      release = () => resolve({ ok: true, json: async () => reply });
    });
  });
});

afterEach(async () => {
  await act(async () => root && root.unmount());
  container?.remove();
});

async function mount() {
  container = document.createElement("div");
  document.body.appendChild(container);
  await act(async () => {
    root = createRoot(container);
    root.render(<AskYourCoach />);
  });
}

const q = (id) => container.querySelector(`[data-testid="${id}"]`);

async function tapQuickAsk(text) {
  const btn = Array.from(container.querySelectorAll("button")).find((b) => b.textContent === text);
  await act(async () => btn.dispatchEvent(new MouseEvent("click", { bubbles: true })));
}

test("three ready questions, and a box to type in", async () => {
  await mount();
  const texts = Array.from(container.querySelectorAll("button")).map((b) => b.textContent);
  for (const ask of QUICK_ASKS) expect(texts).toContain(ask);
  expect(q("home-ask-input")).not.toBeNull();
});

test("it asks the same coach with no game, from Home, in his time zone", async () => {
  await mount();
  await tapQuickAsk("Why do I keep losing?");
  expect(calls[0].url).toBe("https://api.test/coach/play/chat");
  expect(calls[0].body.message).toBe("Why do I keep losing?");
  expect(calls[0].body.surface).toBe("home");
  expect(calls[0].body.session_id).toBeUndefined();
  expect(typeof calls[0].body.tz).toBe("string");
});

test("the coach is thinking at once, then the answer with today's practice", async () => {
  await mount();
  await tapQuickAsk("What should I work on?");
  expect(q("home-ask-thinking")).not.toBeNull();            // the first thing on screen
  await act(async () => release());
  expect(q("home-ask-thinking")).toBeNull();
  expect(q("home-ask-answer").textContent).toBe(reply.response);
  expect(q("home-ask-step").textContent).toBe("Practise it: Find the better move.");
  expect(q("home-ask-step").getAttribute("href")).toBe("/game/g1?move=20&find=1");
  expect(q("home-ask-game").getAttribute("href")).toBe("/game/g1?move=20");
});

test("with no weakness picked yet, the answer still ends on a next step", async () => {
  reply = { success: true, link: null,
            response: "I've only seen a little of your chess so far, so I haven't picked one thing for you yet.",
            next_step: { kind: "start", id: null, label: "Show me how I think", href: "/diagnostic" } };
  await mount();
  await tapQuickAsk("What should I work on?");
  await act(async () => release());
  expect(q("home-ask-step").textContent).toBe("Show me how I think");
  expect(q("home-ask-step").getAttribute("href")).toBe("/diagnostic");
});

test("an answer that names no weakness shows no practice step", async () => {
  reply = { success: true, response: "Hello.", link: null, next_step: null };
  await mount();
  await tapQuickAsk("What should I work on?");
  await act(async () => release());
  expect(q("home-ask-step")).toBeNull();
});

test("the next question sends the talk so far", async () => {
  await mount();
  await tapQuickAsk("Why do I keep losing?");
  await act(async () => release());
  const input = q("home-ask-input");
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(input, "Show me one");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => container.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  expect(calls[1].body.message).toBe("Show me one");
  expect(calls[1].body.history).toEqual([
    { role: "user", content: "Why do I keep losing?" },
    { role: "coach", content: reply.response },
  ]);
});

test("a failed call says so in plain words", async () => {
  global.fetch = jest.fn(async () => ({ ok: false, json: async () => ({}) }));
  await mount();
  await tapQuickAsk("Why do I keep losing?");
  expect(q("home-ask-answer").textContent).toMatch(/could not answer just now/);
});
