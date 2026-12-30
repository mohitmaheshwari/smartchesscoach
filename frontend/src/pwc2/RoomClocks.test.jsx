/**
 * The clocks on the new Play with Coach page (the unified room bars).
 *
 * Mohit asked for these on 30 Dec. Until then the unified bars showed
 * "Coach" and "You" with no clock at all -- not frozen, absent -- so the
 * server's time was correct and invisible.
 *
 * Reaching 0:00 is NOT an ending here either. Flag-fall waits on the rule
 * for games a student walks away from.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import CoachPlayBoard from "./CoachPlayBoard";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
jest.mock("./LichessBoard", () => {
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
  experience_version: "unified_v1",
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
      unifiedExperience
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

const el = (host, id) => host.querySelector(`[data-testid="${id}"]`);
const text = (host, id) => el(host, id)?.textContent?.trim();

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(T0);
});
afterEach(() => {
  jest.runOnlyPendingTimers();
  jest.useRealTimers();
});

test("the new page shows a clock beside Coach and beside You", () => {
  const { host, done } = render();
  expect(text(host, "room-coach-clock")).toBe("4:40");
  expect(text(host, "room-student-clock")).toBe("5:00");
  done();
});

test("they use the room's own clock element, like the room against a person", () => {
  const { host, done } = render();
  for (const id of ["room-coach-clock", "room-student-clock"]) {
    expect(el(host, id).className).toContain("pwc-room-clock");
  }
  done();
});

test("the student's clock counts down on the student's turn", () => {
  const { host, done } = render();
  act(() => { jest.advanceTimersByTime(11_000); });
  expect(text(host, "room-student-clock")).toBe("4:49");
  expect(text(host, "room-coach-clock")).toBe("4:40");
  done();
});

test("the coach thinking never costs the student a second", () => {
  const { host, done } = render({
    isPlayerTurn: false,
    session: session({ clock_ticking_for: "coach" }),
  });
  act(() => { jest.advanceTimersByTime(11_000); });
  expect(text(host, "room-coach-clock")).toBe("4:29");
  expect(text(host, "room-student-clock")).toBe("5:00");
  done();
});

test("only the side to move is marked as running", () => {
  const { host, done } = render();
  expect(el(host, "room-student-clock").getAttribute("data-ticking")).toBe("yes");
  expect(el(host, "room-coach-clock").getAttribute("data-ticking")).toBe("no");
  done();
});

test("a finished game stops both clocks", () => {
  const { host, done } = render({
    gameOver: true,
    session: session({ clock_ticking_for: null }),
  });
  act(() => { jest.advanceTimersByTime(30_000); });
  expect(text(host, "room-student-clock")).toBe("5:00");
  expect(text(host, "room-coach-clock")).toBe("4:40");
  done();
});

test("under thirty seconds the clock is marked low, as the other room marks it", () => {
  const { host, done } = render({ session: session({ user_time_remaining: 25 }) });
  expect(el(host, "room-student-clock").getAttribute("data-low")).toBe("true");
  expect(el(host, "room-coach-clock").getAttribute("data-low")).toBe("false");
  done();
});

test("0:00 is not an ending: the board is still there and nothing says game over", () => {
  // Flag-fall is HELD until Mohit gives the rule for abandoned games.
  const { host, done } = render({ session: session({ user_time_remaining: 0 }) });
  act(() => { jest.advanceTimersByTime(30_000); });
  expect(text(host, "room-student-clock")).toBe("0:00");
  expect(el(host, "board")).not.toBeNull();
  expect(host.textContent).not.toMatch(/lost on time|flag|out of time/i);
  done();
});

test("a student who returns after being away sees the time already gone", () => {
  // The whole 0:00-on-return case: the server anchored two hours back, so
  // the page draws the gap the moment it loads, not after a tick.
  const { host, done } = render({
    session: session({
      user_time_remaining: 0,
      clock_anchored_at: new Date(T0 - 7_200_000).toISOString(),
    }),
  });
  expect(text(host, "room-student-clock")).toBe("0:00");
  done();
});

test("clock practice keeps its own clock and is not counted twice", () => {
  const { host, done } = render({ clockPractice: true, clockRunningSince: T0 });
  expect(el(host, "room-student-clock")).toBeNull();
  done();
});
