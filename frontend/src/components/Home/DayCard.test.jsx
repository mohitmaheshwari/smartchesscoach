/**
 * Today's tasks on Home (docs/daily_coach_plan_scope.md): the server's list,
 * ticked as he opens tasks, and a week row that never counts misses.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import DayCard from "./DayCard";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: new Proxy({}, { get: (_t, k) => k }), track: jest.fn() }), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
// The coach file DayCard reads to know whether there is a plan below. Set
// `coachFile.value` in a test to put the student in a state.
const coachFile = { value: { enabled: true, state: "ready", plan: { steps: [{ id: "s1" }] } } };
jest.mock("@/lib/coachFile", () => ({
  playFrom: jest.fn(),
  useCoachFile: () => coachFile.value,
}), { virtual: true });
jest.mock("react-router-dom", () => ({
  Link: ({ to, children, onClick, ...rest }) => <a href={to} onClick={(e) => { e.preventDefault(); onClick && onClick(e); }} {...rest}>{children}</a>,
  useNavigate: () => jest.fn(),
}), { virtual: true });
jest.mock("lucide-react", () => new Proxy({}, { get: () => (props) => <span aria-label={props["aria-label"]} /> }), { virtual: true });

const DAY = {
  enabled: true, state: "ready", day: "2026-11-18", size: "normal", sizes: ["short", "normal", "long"], all_done: false,
  tasks: [
    { id: "fix:find:g2:20", slot: "fix", action: "open", title: "Find the better move in one of your games.", text: "This week's step: x.", url: "/game/g2?move=20", done: false },
    { id: "theme:pin", slot: "new", action: "puzzles", title: "Pin", text: "A piece cannot move.", url: "/training/theme/theme-pin?count=6&from=today", count: 6, done: false },
    { id: "play:clock:5+3", slot: "play", action: "games", title: "A few games at 5+3.", text: "Your 5+3 games go better.", done: true },
  ],
  week: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((label, i) => ({ day: `d${i}`, label, state: i === 0 ? "done" : "none", today: i === 2 })),
};

async function render(body, props = {}) {
  global.fetch = jest.fn((url) => Promise.resolve({ ok: true, json: () => Promise.resolve(String(url).includes("/tick") ? { ok: true } : body) }));
  const host = document.createElement("div");
  document.body.appendChild(host);
  await act(async () => { createRoot(host).render(<DayCard {...props} />); });
  return host;
}

const A_PLAN = { enabled: true, state: "ready", plan: { steps: [{ id: "s1" }] } };

afterEach(() => {
  document.body.innerHTML = "";
  delete global.fetch;
  coachFile.value = A_PLAN;
});

test("shows the server's tasks in order, with the browser's time zone in the request", async () => {
  const host = await render(DAY);
  expect(global.fetch.mock.calls[0][0]).toMatch(/^\/api\/daily-plan\?tz=/);
  const slots = [...host.querySelectorAll("li")].map((li) => li.getAttribute("data-testid"));
  expect(slots).toEqual(["day-task-fix", "day-task-new", "day-task-play"]);
  expect(host.textContent).toContain("A few games at 5+3.");
  expect(host.textContent).not.toMatch(/missed/i);
});

test("opening a task that is done by opening ticks it; a puzzle task waits for its proof", async () => {
  const host = await render(DAY);
  await act(async () => { host.querySelector('[data-testid="day-task-new"] a').click(); });
  expect(global.fetch.mock.calls.some(([url]) => String(url).includes("/daily-plan/tick"))).toBe(false);
  await act(async () => { host.querySelector('[data-testid="day-task-fix"] a').click(); });
  const tick = global.fetch.mock.calls.find(([url]) => String(url).includes("/daily-plan/tick"));
  expect(JSON.parse(tick[1].body).task_id).toBe("fix:find:g2:20");
  expect(host.querySelector('[data-testid="day-task-fix"] [aria-label="done"]')).not.toBeNull();
});

test("the Develop row is named Develop and opening it does not tick it: his answers do", async () => {
  const develop = { id: "develop:calculation:2026-11-16", slot: "develop", action: "open", ticks: "answers",
    title: "Work out a line in your head.", text: "A few positions from your own games.", url: "/calculation-test", done: false };
  const host = await render({ ...DAY, tasks: [DAY.tasks[0], develop] });
  const row = host.querySelector('[data-testid="day-task-develop"]');
  expect(row.textContent).toContain("Develop");
  await act(async () => { row.querySelector("a").click(); });
  expect(global.fetch.mock.calls.some(([url]) => String(url).includes("/daily-plan/tick"))).toBe(false);
  expect(row.querySelector('[aria-label="done"]')).toBeNull();
});

test("renders nothing for a player without the coach pages", async () => {
  const host = await render({ enabled: false });
  expect(host.querySelector('[data-testid="day-card"]')).toBeNull();
});

test("a tick the server rejects does not stay done, and opening is tracked", async () => {
  const { track } = require("@/lib/analytics");
  const host = await render(DAY);
  global.fetch.mockImplementation((url) => Promise.resolve(
    String(url).includes("/tick") ? { ok: false, json: () => Promise.resolve({}) } : { ok: true, json: () => Promise.resolve(DAY) }));
  await act(async () => { host.querySelector('[data-testid="day-task-fix"] a').click(); });
  expect(track).toHaveBeenCalledWith("DAY_TASK_OPENED", expect.objectContaining({ content_kind: "fix" }));
  expect(host.querySelector('[data-testid="day-task-fix"] [aria-label="done"]')).toBeNull();
  expect(track).toHaveBeenCalledWith("DAY_CARD_VIEWED", expect.objectContaining({ total_items: 3, position_index: 1 }));
});


const ROOK_DAY = {
  ...DAY, stage: "rules",
  tasks: [{ id: "steps:rook", slot: "new", kind: "steps", action: "class", title: "How the rook moves",
    text: "The rook goes in straight lines until something is in the way.", url: "/learn-the-moves?class=rook", done: false }],
};

test("a First Steps day tells Home its stage, waits for the class to tick, and is not called a plan step", async () => {
  const onStage = jest.fn();
  const host = await render(ROOK_DAY, { flush: true, onStage });
  expect(onStage).toHaveBeenLastCalledWith("rules");
  expect(host.textContent).not.toContain("step one of your plan");
  await act(async () => { host.querySelector('[data-testid="day-task-new"] a').click(); });
  expect(global.fetch.mock.calls.some(([url]) => String(url).includes("/daily-plan/tick"))).toBe(false);
});

test("an ordinary day keeps the plan line and has no stage", async () => {
  const onStage = jest.fn();
  const host = await render(DAY, { flush: true, onStage });
  expect(onStage).toHaveBeenLastCalledWith(null);
  expect(host.textContent).toContain("From step one of your plan, below.");
});

/* The line promises a plan below, so it may only speak when there is one.
   A student with no analysed game still gets these rows -- New and Develop
   are picked at his level and need no games -- and he was reading
   "From step one of your plan, below." directly above CoachPlanCard's
   "Your coach needs a game before he can make you a plan." */
test("no games, so no plan below: the rows stay and the plan line goes", async () => {
  coachFile.value = { enabled: true, state: "ready", no_games: true };
  const host = await render(DAY, { flush: true });
  expect(host.textContent).not.toContain("From step one of your plan, below.");
  expect(host.textContent).toContain("Today");
  expect([...host.querySelectorAll("li")].length).toBe(3);
});

test("the file is still being built, so no plan line yet", async () => {
  coachFile.value = { enabled: true, state: "building" };
  const host = await render(DAY, { flush: true });
  expect(host.textContent).not.toContain("From step one of your plan, below.");
  expect([...host.querySelectorAll("li")].length).toBe(3);
});

test("no file at all: the rows still render and the plan line does not", async () => {
  coachFile.value = null;
  const host = await render(DAY, { flush: true });
  expect(host.textContent).not.toContain("From step one of your plan, below.");
  expect([...host.querySelectorAll("li")].length).toBe(3);
});

test("a plan with no steps is not a plan below either", async () => {
  coachFile.value = { enabled: true, state: "ready", plan: { steps: [] } };
  const host = await render(DAY, { flush: true });
  expect(host.textContent).not.toContain("From step one of your plan, below.");
});

test("a ready plan with steps says the line", async () => {
  coachFile.value = { enabled: true, state: "ready", plan: { steps: [{ id: "s1" }, { id: "s2" }] } };
  const host = await render(DAY, { flush: true });
  expect(host.textContent).toContain("From step one of your plan, below.");
});

test("a lesson task opens the lesson and waits for answers, not the open, to tick it", async () => {
  const lessonDay = { ...DAY, tasks: [
    { id: "theme:defensive_move", slot: "new", action: "lesson", title: "The defensive move", text: "x",
      url: "/lessons/defensive-move", drill_url: "/training/theme/theme-defensive_move?count=6&from=today",
      topic: "lesson:theme:defensive_move", count: 3, ticks: "answers", done: false },
  ] };
  const host = await render(lessonDay);
  const link = host.querySelector('[data-testid="day-task-new"] a');
  expect(link.getAttribute("href")).toBe("/lessons/defensive-move");
  await act(async () => { link.click(); });
  expect(global.fetch.mock.calls.some(([url]) => String(url).includes("/daily-plan/tick"))).toBe(false);
  expect(host.querySelector('[data-testid="day-task-new"] [aria-label="done"]')).toBeNull();
});

test("a FIX row after a wrong answer offers the lesson first, then the fresh position", async () => {
  const fixDay = { ...DAY, tasks: [
    { id: "fix:find:g2:31", slot: "fix", action: "open", ticks: "attempt", reason_code: "fix_after_wrong",
      title: "First the idea, then one from your games.",
      text: "Last time's mate got away from you. Let's go over the idea first, then find another one in your own games.",
      url: "/game/g2?move=31&find=1", lesson: { url: "/lessons/checks-first", topic: "lesson:checks_first" }, done: false },
  ] };
  const host = await render(fixDay);
  const links = [...host.querySelectorAll('[data-testid="day-task-fix"] a')].map((a) => a.getAttribute("href"));
  expect(links).toEqual(["/lessons/checks-first", "/game/g2?move=31&find=1"]);
  expect(host.textContent).toContain("Learn the idea first");
  // Ticked by the guess on the position, never by opening it.
  await act(async () => { host.querySelectorAll('[data-testid="day-task-fix"] a')[1].click(); });
  expect(global.fetch.mock.calls.some(([url]) => String(url).includes("/daily-plan/tick"))).toBe(false);
});

// The day is picked from the coach file. The first visit after a schema bump
// (and every new student's first visit) answers "building" while that file is
// made; the card used to fetch once and render nothing for the whole visit.
async function renderSequence(bodies) {
  let i = 0;
  global.fetch = jest.fn(() => {
    const body = bodies[Math.min(i, bodies.length - 1)];
    i += 1;
    return Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
  });
  const host = document.createElement("div");
  document.body.appendChild(host);
  await act(async () => { createRoot(host).render(<DayCard />); });
  return host;
}

const BUILDING = { enabled: true, state: "building" };

test("while the coach file builds it shows a waiting line, then the rows once ready", async () => {
  jest.useFakeTimers();
  try {
    const host = await renderSequence([BUILDING, DAY]);
    expect(host.querySelector('[data-testid="day-card-building"]')).not.toBeNull();
    expect(host.textContent).toContain("Your coach is picking today's work.");
    await act(async () => { jest.advanceTimersByTime(6000); });
    expect(global.fetch).toHaveBeenCalledTimes(2);
    expect(host.querySelector('[data-testid="day-card-building"]')).toBeNull();
    const slots = [...host.querySelectorAll("li")].map((li) => li.getAttribute("data-testid"));
    expect(slots).toEqual(["day-task-fix", "day-task-new", "day-task-play"]);
  } finally {
    jest.useRealTimers();
  }
});

test("still building after every try: the waiting line stays, never a blank card, and it stops asking", async () => {
  jest.useFakeTimers();
  try {
    const host = await renderSequence([BUILDING]);
    for (let k = 0; k < 15; k += 1) {
      await act(async () => { jest.advanceTimersByTime(6000); });
    }
    expect(global.fetch).toHaveBeenCalledTimes(11); // the first read and 10 more, as lib/coachFile.js
    expect(host.querySelector('[data-testid="day-card-building"]')).not.toBeNull();
    expect(host.textContent.trim()).not.toBe("");
  } finally {
    jest.useRealTimers();
  }
});
