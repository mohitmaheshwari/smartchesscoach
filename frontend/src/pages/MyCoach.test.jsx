/** My Coach: the steps in order, the way back, and the talk as REFLECT. */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/Home/conversation/HomeConversation", () => ({ talk, surface, answerPath, boardHost }) => (
  <div data-testid="talk" data-surface={surface} data-path={answerPath} data-hosted={boardHost ? "yes" : "no"}>{talk.id}</div>
), { virtual: true });
jest.mock("@/components/Home/conversation/coachMemory", () => ({
  useTalkMemory: () => [{ current: null }, () => {}, () => {}],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("@/lib/coachFile", () => ({ playFrom: jest.fn() }), { virtual: true });
const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({
  Link: ({ children, to }) => <a href={to}>{children}</a>,
  useNavigate: () => mockNavigate,
}), { virtual: true });

import MyCoach, { stepsOf, tabWord, withFrom } from "./MyCoach";

const PAGE = {
  conversation: { id: "talk-1", turns: [] },
  today: {
    state: "ready", size: "normal", sizes: ["short", "normal", "long"],
    activities: [
      { slot: "fix", id: "talk", label: "Fix", title: "Talk through a move from your last game.", anchor: "coach-message", lead: true },
      { slot: "new", id: "n1", label: "New", title: "A new idea", url: "/learn/x", action: "open", lead: true },
      { slot: "look_back", id: "l1", label: "Look back", title: "An old idea", url: "/learn/y?z=1", lead: false },
    ],
  },
};

test("the url gets the way back, after any query", () => {
  expect(withFrom("/learn/x")).toBe("/learn/x?from=my-coach");
  expect(withFrom("/learn/y?z=1")).toBe("/learn/y?z=1&from=my-coach");
  expect(withFrom("/a#b")).toBe("/a?from=my-coach#b");
});

test("the tabs use the brief's names", () => {
  expect(["reflect", "fix", "new", "look_back", "play"].map((slot) => tabWord({ slot })))
    .toEqual(["Reflect", "Practice", "Learn", "Look back", "Apply"]);
  expect(tabWord({ slot: "fix", anchor: "coach-message", label: "Reflect and fix" })).toBe("Reflect");
});

test("steps follow the day's order, Apply last", () => {
  const today = { activities: [{ id: "a", slot: "play", lead: true }, { id: "b", slot: "new", lead: false },
                               { id: "t", slot: "fix", anchor: "coach-message" }, { id: "l", slot: "look_back" }] };
  expect(stepsOf(today).map((s) => s.id)).toEqual(["t", "b", "l", "a"]);
});

describe("the page", () => {
  let host;
  let root;
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    sessionStorage.clear();
    mockNavigate.mockReset();
    window.scrollTo = jest.fn();
    window.matchMedia = () => ({ matches: true, addEventListener() {}, removeEventListener() {} });
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
  });
  afterEach(() => { act(() => root.unmount()); host.remove(); });

  const open = async (status = 200, page = PAGE) => {
    global.fetch = jest.fn((url, opts) => Promise.resolve({
      ok: status === 200, status,
      json: () => Promise.resolve(url === "/api/my-coach/session"
        ? { session: { activity: JSON.parse(opts.body).activity, done: [JSON.parse(opts.body).done].filter(Boolean) } }
        : page),
    }));
    await act(async () => { root.render(<MyCoach user={{}} />); });
  };
  const byId = (id) => host.querySelector(`[data-testid="${id}"]`);

  test("it reads /my-coach and starts on the talk, as REFLECT, board beside it", async () => {
    await open();
    expect(global.fetch.mock.calls[0][0]).toMatch(/^\/api\/my-coach\?tz=/);
    expect(byId("my-coach-step-label").textContent).toContain("Reflect");
    expect(byId("my-coach-step-label").textContent).toContain("1 of 3");
    const talk = byId("talk");
    expect(talk.getAttribute("data-surface")).toBe("my_coach");
    expect(talk.getAttribute("data-path")).toBe("/home-2/talk/answer");
    expect(byId("my-coach-reflect").className).not.toContain("hidden");
    // The picture: named tabs, the count, and no lesson line when none is sent.
    expect(byId("my-coach-tab-fix").textContent).toBe("Reflect");
    expect(byId("my-coach-tab-new").textContent).toBe("Learn");
    expect(byId("my-coach-count").textContent).toBe("1 of 3");
    expect(byId("my-coach-lesson")).toBeNull();
  });

  test("the header names today's lesson", async () => {
    await open(200, { ...PAGE, strip: { working_on: "leaving a piece where it can be taken" } });
    expect(byId("my-coach-lesson").textContent).toBe("Today’s lesson · Leaving a piece where it can be taken");
  });

  test("next shows the step's card, and Open goes there with the way back and a tick", async () => {
    await open();
    await act(async () => { byId("my-coach-next").click(); });
    expect(byId("my-coach-reflect").className).toContain("hidden");
    expect(byId("my-coach-card-new").textContent).toContain("A new idea");
    await act(async () => { byId("my-coach-open").click(); });
    expect(mockNavigate).toHaveBeenCalledWith("/learn/x?from=my-coach");
    const tick = global.fetch.mock.calls.find(([u]) => u === "/api/home-3/tick");
    expect(JSON.parse(tick[1].body).task_id).toBe("n1");
    // Where he is goes to the server: first the step, then the step done.
    const said = global.fetch.mock.calls.filter(([u]) => u === "/api/my-coach/session")
      .map(([, o]) => JSON.parse(o.body));
    expect(said[0]).toMatchObject({ activity: "n1" });
    expect(said[0].done).toBeUndefined();
    expect(said[1]).toMatchObject({ activity: "n1", done: "n1" });
  });

  test("Apply opens the new Play with Coach with its row and is not ticked on opening", async () => {
    const apply = { slot: "play", id: "play:coach", label: "Apply", title: "Play a game against your coach.",
      action: "open", ticks: "game_end", lead: true,
      url: "/play-with-coach-2?lesson=piece_safety&apply=play%3Acoach&day=2026-12-14" };
    await open(200, { ...PAGE, session: { activity: "play:coach", done: [] },
      today: { ...PAGE.today, activities: [...PAGE.today.activities, apply] } });
    await act(async () => { byId("my-coach-open").click(); });
    expect(mockNavigate).toHaveBeenCalledWith(`${apply.url}&from=my-coach`);
    expect(global.fetch.mock.calls.find(([u]) => u === "/api/home-3/tick")).toBeUndefined();
    // Where he is is saved, but Apply is not "done" until its game ends.
    const said = global.fetch.mock.calls.filter(([u]) => u === "/api/my-coach/session")
      .map(([, o]) => JSON.parse(o.body));
    expect(said).toEqual([expect.objectContaining({ activity: "play:coach" })]);
    expect(said[0].done).toBeUndefined();
  });

  test("a class is not done by opening it", async () => {
    const cls = { slot: "new", id: "steps:captures", label: "New", title: "Spot every capture",
      url: "/learn-the-moves?class=captures", action: "class", lead: true };
    await open(200, { ...PAGE, session: { activity: "steps:captures", done: [] },
      today: { ...PAGE.today, activities: [PAGE.today.activities[0], cls] } });
    await act(async () => { byId("my-coach-open").click(); });
    expect(global.fetch.mock.calls.find(([u]) => u === "/api/home-3/tick")).toBeUndefined();
    const said = global.fetch.mock.calls.filter(([u]) => u === "/api/my-coach/session")
      .map(([, o]) => JSON.parse(o.body));
    expect(said[0].done).toBeUndefined();
  });

  test("Find the better move opens find-first and is not ticked on opening", async () => {
    const find = { slot: "fix", id: "fix:find:g1:12", label: "Fix", title: "Find the better move in one of your games.",
      action: "open", ticks: "attempt", lead: true, url: "/game/g1?move=12&find=1" };
    await open(200, { ...PAGE, session: { activity: "fix:find:g1:12", done: [] },
      today: { ...PAGE.today, activities: [...PAGE.today.activities, find] } });
    await act(async () => { byId("my-coach-open").click(); });
    expect(mockNavigate.mock.calls.some(([u]) => String(u).startsWith(find.url))).toBe(true);
    expect(global.fetch.mock.calls.find(([u]) => u === "/api/home-3/tick")).toBeUndefined();
    const said = global.fetch.mock.calls.filter(([u]) => u === "/api/my-coach/session")
      .map(([, o]) => JSON.parse(o.body));
    expect(said[0].done).toBeUndefined();
  });

  test("coming back starts where the server says the student left", async () => {
    await open(200, { ...PAGE, session: { activity: "l1", done: ["talk", "n1"] } });
    expect(byId("my-coach-step-label").textContent).toContain("3 of 3");
    expect(byId("my-coach-last")).toBeTruthy();
  });

  test("a plan from before sessions opens on its first open step", async () => {
    const old = { ...PAGE, session: { activity: null, step: null, done: [] },
      today: { ...PAGE.today, activities: PAGE.today.activities.map((a) => (a.id === "talk" ? { ...a, done: true } : a)) } };
    await open(200, old);
    expect(byId("my-coach-step-label").textContent).toContain("2 of 3");
    // And an answer with no session key at all is the same, not an error.
    act(() => root.unmount());
    root = createRoot(host);
    const { session, ...none } = old;
    await open(200, none);
    expect(byId("my-coach-step-label").textContent).toContain("2 of 3");
  });

  test("with no session, the first step not done", async () => {
    await open(200, { ...PAGE, session: { activity: null, done: ["talk"] } });
    expect(byId("my-coach-step-label").textContent).toContain("2 of 3");
  });

  test("leaving the talk unanswered does not mark it done", async () => {
    await open();
    await act(async () => { byId("my-coach-next").click(); });
    const said = global.fetch.mock.calls.filter(([u]) => u === "/api/my-coach/session")
      .map(([, o]) => JSON.parse(o.body));
    expect(said).toEqual([expect.objectContaining({ activity: "n1" })]);
    expect(said[0].done).toBeUndefined();
  });

  test("leaving a talk he answered marks it done", async () => {
    const answered = { ...PAGE, conversation: { id: "talk-1", turns: [{ id: "s1q:you", kind: "student", said: "x" }] } };
    await open(200, answered);
    await act(async () => { byId("my-coach-next").click(); });
    const said = global.fetch.mock.calls.filter(([u]) => u === "/api/my-coach/session")
      .map(([, o]) => JSON.parse(o.body));
    expect(said[0]).toMatchObject({ activity: "n1", done: "talk" });
  });

  test("outside the gate it says there is nothing here", async () => {
    await open(404);
    expect(host.textContent).toContain("nothing here");
  });
});
