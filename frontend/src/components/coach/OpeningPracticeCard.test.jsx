import React, { act } from "react";
import { createRoot } from "react-dom/client";
import OpeningPracticeCard from "./OpeningPracticeCard";

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });

let container, root, bodies;

const answer = (card) => {
  global.fetch = jest.fn((url, options) => {
    bodies.push(JSON.parse(options.body));
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ card }) });
  });
};
const show = (props) => act(async () => {
  root.render(<OpeningPracticeCard sessionId="s1" currentFen="a" {...props} />);
});

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  bodies = [];
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const CARD = { title: "Italian Game", ask: "What is the stronger move?", can_hint: true,
  hint: null, verdict: null, note: null };

test("asks the question and offers a hint", async () => {
  answer(CARD);
  await show();
  expect(container.textContent).toContain("What is the stronger move?");
  await act(async () => container.querySelector("button").click());
  expect(bodies[bodies.length - 1]).toEqual({ session_id: "s1", hint: true });
});

test("looks again after every move", async () => {
  answer(CARD);
  await show();
  answer({ ...CARD, ask: null, can_hint: false, verdict: { kind: "found", text: "Yes." } });
  await show({ currentFen: "b" });
  expect(container.textContent).toContain("Yes.");
});

test("an ordinary game is asked about once and shows nothing", async () => {
  answer(null);
  await show();
  await show({ currentFen: "b" });
  expect(global.fetch).toHaveBeenCalledTimes(1);
  expect(container.innerHTML).toBe("");
});

test("tells the page when it speaks, so the other cards can wait", async () => {
  const heard = [];
  const onVoice = (v) => heard.push(v);
  answer(CARD);
  await show({ onVoice });
  expect(heard[heard.length - 1]).toEqual({ practising: true, speaking: true, judging: false });
  answer({ ...CARD, ask: null, verdict: { kind: "missed", text: "No." } });
  await show({ onVoice, currentFen: "b" });
  expect(heard[heard.length - 1].judging).toBe(true);
  answer({ ...CARD, ask: null });
  await show({ onVoice, currentFen: "c" });
  expect(heard[heard.length - 1]).toEqual({ practising: true, speaking: false, judging: false });
});

test("stops asking as soon as the move is made", async () => {
  answer(CARD);
  await show();
  global.fetch = jest.fn(() => new Promise(() => {}));
  await show({ currentFen: "b" });
  expect(container.textContent).not.toContain("What is the stronger move?");
});

test("stays quiet when the student plays without the coach", async () => {
  answer(CARD);
  await show({ silent: true });
  expect(global.fetch).toHaveBeenCalled();
  expect(container.innerHTML).toBe("");
});

test("a late answer about an earlier move never replaces a newer one", async () => {
  let release;
  global.fetch = jest.fn(() => new Promise((r) => { release = r; }));
  await show();
  const first = release;
  await show({ currentFen: "b" });
  const reply = (text) => ({ ok: true, json: () => Promise.resolve({ card: { ...CARD, ask: text } }) });
  await act(async () => release(reply("newer")));
  await act(async () => first(reply("older")));
  expect(container.textContent).toContain("newer");
  expect(container.textContent).not.toContain("older");
});
