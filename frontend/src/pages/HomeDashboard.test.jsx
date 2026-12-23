/** The Home dashboard (Mohit's mockup, 22 Dec): the coach's reading on top
 *  with one button, today's rows open My Coach at that step, the focus,
 *  what changed since last time (only verdicts that passed), Ask, Watch and
 *  Play, and the plan folded. */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/Home/CoachPlanCard", () => () => <div data-testid="plan" />, { virtual: true });
jest.mock("@/components/Home/AskYourCoach", () => () => <div data-testid="ask" />, { virtual: true });
jest.mock("@/components/review/WatchWithCoach", () => ({
  WatchOverlay: ({ gameId }) => <div data-testid="overlay">{gameId}</div>,
}), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
// The board: a button that plays the move the test names.
let mockBoardMove = { from: "e4", to: "f3", san: "Bxf3+" };
jest.mock("@/components/LichessBoard", () => (props) => (
  <button type="button" data-testid="board" data-interactive={String(Boolean(props.interactive))}
    onClick={() => props.onMove && props.onMove(mockBoardMove)} />
), { virtual: true });
const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({
  Link: ({ children, to, ...rest }) => <a href={to} {...rest}>{children}</a>,
  useNavigate: () => mockNavigate,
}), { virtual: true });

import HomeDashboard, { ReadingTalk, dayOf, dayState, gameToWatch, playUrl, stepsOf } from "./HomeDashboard";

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
  coach: null,
  ...extra,
});
const READY = { game_id: "g2", state: "ready", stops: 3, opponent: "rival", played_at: "2026.12.14", user_color: "white" };

test("steps run in My Coach's order and the day says start, continue or done", () => {
  expect(stepsOf({ activities: [{ id: "a", lead: false }, { id: "b", lead: true }] }).map((s) => s.id)).toEqual(["b", "a"]);
  expect(dayState([{ done: false }, { done: false }])).toBe("start");
  expect(dayState([{ done: true }, { done: false }])).toBe("continue");
  expect(dayState([{ done: true }])).toBe("done");
});

test("the game offered is the newest one ready, with something to stop at", () => {
  expect(gameToWatch([{ game_id: "g1", state: "preparing" }, { game_id: "g0", state: "no_moment" }, READY])).toBe(READY);
  expect(gameToWatch([{ ...READY, old_rules: true }])).toBeNull();
  expect(gameToWatch([{ ...READY, stops: 0 }])).toBeNull();
  expect(dayOf("2026.12.14")).toBe("14 Dec");
  expect(dayOf("not a date")).toBe("");
});

test("Play opens today's Apply game when there is one, else the coach", () => {
  const apply = { slot: "play", url: "/play-with-coach-2?lesson=fork&apply=play%3Acoach", done: false };
  expect(playUrl([acts()[0], apply])).toBe(apply.url);
  expect(playUrl([{ ...apply, done: true }])).toBe("/play-with-coach-2");
  expect(playUrl([{ slot: "play", url: "/lab/trap", done: false }])).toBe("/play-with-coach-2");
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

  const open = async (body, status = 200, games = []) => {
    global.fetch = jest.fn((url) => {
      if (String(url).includes("/coach/watch/games")) {
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ games }) });
      }
      return Promise.resolve({ ok: status === 200, status, json: () => Promise.resolve(body) });
    });
    await act(async () => { root.render(<HomeDashboard user={{ name: "Asha Rao" }} />); });
    await act(async () => { await Promise.resolve(); });
  };
  const byId = (id) => host.querySelector(`[data-testid="${id}"]`);
  const urls = () => global.fetch.mock.calls.map((c) => String(c[0]));

  test("it reads /home-dashboard and shows greeting, rating, goal and the rows", async () => {
    await open(page());
    expect(urls()[0]).toMatch(/^\/api\/home-dashboard\?tz=/);
    expect(host.textContent).toMatch(/, Asha/);
    expect(byId("home-dash-rating").textContent).toContain("1491");
    expect(byId("home-dash-rating").textContent).toContain("1600");
    expect(byId("home-dash-to-go").textContent).toBe("109 to go");
    expect(byId("home-dash-fix")).not.toBeNull();
    expect(byId("home-dash-start").textContent).toBe("Start today’s session");
    expect(byId("ask")).not.toBeNull();
    // No talk on this page, ever; and the internal slot names are not shown.
    expect(byId("talk")).toBeNull();
    expect(byId("home-dash-today").textContent).not.toMatch(/\bFix\b|\bNew\b/);
  });

  test("one primary button on the page", async () => {
    await open(page(), 200, [READY]);
    expect(host.querySelectorAll(".bg-primary.text-primary-foreground.shadow-e1").length).toBe(1);
  });

  test("a row opens My Coach at that step; nothing is ticked here", async () => {
    await open(page());
    await act(async () => { byId("home-dash-new").click(); });
    expect(sessionStorage.getItem("my_coach_at")).toBe("n1");
    expect(mockNavigate).toHaveBeenCalledWith("/my-coach");
    expect(urls().some((u) => u.includes("tick"))).toBe(false);
  });

  test("with a step done the button continues at the first step not done", async () => {
    await open(page({ today: { state: "ready", size: "normal", sizes: ["short", "normal", "long"],
      activities: [{ ...acts()[0], done: true }, acts()[1]] } }));
    expect(byId("home-dash-start").textContent).toBe("Continue today’s session");
    await act(async () => { byId("home-dash-start").click(); });
    expect(sessionStorage.getItem("my_coach_at")).toBe("n1");
    expect(mockNavigate).toHaveBeenCalledWith("/my-coach");
  });

  test("the size goes to Home 3's store", async () => {
    await open(page());
    await act(async () => { byId("home-dash-size").querySelectorAll("button")[0].click(); });
    const call = global.fetch.mock.calls.find((c) => String(c[0]) === "/api/home-3/size");
    expect(JSON.parse(call[1].body).size).toBe("short");
  });

  test("the coach's reading and the focus come from the server's one answer", async () => {
    await open(page({ coach: {
      headline: "Let’s work on keeping your pieces safe.",
      body: "You said you saw it, but it went wrong after that. So the practice changes: work out the line before you move.",
      focus: { title: "Keeping your pieces safe", status: "Working on it", line: "Going better in your games this week." },
    } }));
    expect(byId("home-dash-headline").textContent).toBe("Let’s work on keeping your pieces safe.");
    expect(byId("home-dash-body").textContent).toMatch(/^You said you saw it/);
    expect(byId("home-dash-focus-title").textContent).toBe("Keeping your pieces safe");
    expect(byId("home-dash-focus").textContent).toContain("Working on it");
    expect(byId("home-dash-focus-line").textContent).toBe("Going better in your games this week.");
    // The strip's second source is not on this page.
    expect(host.textContent).not.toContain("leaving a piece where it can be taken");
    expect(byId("home-dash-next-game").textContent).toContain("In your next game, remember our focus: keeping your pieces safe.");
  });

  test("without a reading there is no focus card and no made-up words", async () => {
    await open(page());
    expect(byId("home-dash-focus")).toBeNull();
    expect(byId("home-dash-body")).toBeNull();
    expect(byId("home-dash-headline").textContent).toBe("Today’s coaching is ready.");
  });

  test("since we last met: the since line, and only verdicts that passed", async () => {
    await open(page({ watchlist: [
      { key: "piece_safety", title: "Keeping your pieces safe", line: "Going better in your games this week.", shows: "applied" },
      { key: "missed_tactic", title: "Spotting what you can win", line: "Kept in some of this week's games, missed in others.", shows: null },
    ] }));
    expect(byId("home-dash-since").textContent).toContain("two games since we last spoke");
    const items = host.querySelectorAll('[data-testid="home-dash-since-item"]');
    expect(items.length).toBe(1);
    expect(items[0].textContent).toContain("Keeping your pieces safe");
    // The full watchlist stays in the folded plan.
    expect(byId("home-dash-watchlist").textContent).toContain("Spotting what you can win");
  });

  test("with a focus, since sits in its card and does not repeat the focus's own line", async () => {
    await open(page({
      coach: { headline: "Let’s work on keeping your pieces safe.", body: null,
               focus: { title: "Keeping your pieces safe", status: "Working on it", line: "Going better in your games this week." } },
      watchlist: [
        { key: "piece_safety", title: "Keeping your pieces safe", line: "Going better in your games this week.", shows: "applied" },
        { key: "king_safety", title: "Answering threats to your king", line: "Going better in your games this week.", shows: "applied" },
      ],
    }));
    expect(byId("home-dash-focus").contains(byId("home-dash-since"))).toBe(true);
    expect(byId("home-dash-coach").querySelector('[data-testid="home-dash-since"]')).toBeNull();
    const items = host.querySelectorAll('[data-testid="home-dash-since-item"]');
    expect([...items].map((i) => i.textContent)).toEqual(["Answering threats to your king. Going better in your games this week."]);
  });

  test("watch: a ready game opens the coach's playback here", async () => {
    await open(page(), 200, [{ game_id: "g1", state: "preparing" }, READY]);
    expect(byId("home-dash-watch-game").textContent).toBe("Your game against rival, 14 Dec.");
    await act(async () => { byId("home-dash-watch-open").click(); });
    await act(async () => { await Promise.resolve(); });
    expect(document.body.querySelector('[data-testid="overlay"]')?.textContent).toBe("g2");
  });

  test("watch: no games, no card; none ready, a way to choose one", async () => {
    await open(page(), 200, []);
    expect(byId("home-dash-watch")).toBeNull();
    await act(async () => { root.unmount(); });
    root = createRoot(host);
    await open(page(), 200, [{ game_id: "g1", state: "not_started" }]);
    expect(byId("home-dash-watch-open")).toBeNull();
    expect(byId("home-dash-watch").textContent).toContain("Choose a game");
  });

  test("before your next game: the clock advice when there is one, and Play", async () => {
    await open(page({
      clock_advice: { headline: "Your 3+2 games go badly, mostly on the clock.", detail: "Play 5+3 instead." },
    }));
    expect(byId("home-dash-next-game").textContent).toContain("3+2");
    expect(byId("home-dash-play").getAttribute("href")).toBe("/play-with-coach-2");
  });

  test("the plan is folded and opens from its link", async () => {
    await open(page());
    expect(byId("home-dash-week").open).toBe(false);
    await act(async () => { byId("home-dash-plan-link").click(); });
    expect(byId("home-dash-week").open).toBe(true);
  });

  test("outside the gate the page says nothing is here", async () => {
    await open({}, 404);
    expect(host.textContent).toMatch(/nothing here/);
  });
});


describe("the coach's reading of his games", () => {
  let host;
  let root;
  const READING = {
    fen: "5k2/p1p2ppp/8/4P3/2P1bP2/P3PN2/r6P/5R1K b - - 7 29", orientation: "black",
    note: "You are Black; White has just moved the knight to f3.",
    question: "Which move would you choose here?", letter: "I have read ten of your games.",
  };
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
    mockBoardMove = { from: "e4", to: "f3", san: "Bxf3+" };
  });
  afterEach(() => { act(() => root.unmount()); host.remove(); });
  const byId = (id) => host.querySelector(`[data-testid="${id}"]`);
  const answers = (...replies) => {
    global.fetch = jest.fn(() => Promise.resolve(
      { ok: true, status: 200, json: () => Promise.resolve(replies.shift()) }));
  };
  const play = async () => {
    await act(async () => { byId("board").click(); });
    await act(async () => { await Promise.resolve(); });
  };

  test("the board, the line under it, the question and the letter, from the page", async () => {
    await act(async () => { root.render(<ReadingTalk reading={READING} />); });
    expect(byId("home-dash-reading-note").textContent).toBe(READING.note);
    expect(byId("home-dash-reading-question").textContent).toBe(READING.question);
    expect(byId("home-dash-letter").textContent).toContain("Read my letter");
    expect(byId("board").dataset.interactive).toBe("true");
  });

  test("a wrong move gets the hint and one more try, then the better move and the takeaway", async () => {
    answers({ good: false, done: false, say: "Follow the reply first." },
            { good: false, done: true, say: "Follow the reply first.", best_san: "Ke7",
              takeaway: "What question will this minute answer?" });
    await act(async () => { root.render(<ReadingTalk reading={READING} />); });
    await play();
    const first = JSON.parse(global.fetch.mock.calls[0][1].body);
    expect(String(global.fetch.mock.calls[0][0])).toBe("/api/home-dashboard/reading/answer");
    expect(first).toEqual({ san: "Bxf3+", attempt: 1 });
    expect(byId("home-dash-reading-reply").textContent).toContain("Have one more try.");
    expect(byId("home-dash-reading-best")).toBeNull();
    await play();
    expect(JSON.parse(global.fetch.mock.calls[1][1].body).attempt).toBe(2);
    expect(byId("home-dash-reading-best").textContent).toContain("Ke7");
    expect(byId("home-dash-reading-takeaway").textContent).toContain("What question will this minute answer?");
    expect(byId("board").dataset.interactive).toBe("false");
  });

  test("a good move first time ends it with no better move shown", async () => {
    answers({ good: true, done: true, say: "Good.", takeaway: "Carry this." });
    await act(async () => { root.render(<ReadingTalk reading={READING} />); });
    await play();
    expect(byId("home-dash-reading-best")).toBeNull();
    expect(byId("home-dash-reading-takeaway").textContent).toContain("Carry this.");
  });

  test("a failed call says so and lets him try again", async () => {
    global.fetch = jest.fn(() => Promise.resolve({ ok: false, status: 504, json: () => Promise.resolve({}) }));
    await act(async () => { root.render(<ReadingTalk reading={READING} />); });
    await play();
    expect(byId("home-dash-reading-failed")).not.toBeNull();
    expect(byId("board").dataset.interactive).toBe("true");
  });
});


describe("a habit lesson", () => {
  let host;
  let root;
  const HABIT = {
    lesson: "habit", ask: "Before you move: what is the one question your thinking here must answer?",
    fen: "5k2/p1p2ppp/8/4P3/2P1bP2/P3PN2/r6P/5R1K b - - 7 29", orientation: "black",
    note: "You are Black.", question: "Which move would you choose here?", letter: null,
  };
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
    mockBoardMove = { from: "e4", to: "f3", san: "Bxf3+" };
  });
  afterEach(() => { act(() => root.unmount()); host.remove(); });
  const byId = (id) => host.querySelector(`[data-testid="${id}"]`);

  test("his question comes first; the board waits for it, and the move carries it", async () => {
    global.fetch = jest.fn(() => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(
      { good: true, done: true, lesson: "habit", say: "That move is safe here.",
        your_question: "What does their knight do?", takeaway: "Carry this." }) }));
    await act(async () => { root.render(<ReadingTalk reading={HABIT} />); });
    expect(byId("board").dataset.interactive).toBe("false");
    expect(byId("home-dash-reading-ask").textContent).toContain(HABIT.ask);
    const input = host.querySelector("#reading-question");
    const setValue = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    await act(async () => {
      setValue.call(input, "What does their knight do?");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => { host.querySelector("#reading-question").form.requestSubmit(); });
    expect(byId("home-dash-reading-yours").textContent).toContain("What does their knight do?");
    expect(byId("board").dataset.interactive).toBe("true");
    await act(async () => { byId("board").click(); });
    await act(async () => { await Promise.resolve(); });
    expect(JSON.parse(global.fetch.mock.calls[0][1].body))
      .toEqual({ san: "Bxf3+", attempt: 1, question: "What does their knight do?" });
    expect(byId("home-dash-reading-reply").textContent).toContain("That move is safe here.");
    expect(byId("home-dash-reading-takeaway").textContent).toContain("Carry this.");
  });

  test("I am not sure is an answer too", async () => {
    await act(async () => { root.render(<ReadingTalk reading={HABIT} />); });
    const notSure = [...host.querySelectorAll("button")].find((b) => b.textContent === "I am not sure");
    await act(async () => { notSure.click(); });
    expect(byId("board").dataset.interactive).toBe("true");
  });
});
