/**
 * Coach Chat: the student asks in a game and the answer comes back in place.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("lucide-react", () => ({
  MessageCircle: () => null,
  Send: () => null,
  X: () => null,
}), { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, size, variant, ...rest }) => <button {...rest}>{children}</button>,
}), { virtual: true });
jest.mock("@/components/ui/textarea", () => {
  const ReactModule = require("react");
  return {
    Textarea: ReactModule.forwardRef((props, ref) => <textarea ref={ref} {...props} />),
  };
}, { virtual: true });
jest.mock("@/components/shared/FlagMoveDialog", () => ({ InlineFlag: () => null }),
  { virtual: true });

const CoachChat = require("./CoachChat").default;

let container;
let root;
const at = (id) => container.querySelector(`[data-testid="${id}"]`);
const all = (id) => [...container.querySelectorAll(`[data-testid="${id}"]`)];
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const answer = (body, ok = true) => ({ ok, status: ok ? 200 : 500, json: async () => body });

const show = (props = {}) =>
  act(() => root.render(
    <CoachChat sessionId="s1" open onOpenChange={jest.fn()} fen="FEN" {...props} />
  ));

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.spyOn(console, "error").mockImplementation(() => {});
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  jest.restoreAllMocks();
});

test("closed, it is one bar that asks to be opened", () => {
  const onOpenChange = jest.fn();
  show({ open: false, onOpenChange });
  act(() => at("coach-chat-toggle").click());
  expect(onOpenChange).toHaveBeenCalledWith(true);
});

test("a question is sent with this game, and the answer is shown", async () => {
  global.fetch = jest.fn(async () => answer({ success: true, response: "Look at b5." }));
  show();
  act(() => all("coach-chat-starter")[0].click());
  await settle();
  const [url, options] = global.fetch.mock.calls[0];
  expect(url).toBe("/api/coach/play/chat");
  expect(JSON.parse(options.body)).toEqual({
    session_id: "s1", message: "What should I look for here?", history: [],
  });
  expect(at("coach-chat-answer").textContent).toBe("Look at b5.");
  expect(all("coach-chat-starter")).toHaveLength(0);
});

test("after the game the starters are about the game that was played", () => {
  show({ gameOver: true });
  expect(all("coach-chat-starter")[0].textContent).toBe("Where did this game go wrong?");
});

test("a failure says so and can be asked again", async () => {
  global.fetch = jest.fn()
    .mockResolvedValueOnce(answer({}, false))
    .mockResolvedValueOnce(answer({ response: "Here you are." }));
  show();
  act(() => all("coach-chat-starter")[0].click());
  await settle();
  expect(at("coach-chat-answer").textContent).toContain("I couldn't answer just then.");
  act(() => [...container.querySelectorAll("button")]
    .find((b) => b.textContent === "Ask again").click());
  await settle();
  const answers = all("coach-chat-answer");
  expect(answers[answers.length - 1].textContent).toBe("Here you are.");
});

test("an answer about the last game does not land in the next one", async () => {
  let release;
  global.fetch = jest.fn(() => new Promise((resolve) => { release = resolve; }));
  show();
  act(() => all("coach-chat-starter")[0].click());
  show({ sessionId: "s2" });
  await act(async () => { release(answer({ response: "Old board." })); });
  await settle();
  expect(container.textContent).not.toContain("Old board.");
});
