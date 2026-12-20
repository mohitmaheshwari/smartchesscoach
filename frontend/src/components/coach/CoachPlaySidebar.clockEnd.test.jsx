import React, { act } from "react";
import { createRoot } from "react-dom/client";

import CoachPlaySidebar from "./CoachPlaySidebar";

// A clock position can end the game -- a mating move, or the clock running
// out. The run must keep its card and its Next button then; the postgame
// panel's "Play Again" would end the run (18 Dec run, try four, a mate).
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("framer-motion", () => {
  const made = {};
  return {
    motion: new Proxy({}, {
      get: (_t, tag) => {
        if (!made[tag]) made[tag] = ({ children, ...props }) => <div>{children}</div>;
        return made[tag];
      },
    }),
    AnimatePresence: ({ children }) => <>{children}</>,
  };
});
jest.mock("@/lib/motion", () => ({ slideInRight: {}, scaleIn: {} }), { virtual: true });
jest.mock("@/components/coach/LessonPicker", () => () => null, { virtual: true });
jest.mock("@/components/coach/EscapeSquaresQuiz", () => () => null, { virtual: true });
jest.mock("@/components/CoachPanel", () => () => null, { virtual: true });
jest.mock("@/components/shared/V5CoachingCard", () => () => null, { virtual: true });
jest.mock("@/components/shared/EvalBadge", () => () => null, { virtual: true });
jest.mock("@/components/DeepMemoryPanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/CoachTimelinePanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/ActiveCoachStrip", () => () => null, { virtual: true });
jest.mock("@/components/coach/ActiveCoachingCard", () => () => null, { virtual: true });
jest.mock("@/components/coach/ActiveRecallContainer", () => () => null, { virtual: true });
jest.mock("@/components/coach/LiveChecklist", () => () => null, { virtual: true });
jest.mock("@/components/coach/PunishmentPuzzleCard", () => () => null, { virtual: true });
jest.mock("@/components/coach/GeometryMomentCard", () => () => null, { virtual: true });
jest.mock("@/components/coach/EmotionalStateIndicator", () => () => null, { virtual: true });
jest.mock("@/components/coach/OpeningGuidePanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/SessionMomentCard", () => () => null, { virtual: true });
jest.mock("@/components/coach/SessionObjectiveCard", () => () => null, { virtual: true });
jest.mock("@/components/coach/OpeningTeachingPanel", () => ({ OpeningTeachingOffer: () => null }), { virtual: true });
jest.mock("@/components/shared/FlagMoveDialog", () => ({ FlagMoveButton: () => null, InlineFlag: () => null }), { virtual: true });
jest.mock("@/components/coach-play", () => ({ TrapAlert: () => null, MoveHistorySection: () => null, MoveFeedbackPanel: () => null, ConsequenceFeedback: () => null }), { virtual: true });
jest.mock("@/components/PostGameLesson", () => () => <div data-testid="postgame-lesson" />, { virtual: true });
jest.mock("@/components/coach/PostGameReflection", () => () => <div data-testid="postgame-reflection" />, { virtual: true });

const VERDICT = { coaching: "Safe, and in time.", verdict: "met", code: "safe_fast" };

function render(props) {
  const host = document.createElement("div");
  const root = createRoot(host);
  act(() => root.render(
    <CoachPlaySidebar
      user={{ user_id: "student-1" }}
      session={{ session_id: "clock-1", move_history: [], result: "1-0", user_color: "white" }}
      cleanUIMode
      gameOver
      gameResult="win"
      summary={{ has_data: true }}
      chatMessages={[]}
      practiceVerdict={VERDICT}
      onClockNext={() => {}}
      newGame={() => {}}
      {...props}
    />,
  ));
  return host;
}

test("a clock position that ends the game keeps its card and the run's Next", () => {
  const host = render({
    practiceObjective: { objectiveKey: "time_management", clock: true, run: [{}, {}, {}], index: 1, results: ["safe_fast", "safe_fast"] },
  });
  expect(host.querySelector('[data-testid="practice-verdict"]').textContent).toBe(VERDICT.coaching);
  expect(host.querySelector('[data-testid="clock-next"]')).not.toBeNull();
  expect(host.querySelector('[data-testid="postgame-reflection"]')).toBeNull();
});

test("an ordinary game that ends still gets the postgame panel", () => {
  const host = render({ practiceObjective: null, practiceVerdict: null });
  expect(host.querySelector('[data-testid="postgame-reflection"]')).not.toBeNull();
  expect(host.querySelector('[data-testid="practice-objective-card"]')).toBeNull();
});
