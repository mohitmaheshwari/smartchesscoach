/**
 * Clock practice in Play with Coach 2 (Part B): the panel asks the question,
 * then gives the coach's word on the move and the run's next step, and keeps
 * them when the position ends the game. The board shows both clocks.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import UnifiedCoachPanel from "./UnifiedCoachPanel";
import CoachPlayBoard from "./CoachPlayBoard";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
jest.mock("react-router-dom", () => ({ useNavigate: () => jest.fn() }), { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, ...props }) => <button {...props}>{children}</button>,
}), { virtual: true });
jest.mock("@/components/ui/badge", () => ({
  Badge: ({ children, ...props }) => <span {...props}>{children}</span>,
}), { virtual: true });
jest.mock("lucide-react", () => new Proxy({}, { get: () => () => <span /> }));
jest.mock("./LichessBoard", () => {
  const ReactModule = require("react");
  return ReactModule.forwardRef(() => <div data-testid="board" />);
});
jest.mock("./EvalBar", () => () => <div data-testid="eval-bar-inner" />);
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
jest.mock("@/components/coach-play", () => ({ PositionCoachingPanel: () => null }), { virtual: true });

const RUN = [{ position_id: "p1" }, { position_id: "p2" }];
const CLOCK = {
  clock: true, objectiveKey: "time_management", fen: "8/8/8/8/8/8/4K3/6k1 w - - 0 1",
  question: "Find a safe move, and play it in time.", run: RUN, index: 0, results: [],
  endLines: { most: "Most were safe and fast.", some: "Some were.", none: "Not yet." },
};

function mount(element) {
  const host = document.createElement("div");
  const root = createRoot(host);
  act(() => root.render(element));
  return { host, done: () => act(() => root.unmount()) };
}

function panel(props) {
  return mount(
    <UnifiedCoachPanel
      gameMode="play"
      coachingContext={{ primary_focus: { label: "Piece safety" } }}
      isPlayerTurn
      gameOver={false}
      moveHistory={[]}
      userColor="white"
      practiceObjective={CLOCK}
      onNewGame={() => {}}
      {...props}
    />,
  );
}

describe("clock practice on Play with Coach 2", () => {
  it("asks the position's question before the move, though the game is a plain one", () => {
    const { host, done } = panel({});
    expect(host.textContent).toContain("Find a safe move, and play it in time.");
    expect(host.textContent).not.toContain("Your game. No hints.");
    expect(host.textContent).not.toContain("Piece safety");
    done();
  });

  it("gives the coach's word on the move and the next position", () => {
    const onClockNext = jest.fn();
    const { host, done } = panel({
      practiceVerdict: { coaching: "Safe, and in time.", verdict: "met", code: "safe_fast" },
      onClockNext,
    });
    expect(host.textContent).toContain("Safe, and in time.");
    // The position is finished: the header no longer asks for a move.
    expect(host.querySelector('[data-testid="unified-whose-turn"]').textContent).toBe("Done");
    const next = host.querySelector('[data-testid="clock-next"]');
    expect(next).not.toBeNull();
    act(() => next.click());
    expect(onClockNext).toHaveBeenCalledTimes(1);
    done();
  });

  it("keeps its words and Next when the position ends the game", () => {
    const { host, done } = panel({
      gameOver: true,
      gameResult: "win",
      practiceVerdict: { coaching: "Mate, and in time.", verdict: "met", code: "safe_fast" },
    });
    expect(host.textContent).toContain("Mate, and in time.");
    expect(host.querySelector('[data-testid="clock-next"]')).not.toBeNull();
    expect(host.textContent).not.toContain("Play another game");
    done();
  });

  it("says how the run went after the last position", () => {
    const { host, done } = panel({
      practiceObjective: { ...CLOCK, index: 1, results: ["safe_fast", "safe_fast"] },
      practiceVerdict: { coaching: "Safe, and in time.", verdict: "met", code: "safe_fast" },
    });
    expect(host.querySelector('[data-testid="clock-next"]')).toBeNull();
    expect(host.querySelector('[data-testid="clock-end"]').textContent).toBe("Most were safe and fast.");
    done();
  });

  it("leaves every other game's panel as it was", () => {
    const { host, done } = panel({ practiceObjective: null });
    expect(host.textContent).toContain("Your game. No hints.");
    done();
  });

  it("shows both clocks above the board, the student's one running", () => {
    jest.useFakeTimers();
    jest.setSystemTime(new Date("2026-12-21T10:00:00Z"));
    const started = Date.now();
    const { host, done } = mount(
      <CoachPlayBoard
        session={{ session_id: "s", move_history: [], user_time_remaining: 30 }}
        currentFen={CLOCK.fen}
        boardOrientation="white"
        isPlayerTurn
        gameOver={false}
        selectedColor="white"
        gameMode="play"
        unifiedExperience
        clockPractice
        clockRunningSince={started}
        clockTheirs={95}
      />,
    );
    expect(host.querySelector('[data-testid="clock-practice-theirs"]').textContent).toContain("1:35");
    expect(host.querySelector('[data-testid="clock-practice-mine"]').textContent).toContain("0:30");
    act(() => { jest.advanceTimersByTime(5000); });
    expect(host.querySelector('[data-testid="clock-practice-mine"]').textContent).toContain("0:25");
    done();
    jest.useRealTimers();
  });

  it("stops asking for a move under the board once the position has its answer", () => {
    const props = {
      session: { session_id: "s", move_history: [] }, currentFen: CLOCK.fen, boardOrientation: "white",
      isPlayerTurn: true, gameOver: false, selectedColor: "white", gameMode: "play", unifiedExperience: true, clockPractice: true,
    };
    const before = mount(<CoachPlayBoard {...props} />);
    expect(before.host.textContent).toContain("Your move");
    before.done();
    const after = mount(<CoachPlayBoard {...props} clockDone />);
    expect(after.host.textContent).not.toContain("Your move");
    after.done();
  });

  it("shows no clocks in any other game", () => {
    const { host, done } = mount(
      <CoachPlayBoard
        session={{ session_id: "s", move_history: [] }}
        currentFen={CLOCK.fen}
        boardOrientation="white"
        isPlayerTurn
        gameOver={false}
        selectedColor="white"
        gameMode="coach"
        unifiedExperience
      />,
    );
    expect(host.querySelector('[data-testid="clock-practice-clocks"]')).toBeNull();
    done();
  });
});
