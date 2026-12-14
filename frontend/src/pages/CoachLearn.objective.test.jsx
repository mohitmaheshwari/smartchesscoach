/**
 * Learn must name the objective Home names, and must not drill a different one.
 *
 * Measured against production 2026-12-09: over the 36 students on the current
 * schema, the player file's own `habit` and the objective Home resolves through
 * services.coaching_objective named DIFFERENT things for 34 of them -- 10 of
 * those the king_attack/king_safety pair. This page used to render the habit
 * under the heading "the habit you're training", so the same student was told
 * two different things to work on depending which page he opened.
 *
 * The sharper half of the bug is the button: "Practise it" linked to
 * habit.practice_key, so a student taught king_safety was sent to drill
 * king_attack. These tests hold that shut.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import CoachLearn from "./CoachLearn";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: new Proxy({}, { get: (_t, k) => k }),
  track: jest.fn(),
}), { virtual: true });
jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
  Link: ({ to, children, ...rest }) => <a href={to} {...rest}>{children}</a>,
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("lucide-react", () => new Proxy({}, { get: () => () => <span /> }), { virtual: true });
jest.mock("framer-motion", () => ({
  motion: new Proxy({}, { get: () => ({ children, ...p }) => <div {...p}>{children}</div> }),
}), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/coachfile/CoachFileBlocks", () => ({
  HabitMoments: () => <div data-testid="habit-moments" />,
  OpeningHabit: () => <div />,
  PlayPositions: () => <div />,
  TrapCard: () => <div />,
  WatchFor: () => <div data-testid="watch-for" />,
  allTraps: () => [],
}), { virtual: true });

let mockFile = null;
jest.mock("@/lib/coachFile", () => ({ useCoachFile: () => mockFile }), { virtual: true });

const HABIT = {
  kind: "king_attack",
  label: "Not answering an attack on the king",
  practice_key: "king_attack",
  moments: [{ game_id: "g1" }],
};

function file(over = {}) {
  return {
    enabled: true,
    state: "ready",
    no_games: false,
    notation: true,
    openings: [],
    habit: HABIT,
    ...over,
  };
}

let container;
let root;

function render(f) {
  mockFile = f;
  container = document.createElement("div");
  document.body.appendChild(container);
  act(() => {
    root = createRoot(container);
    root.render(<CoachLearn user={{ user_id: "u1" }} />);
  });
  return container;
}

afterEach(() => {
  act(() => root?.unmount());
  container?.remove();
  mockFile = null;
});

const text = () => container.textContent;
const find = (id) => container.querySelector(`[data-testid="${id}"]`);

const objective = (over = {}) => ({
  topic_key: "king_safety",
  title: "Answering threats to your king",
  what_to_do: "Before your own plan, check for a check or a capture.",
  chosen_from: "focus",
  examples_match: false,
  practice: { href: "/training/theme/king_safety", label: "Practise this" },
  ...over,
});

describe("Learn names one objective", () => {
  test("the heading is the objective Home resolved, not the file's habit", () => {
    render(file({ objective: objective() }));
    expect(find("coach-learn-habit").querySelector("h2").textContent)
      .toBe("Answering threats to your king");
    expect(text()).not.toContain("Not answering an attack on the king");
  });

  test("the instruction behind it is shown", () => {
    render(file({ objective: objective() }));
    expect(find("coach-learn-instruction").textContent).toContain("check for a check or a capture");
  });

  test("a habit about something else shows no examples but keeps the practice", () => {
    render(file({ objective: objective() }));
    expect(find("habit-moments")).toBeNull();
    expect(find("watch-for")).toBeNull();
    expect(find("coach-learn-practise").getAttribute("href")).toBe("/training/theme/king_safety");
  });

  test("practice points where the server says, NEVER at the file's habit", () => {
    render(file({ objective: objective({
      practice: { href: "/training/find/pin", label: "Practise pins" },
    }) }));
    expect(find("coach-learn-practise").getAttribute("href")).toBe("/training/find/pin");
    expect(find("coach-learn-practise").textContent).toContain("Practise pins");
  });

  test("when the habit is the objective, its examples show", () => {
    render(file({ objective: objective({ examples_match: true }) }));
    expect(find("habit-moments")).not.toBeNull();
    expect(find("watch-for")).not.toBeNull();
  });

  test("a habit with no moments shows no empty 'where it happened' heading", () => {
    render(file({ habit: { ...HABIT, moments: [] }, objective: objective({ examples_match: true }) }));
    expect(text()).not.toContain("Where it happened");
  });

  test("an objective with no practice offers a game, not a dead drill", () => {
    render(file({ objective: objective({
      topic_key: "time_management", title: "Giving the hard moves more time", practice: null,
    }) }));
    expect(find("coach-learn-practise")).toBeNull();
    expect(find("coach-learn-play-game").getAttribute("href")).toBe("/play-with-coach");
    expect(find("coach-learn-no-examples").textContent)
      .toBe("Your coach set this from your recent games.");
    // Hundreds of games may already be read: never say they are still being read.
    expect(text()).not.toMatch(/more of your games are read/);
  });

  test("no opening file means no opening section, not a line about its absence", () => {
    /* 54 of 83 students have no opening habit, some with hundreds of games
       read. They used to meet "No opening habit stands out in your games
       yet" under a heading promising an opening file; Mohit banned that
       sentence (brief, 10 Dec). The page shows what it does have. */
    render(file({ openings: [] }));
    expect(find("coach-learn-openings")).toBeNull();
    expect(text()).not.toMatch(/stands out/);
    expect(text()).toContain("Not answering an attack on the king");
  });

  test("an opening file the coach does have is still shown", () => {
    render(file({ openings: [{ side: "white", line: "Italian", idea: "d3" }] }));
    expect(find("coach-learn-openings")).not.toBeNull();
  });

  test("with no objective at all the page still shows the habit it has", () => {
    render(file({ objective: null }));
    expect(text()).toContain("Not answering an attack on the king");
    expect(find("habit-moments")).not.toBeNull();
  });
});

describe("Learn when the coach has read nothing", () => {
  test("no_games shows the empty state, not empty sections", () => {
    render(file({ no_games: true, habit: null, objective: null }));
    expect(find("coach-learn-empty")).not.toBeNull();
    expect(find("coach-learn-openings")).toBeNull();
    expect(find("coach-learn-habit")).toBeNull();
  });

  test("the empty state offers both ways to start", () => {
    render(file({ no_games: true, habit: null, objective: null }));
    expect(find("coach-learn-empty-import").getAttribute("href")).toBe("/import");
    expect(find("coach-learn-empty-play").getAttribute("href")).toBe("/play-with-coach");
  });

  test("games in but not read yet: he is not told to import them", () => {
    render(file({ no_games: true, games_waiting: true, habit: null, objective: null }));
    expect(find("coach-learn-empty-import")).toBeNull();
    expect(find("coach-learn-empty").textContent).toContain("waiting to be read");
  });

  test("it carries no numbers", () => {
    render(file({ no_games: true, habit: null, objective: null }));
    expect(find("coach-learn-empty").textContent).not.toMatch(/\d/);
  });

  test("a file with games read does not show the empty state", () => {
    render(file({ objective: objective() }));
    expect(find("coach-learn-empty")).toBeNull();
    expect(find("coach-learn-habit")).not.toBeNull();
  });
});

describe("Learn's library", () => {
  test("links to the classes on how the pieces move, for everyone", () => {
    render(null);
    const link = find("coach-learn-library-learn-the-moves");
    expect(link.getAttribute("href")).toBe("/learn-the-moves");
    expect(link.textContent).toContain("How the pieces move");
  });
});
