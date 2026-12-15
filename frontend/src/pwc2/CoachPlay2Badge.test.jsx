// Play with Coach 2 is always a unified game, and a unified game never calls
// /v5/interactive-feedback after a normal move. So the board badge must come
// from the card grade evaluate-pending returned -- otherwise the board shows
// no grade at all, which is what the tester captured on Release 144
// (USER_TEST/badge_capture_r144.json: 219 replies, only evaluate-pending,
// moveQuality present, no badge drawn).
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import CoachPlay2 from "./CoachPlay2";
import useTeachingMode from "@/hooks/useTeachingMode";
import usePlayerData from "@/hooks/usePlayerData";
import useGuardian from "@/hooks/useGuardian";
import useStockfishEval from "@/hooks/useStockfishEval";
import useCoachFlow from "./useCoachFlow";

// The tester's real evaluate-pending reply for 5.b4 on /play-with-coach-2
// (the grade fields only; the rest of the reply is not read here).
const REPLY_5_B4 = {
  shouldAutoCommit: true,
  coachingDecision: { layer: "advisory" },
  moveEvaluation: { moveQuality: "blunder", cpLoss: 264, bestMove: "e4" },
};

const mockHandleFlowUserMove = jest.fn();

jest.mock("@/components/LichessBoard", () =>
  require("@/components/coachplan/__fixtures__/fakeLichessBoard")
);
jest.mock("./LichessBoard", () =>
  require("@/components/coachplan/__fixtures__/fakeLichessBoard")
);
jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
  useSearchParams: () => [new URLSearchParams(), jest.fn()],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: new Proxy({}, { get: (_t, key) => String(key) }),
  track: jest.fn(),
}));
jest.mock("@/lib/motion", () => ({ navFade: {}, fadeInUp: {} }), { virtual: true });
jest.mock("@/lib/coachingContext", () => ({ coachPlayFocusRule: () => null }), { virtual: true });
jest.mock("@/lib/teachingLessonPrompt", () => ({ nextLessonPrompt: () => null }), { virtual: true });
jest.mock("@/lib/chessSounds", () => ({ playBlunder: jest.fn() }));
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/coach/CoachPlaySetup", () => () => null, { virtual: true });
jest.mock("@/components/coach/PlayVsHuman", () => () => null);
jest.mock("./StartDoor", () => () => null);
jest.mock("./OpeningLessonRoom", () => () => null);
jest.mock("./UnifiedCoachPanel", () => () => <div data-testid="unified-coach-panel" />);
jest.mock("./CoachChat", () => () => null);
jest.mock("@/components/coach/OpeningPracticeCard", () => () => null);
jest.mock("./CoachPlayBoard", () => {
  const ReactModule = require("react");
  return ReactModule.forwardRef((props, _ref) => (
    <div>
      <span data-testid="board-session">{props.session?.session_id || "none"}</span>
      <span data-testid="board-badge">
        {props.moveClassification
          ? `${props.moveClassification.square}:${props.moveClassification.type}`
          : ""}
      </span>
      <button data-testid="make-b4" onClick={() => props.makeMove("b2", "b4", "wP")}>Play b4</button>
    </div>
  ));
});
jest.mock("@/components/coach/CoachPlaySidebar", () => () => <div data-testid="legacy-sidebar" />, { virtual: true });
jest.mock("@/components/streak", () => ({ PostGameStreakResult: () => null }), { virtual: true });
jest.mock("@/components/coach-play/EnforcementCheckboxModal", () => () => null, { virtual: true });
jest.mock("@/components/coach/ActiveCoachingCard", () => () => null, { virtual: true });
jest.mock("@/components/coach/ActiveCoachStrip", () => () => null, { virtual: true });
jest.mock("@/components/coach/CoachTimelinePanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/CommentaryPanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/PredictMovePanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/RateMovePanel", () => () => null, { virtual: true });
jest.mock("framer-motion", () => ({
  motion: new Proxy({}, { get: () => ({ children, ...props }) => <div {...props}>{children}</div> }),
}));
jest.mock("sonner", () => ({
  toast: { success: jest.fn(), error: jest.fn(), info: jest.fn() },
}));
jest.mock("@/hooks/useTeachingMode", () => jest.fn(), { virtual: true });
jest.mock("@/hooks/usePlayerData", () => jest.fn(), { virtual: true });
jest.mock("@/hooks/useGuardian", () => jest.fn(), { virtual: true });
jest.mock("@/hooks/useStockfishEval", () => jest.fn(), { virtual: true });
jest.mock("./useCoachFlow", () => jest.fn());

const response = (body) => ({ ok: true, status: 200, json: () => Promise.resolve(body) });

// Black has just played 4...Nf6 in a made-up game; White (the student) to move.
const FEN = "rnbqkb1r/pppp1ppp/5n2/4p3/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq - 4 4";

const teachingState = () => new Proxy({
  teachingOffer: null, activeLesson: null, lessonInstruction: null,
  lessonComplete: false, isInTeachingMode: false, openingGuidance: null,
  inlineOpening: null, inlineTrap: null, coachIntroMessage: null,
  curriculumFeedback: null, lastCoachMoveSan: null, positionCoaching: null,
  openingCorrectionCount: 0,
}, { get: (t, key) => (key in t ? t[key] : jest.fn()) });

const playerState = () => new Proxy({
  pastGamesHistory: [], playerIdentityData: null, blundersThisGame: 0,
  recentResults: [], showPreGameStreakPopup: false,
  showPostGameStreakResult: false, postGameStreakResult: null,
  hasCastled: false, developedPieces: [], playerWeaknesses: [],
  showChecklist: false, hideEvalBar: false, opportunitiesFound: [],
  opportunitiesMissed: [],
}, { get: (t, key) => (key in t ? t[key] : jest.fn()) });

const guardianState = () => new Proxy({
  guardianIntervention: null, pendingMove: null, remainingInterventions: 0,
}, { get: (t, key) => (key in t ? t[key] : jest.fn()) });

const flowState = () => new Proxy({
  handleUserMove: mockHandleFlowUserMove, isInHold: false, pendingMove: null,
  timeline: [], interactionState: "idle", activeStripCoaching: null,
  activeCoachingMoment: null, liveChecklist: [], playerWeaknessList: [],
  playerProfile: null, rootProblem: null, clockState: "idle",
  handleClockTap: jest.fn(() => Promise.resolve(false)),
  acceptPendingMove: jest.fn(() => Promise.resolve(false)),
}, { get: (t, key) => (key in t ? t[key] : jest.fn()) });

describe("Play with Coach 2 board badge", () => {
  let container;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockHandleFlowUserMove.mockReset();
    useTeachingMode.mockReturnValue(teachingState());
    usePlayerData.mockReturnValue(playerState());
    useGuardian.mockReturnValue(guardianState());
    useStockfishEval.mockReturnValue({ ready: false, evalMove: jest.fn() });
    useCoachFlow.mockReturnValue(flowState());
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    delete global.fetch;
    jest.restoreAllMocks();
  });

  const flush = async () => {
    await act(async () => {
      for (let i = 0; i < 30; i += 1) await Promise.resolve();
    });
  };

  test("a unified move graded blunder (the tester's 5.b4 reply) shows the badge", async () => {
    // What the real hook returns from this reply (useCoachFlow.js: the
    // auto-commit branch returns moveEvaluation.moveQuality).
    mockHandleFlowUserMove.mockImplementation(async (_move, commit, timeSpent) => {
      await commit("b4", timeSpent);
      return {
        autoCommitted: REPLY_5_B4.shouldAutoCommit,
        moveQuality: REPLY_5_B4.moveEvaluation?.moveQuality || null,
      };
    });
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/play/experience")) {
        return Promise.resolve(response({ experience_version: "unified_v1" }));
      }
      if (url.includes("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "pwc2-badge" }] }));
      }
      if (url.includes("/coach/play/state/pwc2-badge")) {
        return Promise.resolve(response({
          session: {
            session_id: "pwc2-badge", user_color: "white", user_rating: 1100,
            experience_version: "unified_v1", pwc2: true, game_mode: "coach",
            move_history: [{ move: "e4", uci: "e2e4", by: "player" }],
            curriculum_active: false, teaching_opening: null,
          },
          current_fen: FEN, is_player_turn: true, game_over: false,
          evaluation: { score: 0, mate_in: null },
        }));
      }
      if (url.includes("/coach/play/move")) {
        return Promise.resolve(response({
          current_fen: FEN, awaiting_coach: true, game_over: false,
        }));
      }
      return Promise.resolve(response({}));
    });

    await act(async () => root.render(<CoachPlay2 user={{ user_id: "student-1" }} />));
    await flush();
    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("pwc2-badge");

    act(() => container.querySelector("[data-testid='make-b4']").click());
    await flush();

    expect(mockHandleFlowUserMove).toHaveBeenCalledTimes(1);
    expect(container.querySelector("[data-testid='board-badge']").textContent.trim())
      .toBe("b4:blunder");
    // The badge did not need the legacy route: unified games never call it.
    expect(global.fetch.mock.calls.some(
      ([url]) => url.includes("/v5/interactive-feedback")
    )).toBe(false);
  });
});
