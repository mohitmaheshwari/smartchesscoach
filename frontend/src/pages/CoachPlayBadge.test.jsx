// The same badge, on /play-with-coach (pages/CoachPlay.jsx) for a unified
// game. A unified game never calls
// /v5/interactive-feedback after a normal move. So the board badge must come
// from the card grade evaluate-pending returned -- otherwise the board shows
// no grade at all, which is what the tester captured on Release 144
// (USER_TEST/badge_capture_r144.json: 219 replies, only evaluate-pending,
// moveQuality present, no badge drawn).
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import CoachPlay from "./CoachPlay";
import useTeachingMode from "@/hooks/useTeachingMode";
import usePlayerData from "@/hooks/usePlayerData";
import useGuardian from "@/hooks/useGuardian";
import useStockfishEval from "@/hooks/useStockfishEval";
import { useCoachFlow } from "@/coachFlow";

// The tester's real evaluate-pending reply for 4.Nd4 on /play-with-coach
// (the grade fields only; the rest of the reply is not read here).
const REPLY_4_ND4 = {
  shouldAutoCommit: true,
  coachingDecision: { layer: "silent" },
  moveEvaluation: { moveQuality: "blunder", cpLoss: 252, bestMove: "cxd5" },
};

const mockHandleFlowUserMove = jest.fn();

jest.mock("@/components/LichessBoard", () =>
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
jest.mock("@/components/coach/UnifiedCoachPanel", () => () => <div data-testid="unified-coach-panel" />);
jest.mock("@/components/coach-play/CoachChat", () => () => null);
jest.mock("@/components/coach/OpeningPracticeCard", () => () => null);
jest.mock("@/components/coach/CoachPlayBoard", () => {
  const ReactModule = require("react");
  return ReactModule.forwardRef((props, _ref) => (
    <div>
      <span data-testid="board-session">{props.session?.session_id || "none"}</span>
      <span data-testid="board-badge">
        {props.moveClassification
          ? `${props.moveClassification.square}:${props.moveClassification.type}`
          : ""}
      </span>
      <button data-testid="make-nd4" onClick={() => props.makeMove("f3", "d4", "wN")}>Play Nd4</button>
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
jest.mock("@/coachFlow", () => ({
  useCoachFlow: jest.fn(),
  INTERACTION_STATES: {},
  CLOCK_STATES: {},
}));

const response = (body) => ({ ok: true, status: 200, json: () => Promise.resolve(body) });

// 1.e4 c5 2.Nf3 d6 3.c3 Nf6, made up; White (the student) to move, Nf3-d4 legal.
const FEN = "rnbqkb1r/pp2pppp/3p1n2/2p5/4P3/2P2N2/PP1P1PPP/RNBQKB1R w KQkq - 1 4";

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

describe("Play with Coach (first page) board badge", () => {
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

  test("a unified move graded blunder (the tester's 4.Nd4 reply) shows the badge", async () => {
    // What the real hook returns from this reply (useCoachFlow.js: the
    // auto-commit branch returns moveEvaluation.moveQuality).
    mockHandleFlowUserMove.mockImplementation(async (_move, commit, timeSpent) => {
      await commit("Nd4", timeSpent);
      return {
        autoCommitted: REPLY_4_ND4.shouldAutoCommit,
        moveQuality: REPLY_4_ND4.moveEvaluation?.moveQuality || null,
      };
    });
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/play/experience")) {
        return Promise.resolve(response({ experience_version: "unified_v1" }));
      }
      if (url.includes("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "pwc-badge" }] }));
      }
      if (url.includes("/coach/play/state/pwc-badge")) {
        return Promise.resolve(response({
          session: {
            session_id: "pwc-badge", user_color: "white", user_rating: 1100,
            experience_version: "unified_v1", game_mode: "coach",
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

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("pwc-badge");

    act(() => container.querySelector("[data-testid='make-nd4']").click());
    await flush();

    expect(mockHandleFlowUserMove).toHaveBeenCalledTimes(1);
    expect(container.querySelector("[data-testid='board-badge']").textContent.trim())
      .toBe("d4:blunder");
    // The badge did not need the legacy route: unified games never call it.
    expect(global.fetch.mock.calls.some(
      ([url]) => url.includes("/v5/interactive-feedback")
    )).toBe(false);
  });
});
