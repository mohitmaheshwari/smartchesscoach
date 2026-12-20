import React, { act } from "react";
import { createRoot } from "react-dom/client";

import CoachPlayBoard from "./CoachPlayBoard";

// A clock position tests whether he can find a safe move. The eval bar would
// tell him, so it is not there in one (coordinator, 18 Dec). Every other game
// keeps the plain bar Mohit chose on 2026-09-24.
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

function render(props) {
  const host = document.createElement("div");
  const root = createRoot(host);
  act(() => root.render(
    <CoachPlayBoard
      user={{ user_id: "student-1" }}
      session={{ session_id: "s-1", move_history: [] }}
      currentFen="8/8/8/8/8/8/4K3/6k1 w - - 0 1"
      boardOrientation="white"
      isPlayerTurn
      gameOver={false}
      evaluation={{ score: -2.1, mate_in: null }}
      selectedColor="white"
      gameMode="play"
      coachArrows={[]}
      developedPieces={[]}
      playerWeaknesses={[]}
      {...props}
    />,
  ));
  return { host, done: () => act(() => root.unmount()) };
}

// Mohit, 19 Dec: the eval bar is always on, clock positions included.
test("a clock position keeps the eval bar", () => {
  const { host, done } = render({ clockPractice: true });
  expect(host.querySelector('[data-testid="coach-play-eval-bar"]')).not.toBeNull();
  expect(host.querySelector('[data-testid="eval-bar-inner"]')).not.toBeNull();
  expect(host.querySelector('[data-testid="board"]')).not.toBeNull();
  done();
});

test("a clock position puts both clocks above the board, theirs from his game's gap", () => {
  const { host, done } = render({
    clockPractice: true,
    clockTheirs: 45,
    session: { session_id: "s-1", move_history: [], user_time_remaining: 15 },
  });
  const bar = host.querySelector('[data-testid="clock-practice-clocks"]');
  expect(bar).not.toBeNull();
  expect(host.querySelector('[data-testid="clock-practice-theirs"]').textContent).toContain("0:45");
  expect(host.querySelector('[data-testid="clock-practice-mine"]').textContent).toContain("0:15");
  // Above the board: it comes before the board in the document.
  const board = host.querySelector('[data-testid="board"]');
  expect(bar.compareDocumentPosition(board) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(host.querySelector('[data-testid="coach-clock"]')).toBeNull();
  done();
});

test("an ordinary game keeps the coach bar and no clock-practice clocks", () => {
  const { host, done } = render({ clockPractice: false });
  expect(host.querySelector('[data-testid="clock-practice-clocks"]')).toBeNull();
  expect(host.querySelector('[data-testid="coach-clock"]')).not.toBeNull();
  done();
});

test("an ordinary game keeps the eval bar", () => {
  const { host, done } = render({ clockPractice: false });
  expect(host.querySelector('[data-testid="coach-play-eval-bar"]')).not.toBeNull();
  done();
});
