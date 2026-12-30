/**
 * The two clocks on the board actually move, and only one at a time.
 *
 * Before this they both sat at the starting time for a whole game: the
 * student's was lowered only inside a function nothing calls, and the
 * coach's was lowered nowhere at all. Same harness as
 * CoachPlayBoard.clockEval.test.jsx.
 *
 * The clock must NEVER end the game here either -- losing on time waits on
 * the rule for games a student walks away from.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import CoachPlayBoard from "./CoachPlayBoard";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
jest.mock("@/components/LichessBoard", () => {
  const ReactModule = require("react");
  return ReactModule.forwardRef(() => <div data-testid="board" />);
}, { virtual: true });
jest.mock("framer-motion", () => {
  const made = {};
  return {
    motion: new Proxy({}, {
      get: (_t, tag) => {
        if (!made[tag]) made[tag] = ({ children }) => <div>{children}</div>;
        return made[tag];
      },
    }),
    AnimatePresence: ({ children }) => <>{children}</>,
  };
});
jest.mock("@/lib/motion", () => ({ MOTION_TIMING: {} }), { virtual: true });
jest.mock("@/lib/chessSounds", () => ({ playSound: () => {} }), { virtual: true });
jest.mock("@/components/BoardSoundToggle", () => ({
  useBoardMuted: () => [false, () => {}],
  useMuteButtonShown: () => false,
}), { virtual: true });
jest.mock("@/components/coach/ResignConfirm", () => () => null, { virtual: true });
jest.mock("@/components/coach/PreMoveChecklist", () => () => null, { virtual: true });
jest.mock("@/components/openings/OpeningCorrectionDialog", () => ({ OpeningCorrectionDialog: () => null }), { virtual: true });
jest.mock("@/components/coach-play", () => ({
  EvalBar: () => <div data-testid="eval-bar-inner" />,
  PositionCoachingPanel: () => null,
}), { virtual: true });

const T0 = Date.parse("2026-12-30T12:00:00.000Z");

const session = (over = {}) => ({
  session_id: "s-1",
  move_history: [],
  user_time_remaining: 300,
  coach_time_remaining: 280,
  clock_anchored_at: new Date(T0).toISOString(),
  server_now: new Date(T0).toISOString(),
  clock_ticking_for: "player",
  ...over,
});

function render(props) {
  const host = document.createElement("div");
  const root = createRoot(host);
  act(() => root.render(
    <CoachPlayBoard
      user={{ user_id: "student-1" }}
      session={session()}
      currentFen="8/8/8/8/8/8/4K3/6k1 w - - 0 1"
      boardOrientation="white"
      isPlayerTurn
      gameOver={false}
      evaluation={{ score: 0, mate_in: null }}
      selectedColor="white"
      gameMode="coach"
      coachArrows={[]}
      developedPieces={[]}
      playerWeaknesses={[]}
      {...props}
    />,
  ));
  return { host, done: () => act(() => root.unmount()) };
}

const text = (host, id) => host.querySelector(`[data-testid="${id}"]`)?.textContent?.trim();
const ticks = (host, id) => host.querySelector(`[data-testid="${id}"]`)?.getAttribute("data-ticking");

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(T0);
});
afterEach(() => {
  jest.runOnlyPendingTimers();
  jest.useRealTimers();
});

test("both clocks are drawn from the server's numbers, not from 15:00", () => {
  const { host, done } = render();
  expect(text(host, "player-clock")).toBe("5:00");
  expect(text(host, "coach-clock")).toBe("4:40");
  done();
});

test("the student's clock counts down on the student's turn", () => {
  const { host, done } = render();
  act(() => { jest.advanceTimersByTime(11_000); });
  expect(text(host, "player-clock")).toBe("4:49");
  done();
});

test("the coach thinking never costs the student a second", () => {
  // The reason the handoff uses one timestamp for both sides.
  const { host, done } = render({ session: session({ clock_ticking_for: "coach" }) });
  act(() => { jest.advanceTimersByTime(11_000); });
  expect(text(host, "player-clock")).toBe("5:00");
  expect(text(host, "coach-clock")).toBe("4:29");
  done();
});

test("only the side to move is marked as running", () => {
  const { host, done } = render();
  expect(ticks(host, "player-clock")).toBe("yes");
  expect(ticks(host, "coach-clock")).toBe("no");
  done();
});

test("a finished game stops both clocks on screen", () => {
  const { host, done } = render({
    gameOver: true,
    session: session({ clock_ticking_for: null }),
  });
  act(() => { jest.advanceTimersByTime(30_000); });
  expect(text(host, "player-clock")).toBe("5:00");
  expect(text(host, "coach-clock")).toBe("4:40");
  expect(ticks(host, "player-clock")).toBe("no");
  done();
});

test("a clock that runs out shows 0:00 and the board is still playable", () => {
  // Flag-fall is HELD. Reaching zero is not an ending.
  const { host, done } = render({ session: session({ user_time_remaining: 4 }) });
  act(() => { jest.advanceTimersByTime(30_000); });
  expect(text(host, "player-clock")).toBe("0:00");
  expect(host.querySelector('[data-testid="board"]')).not.toBeNull();
  done();
});

test("clock practice keeps its own clock and is not charged twice", () => {
  // Its badge runs off when the position went up, not off a move. Reading
  // the server's clock here as well would take the time off twice.
  const { host, done } = render({
    clockPractice: true,
    clockRunningSince: T0,
    session: session({ user_time_remaining: 60 }),
  });
  act(() => { jest.advanceTimersByTime(10_000); });
  expect(text(host, "player-clock")).toBe("0:50");
  expect(ticks(host, "player-clock")).toBe("no");
  done();
});
