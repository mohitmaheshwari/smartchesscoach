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

describe("Learn names one objective", () => {
  test("the heading is the objective Home resolved, not the file's habit", () => {
    render(file({
      objective: {
        topic_key: "king_safety",
        habit_label: "Answering threats to your king",
        what_to_do: "Before your own plan, check for a check or a capture.",
        chosen_from: "focus",
      },
    }));
    expect(text()).toContain("Answering threats to your king");
    expect(text()).not.toContain("Not answering an attack on the king");
  });

  test("the instruction behind it is shown", () => {
    render(file({
      objective: {
        topic_key: "king_safety",
        habit_label: "Answering threats to your king",
        what_to_do: "Before your own plan, check for a check or a capture.",
      },
    }));
    expect(find("coach-learn-instruction").textContent)
      .toContain("check for a check or a capture");
  });

  test("a disagreeing objective hides the examples but KEEPS the practice", () => {
    render(file({
      objective: {
        topic_key: "king_safety",
        habit_label: "Answering threats to your king",
        practice_key: "king_safety",
      },
    }));
    // the file's examples are about king_attack, so they are not examples of
    // what the heading names
    expect(find("habit-moments")).toBeNull();
    // ...but the student still has something to do about it
    expect(find("coach-learn-practise").getAttribute("href"))
      .toBe("/training/pattern/king_safety");
  });

  test("the practise link points at the objective, NEVER at the file's habit", () => {
    render(file({
      objective: {
        topic_key: "piece_safety",
        habit_label: "Keeping your pieces safe",
        practice_key: "piece_safety",
      },
    }));
    const href = find("coach-learn-practise").getAttribute("href");
    expect(href).toBe("/training/pattern/piece_safety");
    expect(href).not.toContain("king_attack");
  });

  test("when they agree, the examples come back too", () => {
    render(file({
      objective: {
        topic_key: "king_attack",
        habit_label: "Not answering an attack on the king",
        practice_key: "king_attack",
      },
    }));
    expect(find("habit-moments")).not.toBeNull();
    expect(find("watch-for")).not.toBeNull();
    expect(find("coach-learn-practise").getAttribute("href"))
      .toBe("/training/pattern/king_attack");
  });

  test("an objective with no practice shows no button and promises nothing", () => {
    render(file({
      objective: {
        topic_key: "time_management",
        habit_label: "Giving the hard moves more time",
        practice_key: null,
      },
    }));
    expect(find("coach-learn-practise")).toBeNull();
    expect(find("coach-learn-no-examples").textContent)
      .toBe("Your coach set this from your recent games.");
  });

  test("it never claims the examples are still being read", () => {
    render(file({
      objective: { topic_key: "time_management", habit_label: "Giving the hard moves more time" },
    }));
    // A student with hundreds of analysed games must not be told his games
    // are still being read. That sentence was here and was false for him.
    expect(container.textContent).not.toMatch(/more of your games are read/);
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

  test("it carries no numbers", () => {
    render(file({ no_games: true, habit: null, objective: null }));
    expect(find("coach-learn-empty").textContent).not.toMatch(/\d/);
  });

  test("a file with games read does not show the empty state", () => {
    render(file({ objective: { topic_key: "king_attack", habit_label: HABIT.label } }));
    expect(find("coach-learn-empty")).toBeNull();
    expect(find("coach-learn-habit")).not.toBeNull();
  });
});
