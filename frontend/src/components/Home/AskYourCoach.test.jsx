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
// Home 2's own talk component, as Home 3 uses it: here only where it is wired.
jest.mock("@/components/Home/conversation/HomeConversation", () => ({
  __esModule: true,
  default: ({ talk, answerPath, surface, onDone }) => (
    <div data-testid="talk-stub" data-id={talk.id} data-path={answerPath} data-surface={surface}>
      <button type="button" data-testid="talk-stub-done" onClick={onDone}>done</button>
    </div>
  ),
}), { virtual: true });

const AskYourCoach = require("./AskYourCoach").default;
const { QUICK_ASKS, EXPLAIN_MOVE } = require("./AskYourCoach");

let container;
let root;
let calls;
let reply;
let release;
let peekReply;
let openReply;
let moveCalls;

beforeEach(() => {
  calls = [];
  reply = { success: true, response: "You leave a piece where it can be taken.",
            link: "/game/g1?move=20",
            next_step: { kind: "row", id: "fix:find:g1:20", label: "Practise it: Find the better move.",
                         href: "/game/g1?move=20&find=1" } };
  release = null;
  peekReply = { conversation: null };
  openReply = { conversation: null };
  moveCalls = [];
  global.fetch = jest.fn((url, options = {}) => {
    if (String(url).includes("/home-2/move-talk")) {
      moveCalls.push(String(url));
      const body = String(url).includes("peek=1") ? peekReply : openReply;
      return Promise.resolve({ ok: true, json: async () => body });
    }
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

test("a game link says see the game; his games list says its own name", async () => {
  await mount();
  await tapQuickAsk("What should I work on?");
  await act(async () => release());
  expect(q("home-ask-game").textContent).toBe("See the game");
  // Loop check F10: a move he named that is in none or several of his games.
  reply = { success: true, response: "Which game was it?", link: "/games",
            link_label: "Your games", next_step: null };
  const input = q("home-ask-input");
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(input, "Was Nf3 a mistake?");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => container.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  await act(async () => release());
  const links = container.querySelectorAll('[data-testid="home-ask-game"]');
  expect(links[links.length - 1].textContent).toBe("Your games");
  expect(links[links.length - 1].getAttribute("href")).toBe("/games");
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


// ------------------------------------------------ explain your move (point 5)

const TALK = { id: "mine:gq:10", topic_key: "piece_safety", turns: [{ id: "s1", kind: "say", lines: ["?"] }] };

test("no move to ask about today: no explain button, and nothing was recorded", async () => {
  await mount();
  expect(moveCalls).toHaveLength(1);
  expect(moveCalls[0]).toContain("peek=1");                // asking only writes nothing
  expect(q("home-ask-explain-move")).toBeNull();
});

test("a move to ask about: the button opens Home 2's own talk, answered through the open route", async () => {
  peekReply = { conversation: TALK };
  openReply = { conversation: TALK };
  await mount();
  expect(q("home-ask-explain-move").textContent).toBe(EXPLAIN_MOVE);
  await tapQuickAsk(EXPLAIN_MOVE);
  expect(moveCalls).toHaveLength(2);
  expect(moveCalls[1]).not.toContain("peek=1");            // now it counts as shown
  const stub = q("talk-stub");
  expect(stub.getAttribute("data-id")).toBe("mine:gq:10");
  expect(stub.getAttribute("data-path")).toBe("/home-2/move-talk/answer");
  expect(stub.getAttribute("data-surface")).toBe("home_chat");
  expect(calls).toHaveLength(0);                            // the free chat never judges the move
});

test("after a question of his own, the move to explain is still offered (not the ready questions)", async () => {
  peekReply = { conversation: TALK };
  openReply = { conversation: TALK };
  await mount();
  await tapQuickAsk("Why do I keep losing?");
  await act(async () => release());
  expect(q("home-ask-answer")).not.toBeNull();
  const texts = [...container.querySelectorAll("button")].map((b) => b.textContent);
  expect(texts).not.toContain("Why do I keep losing?");   // the ready questions are gone
  expect(q("home-ask-explain-move").textContent).toBe(EXPLAIN_MOVE);
  await tapQuickAsk(EXPLAIN_MOVE);
  expect(q("talk-stub").getAttribute("data-id")).toBe("mine:gq:10");
});

test("the move went away before he tapped: he is told plainly", async () => {
  peekReply = { conversation: TALK };
  await mount();
  await tapQuickAsk(EXPLAIN_MOVE);
  expect(q("talk-stub")).toBeNull();
  expect(q("home-ask-move-none").textContent).toContain("no move of yours");
});


test("one box to type in: the chat's input hides while the move talk is open", async () => {
  peekReply = { conversation: TALK };
  openReply = { conversation: TALK };
  await mount();
  expect(q("home-ask-input")).not.toBeNull();
  await tapQuickAsk(EXPLAIN_MOVE);
  expect(q("home-ask-input")).toBeNull();
  // the talk ends: the input comes back, the talk stays on screen
  await act(async () => q("talk-stub-done").dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(q("home-ask-input")).not.toBeNull();
  expect(q("talk-stub")).not.toBeNull();
  expect(q("home-ask-something-else")).toBeNull();
});

test("he can leave the move talk for a question of his own at any time", async () => {
  peekReply = { conversation: TALK };
  openReply = { conversation: TALK };
  await mount();
  await tapQuickAsk(EXPLAIN_MOVE);
  await act(async () => q("home-ask-something-else").dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(q("home-ask-input")).not.toBeNull();
});

