/** The Home dashboard: today's rows open My Coach at that step, the button
 *  says Start or Continue from the day's own ticks, folds only when true. */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/Home/CoachPlanCard", () => () => <div data-testid="plan" />, { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({
  Link: ({ children, to }) => <a href={to}>{children}</a>,
  useNavigate: () => mockNavigate,
}), { virtual: true });

import HomeDashboard, { dayState, stepsOf } from "./HomeDashboard";

const acts = (doneNew = false) => [
  { slot: "fix", id: "talk", label: "Fix", title: "Talk through a move from your last game.", anchor: "coach-message", lead: true, done: false },
  { slot: "new", id: "n1", label: "New", title: "A new idea", url: "/learn/x", lead: false, done: doneNew },
];
const page = (extra = {}) => ({
  since: "You have played two games since we last spoke.",
  strip: { rating: 1491, goal: 1600, working_on: "leaving a piece where it can be taken" },
  ask_goal: null,
  today: { state: "ready", size: "normal", sizes: ["short", "normal", "long"], activities: acts() },
  clock_advice: null,
  watchlist: [],
  ...extra,
});

test("steps run in My Coach's order and the day says start, continue or done", () => {
  expect(stepsOf({ activities: [{ id: "a", lead: false }, { id: "b", lead: true }] }).map((s) => s.id)).toEqual(["b", "a"]);
  expect(dayState([{ done: false }, { done: false }])).toBe("start");
  expect(dayState([{ done: true }, { done: false }])).toBe("continue");
  expect(dayState([{ done: true }])).toBe("done");
});

describe("the page", () => {
  let host;
  let root;
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    sessionStorage.clear();
    mockNavigate.mockReset();
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
  });
  afterEach(() => { act(() => root.unmount()); host.remove(); });

  const open = async (body, status = 200) => {
    global.fetch = jest.fn(() => Promise.resolve({ ok: status === 200, status, json: () => Promise.resolve(body) }));
    await act(async () => { root.render(<HomeDashboard user={{ name: "Asha Rao" }} />); });
  };
  const byId = (id) => host.querySelector(`[data-testid="${id}"]`);

  test("it reads /home-dashboard and shows greeting, rating, goal and the rows", async () => {
    await open(page());
    expect(global.fetch.mock.calls[0][0]).toMatch(/^\/api\/home-dashboard\?tz=/);
    expect(host.textContent).toMatch(/, Asha\./);
    expect(byId("home-dash-rating").textContent).toContain("1491");
    expect(byId("home-dash-rating").textContent).toContain("1600");
    expect(byId("home-dash-to-go").textContent).toBe("109 to go");
    expect(byId("home-dash-fix")).not.toBeNull();
    expect(byId("home-dash-start").textContent).toBe("Start today’s coaching");
    // No talk on this page, ever.
    expect(byId("talk")).toBeNull();
  });

  test("a row opens My Coach at that step; nothing is ticked here", async () => {
    await open(page());
    await act(async () => { byId("home-dash-new").click(); });
    expect(sessionStorage.getItem("my_coach_at")).toBe("n1");
    expect(mockNavigate).toHaveBeenCalledWith("/my-coach");
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  test("with a step done the button continues at the first step not done", async () => {
    await open(page({ today: { state: "ready", size: "normal", sizes: ["short", "normal", "long"],
      activities: [{ ...acts()[0], done: true }, acts()[1]] } }));
    expect(byId("home-dash-start").textContent).toBe("Continue today’s coaching");
    await act(async () => { byId("home-dash-start").click(); });
    expect(sessionStorage.getItem("my_coach_at")).toBe("n1");
    expect(mockNavigate).toHaveBeenCalledWith("/my-coach");
  });

  test("the size goes to Home 3's store", async () => {
    await open(page());
    await act(async () => { byId("home-dash-size").querySelectorAll("button")[0].click(); });
    const [url, opts] = global.fetch.mock.calls[1];
    expect(url).toBe("/api/home-3/size");
    expect(JSON.parse(opts.body).size).toBe("short");
  });

  test("the folds show only what is true", async () => {
    await open(page());
    expect(byId("home-dash-week")).not.toBeNull();
    expect(byId("home-dash-next-game")).toBeNull();
    expect(byId("home-dash-watchlist")).toBeNull();
    await act(async () => { root.unmount(); });
    root = createRoot(host);
    await open(page({
      clock_advice: { headline: "Your 3+2 games go badly, mostly on the clock.", detail: "Play 5+3 instead." },
      watchlist: [{ key: "piece_safety", title: "Keeping your pieces safe", line: "It did not come up in this week's games." }],
    }));
    expect(byId("home-dash-next-game").textContent).toContain("3+2");
    expect(byId("home-dash-watchlist").textContent).toContain("Keeping your pieces safe");
  });

  test("outside the gate the page says nothing is here", async () => {
    await open({}, 404);
    expect(host.textContent).toMatch(/nothing here/);
  });
});
