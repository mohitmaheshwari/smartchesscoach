import React, { act } from "react";
import { createRoot } from "react-dom/client";

import UnifiedCoachPanel from "./UnifiedCoachPanel";

// `mock`-prefixed: jest hoists the factory above this declaration.
const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({
  useNavigate: () => mockNavigate,
}), { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, ...props }) => <button {...props}>{children}</button>,
}), { virtual: true });

// React 18+ wants this set before act() is used outside a testing library.
global.IS_REACT_ACT_ENVIRONMENT = true;

const WAITING = "I’m checking what changed in your thinking";
const WAITING_LOSS = "I’m checking the moment that will help most next time";
const NOTHING_YET = "I could not put a takeaway together for this game";

// What resigning hands the page: coach_play.coach_game_session
// ._generate_session_summary. Move counts and timings -- no story, no
// verdict, no coach_summary.
const RESIGN_SUMMARY = {
  session_id: "s1",
  result: "loss",
  termination_reason: "resigned",
  total_moves: 34,
  player_moves: 17,
  coach_moves: 17,
  avg_time_per_move: 4.2,
  duration_seconds: 311,
  user_color: "white",
  interventions_count: 0,
  behavior_events_count: 0,
  cpr_change: null,
};

function render(props) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  act(() => {
    root.render(
      <UnifiedCoachPanel
        gameOver
        gameResult="loss"
        onNewGame={jest.fn()}
        onPostgameAction={jest.fn()}
        {...props}
      />
    );
  });
  return {
    text: host.textContent,
    cleanup: () => act(() => root.unmount()),
  };
}

describe("the end screen never promises work that is not happening", () => {
  test("while the story is being fetched, it says so", () => {
    const { text, cleanup } = render({
      summary: RESIGN_SUMMARY,
      summaryLoading: true,
    });
    expect(text).toContain(WAITING_LOSS);
    cleanup();
  });

  test("a won game being fetched says the won-game line", () => {
    const { text, cleanup } = render({
      gameResult: "win",
      summary: null,
      summaryLoading: true,
    });
    expect(text).toContain(WAITING);
    cleanup();
  });

  test("a resigned game with no story left does NOT claim to be checking", () => {
    // This is the tester's screen: resign writes a thin summary, so before the
    // fix the panel showed "I'm checking..." with nothing checking, for as
    // long as he was willing to watch it (report, games 73a29558, 5ab467f2).
    const { text, cleanup } = render({
      summary: RESIGN_SUMMARY,
      summaryLoading: false,
    });
    expect(text).not.toContain(WAITING);
    expect(text).not.toContain(WAITING_LOSS);
    expect(text).toContain(NOTHING_YET);
    cleanup();
  });

  test("the real story always wins, fetching or not", () => {
    const story = "We found 2 clear moments where today's focus mattered.";
    for (const summaryLoading of [true, false]) {
      const { text, cleanup } = render({
        summary: { ...RESIGN_SUMMARY, unified_summary: { story } },
        summaryLoading,
      });
      expect(text).toContain(story);
      expect(text).not.toContain(WAITING);
      expect(text).not.toContain(NOTHING_YET);
      cleanup();
    }
  });

  test("an older session's coach_summary is still a takeaway", () => {
    const { text, cleanup } = render({
      summary: { ...RESIGN_SUMMARY, coach_summary: "Good game! You played 17 moves." },
      summaryLoading: false,
    });
    expect(text).toContain("Good game!");
    expect(text).not.toContain(NOTHING_YET);
    cleanup();
  });
});
