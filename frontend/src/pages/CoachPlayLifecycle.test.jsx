import React, { act } from "react";
import { createRoot } from "react-dom/client";

import CoachPlay from "./CoachPlay";
import useTeachingMode from "@/hooks/useTeachingMode";
import usePlayerData from "@/hooks/usePlayerData";
import useGuardian from "@/hooks/useGuardian";
import useStockfishEval from "@/hooks/useStockfishEval";
import { useCoachFlow } from "@/coachFlow";

// CoachPlay reaches chessground through the Play-a-Human screen it gained on
// 2026-11-25, and chessground ships ESM that jest does not transform, so this
// whole suite stopped loading. Every other suite that renders a board mocks it
// the same way.
jest.mock("@/components/LichessBoard", () =>
  require("@/components/coachplan/__fixtures__/fakeLichessBoard")
);

let mockSearchParams = new URLSearchParams();
const mockHandleStartLesson = jest.fn();
const mockEvaluateMove = jest.fn();
const mockHandleFlowUserMove = jest.fn();

jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
  useSearchParams: () => [mockSearchParams],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: { FUNNEL_PWC_STARTED: "pwc_started" },
  track: jest.fn(),
}), { virtual: true });
jest.mock("@/lib/motion", () => ({ navFade: {}, fadeInUp: {} }), { virtual: true });
jest.mock("@/lib/coachingContext", () => ({ coachPlayFocusRule: () => null }), { virtual: true });
jest.mock("@/lib/teachingLessonPrompt", () => ({ nextLessonPrompt: () => null }), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/coach/CoachPlaySetup", () => (props) => (
  <div>
    <button
      data-testid="choose-checkpoint"
      onClick={() => {
        props.setGameMode("play");
        props.setEvidenceMode("checkpoint_unassisted");
      }}
    >
      Test this lesson
    </button>
    <button data-testid="start-game" onClick={props.actuallyStartGame}>Start game</button>
  </div>
), { virtual: true });
jest.mock("@/components/coach/CoachPlayBoard", () => {
  const ReactModule = require("react");
  return ReactModule.forwardRef((props, _ref) => (
    <div>
      <span data-testid="board-session">{props.session?.session_id || "none"}</span>
      <span data-testid="board-fen">{props.currentFen}</span>
      <button data-testid="make-e4" onClick={() => props.makeMove("e2", "e4", "wP")}>Play e4</button>
      <button data-testid="resign-game" onClick={props.resignGame}>Resign</button>
      <button data-testid="new-game" onClick={props.newGame}>New game</button>
    </div>
  ));
}, { virtual: true });
jest.mock("@/components/coach/CoachPlaySidebar", () => (props) => (
  <div>
    <span data-testid="sidebar-session">{props.session?.session_id || "none"}</span>
    <span data-testid="chat-messages">{props.chatMessages.map((message) => message.content || message.message).join("|")}</span>
    <button data-testid="clock-next" onClick={props.onClockNext}>Next position</button>
  </div>
), { virtual: true });
jest.mock("@/components/streak", () => ({ PostGameStreakResult: () => null }), { virtual: true });
jest.mock("@/components/coach-play/EnforcementCheckboxModal", () => () => null, { virtual: true });
jest.mock("@/components/coach/ActiveCoachingCard", () => () => null, { virtual: true });
jest.mock("@/components/coach/ActiveCoachStrip", () => () => null, { virtual: true });
jest.mock("@/components/coach/CoachTimelinePanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/CommentaryPanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/PredictMovePanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/RateMovePanel", () => () => null, { virtual: true });
// One component per tag, kept. A new one on every read made each re-render of
// the page a different element type, so React remounted the whole game screen
// every render; OpeningPracticeCard's mount-time onVoice re-rendered the page
// again, and the suite looped until the heap ran out (18 Dec).
jest.mock("framer-motion", () => ({
  motion: new Proxy({}, {
    get: (made, tag) => {
      if (!made[tag]) made[tag] = ({ children, ...props }) => <div {...props}>{children}</div>;
      return made[tag];
    },
  }),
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
}), { virtual: true });

const response = (body, options = {}) => ({
  ok: options.ok ?? true,
  status: options.status ?? 200,
  json: () => Promise.resolve(body),
});
const deferred = () => {
  let resolve;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
};
const session = (sessionId) => ({
  session_id: sessionId,
  user_color: "white",
  user_rating: 1100,
  move_history: [],
  curriculum_active: false,
  teaching_opening: null,
});
const state = (sessionId, fen) => ({
  session: session(sessionId),
  current_fen: fen,
  is_player_turn: true,
  game_over: false,
  evaluation: { score: 0, mate_in: null },
});

const teachingState = () => ({
  teachingOffer: null, setTeachingOffer: jest.fn(),
  activeLesson: null, setActiveLesson: jest.fn(),
  lessonInstruction: null, setLessonInstruction: jest.fn(),
  lessonComplete: false, setLessonComplete: jest.fn(),
  isInTeachingMode: false, setIsInTeachingMode: jest.fn(),
  openingGuidance: null, setOpeningGuidance: jest.fn(),
  inlineOpening: null, setInlineOpening: jest.fn(),
  inlineTrap: null, setInlineTrap: jest.fn(),
  coachIntroMessage: null, setCoachIntroMessage: jest.fn(),
  curriculumFeedback: null, setCurriculumFeedback: jest.fn(),
  lastCoachMoveSan: null, setLastCoachMoveSan: jest.fn(),
  positionCoaching: null, setPositionCoaching: jest.fn(),
  openingCorrectionCount: 0, setOpeningCorrectionCount: jest.fn(),
  handleStartLesson: mockHandleStartLesson,
  handleSkipTeachingOffer: jest.fn(),
  handleExitLesson: jest.fn(),
  handleTeachingMove: jest.fn(),
  resetTeachingState: jest.fn(),
});

const playerState = () => ({
  pastGamesHistory: [], playerIdentityData: null,
  blundersThisGame: 0, setBlundersThisGame: jest.fn(), recentResults: [],
  showPreGameStreakPopup: false, setShowPreGameStreakPopup: jest.fn(),
  showPostGameStreakResult: false, setShowPostGameStreakResult: jest.fn(),
  postGameStreakResult: null, hasCastled: false, developedPieces: [],
  playerWeaknesses: [], showChecklist: false, setShowChecklist: jest.fn(),
  hideEvalBar: false, setHideEvalBar: jest.fn(),
  opportunitiesFound: [], setOpportunitiesFound: jest.fn(),
  opportunitiesMissed: [], setOpportunitiesMissed: jest.fn(),
  resetPlayerData: jest.fn(),
});

const guardianState = () => ({
  guardianIntervention: null, setGuardianIntervention: jest.fn(),
  pendingMove: null, remainingInterventions: 0, setRemainingInterventions: jest.fn(),
  evaluateMove: mockEvaluateMove, cancelRiskyMove: jest.fn(),
  setIntervention: jest.fn(), clearIntervention: jest.fn(),
});

const flowState = () => ({
  setOpeningGuidance: jest.fn(), setTrapWarning: jest.fn(),
  handleUserMove: mockHandleFlowUserMove, isInHold: false, cancelPendingMove: jest.fn(), pendingMove: null,
  timeline: [], interactionState: "idle", activeStripCoaching: null,
  activeCoachingMoment: null, liveChecklist: [], playerWeaknessList: [],
  playerProfile: null, rootProblem: null, clockState: "idle",
  handleClockTap: jest.fn(() => Promise.resolve(false)), resetFlow: jest.fn(),
  acceptPendingMove: jest.fn(() => Promise.resolve(false)),
});

describe("CoachPlay lifecycle ownership", () => {
  let container;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockSearchParams = new URLSearchParams();
    mockHandleStartLesson.mockReset();
    mockEvaluateMove.mockReset();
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
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  const flush = async () => {
    await act(async () => {
      for (let i = 0; i < 24; i += 1) await Promise.resolve();
    });
  };

  const fallback = (url) => {
    if (url.includes("/geometry?")) return Promise.resolve(response({ plans: [] }));
    return Promise.resolve(response({}));
  };

  test("mount resumes the server session and publishes its exact board", async () => {
    const fen = "8/8/8/8/8/8/4K3/6k1 w - - 0 1";
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "session-1" }] }));
      }
      if (url.endsWith("/coach/play/state/session-1")) {
        return Promise.resolve(response(state("session-1", fen)));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();

    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("session-1");
    expect(container.querySelector("[data-testid='board-fen']").textContent).toBe(fen);
  });

  test("a resumed unified session restores its controller without legacy feedback", async () => {
    const fen = "8/8/8/8/8/8/4K3/6k1 w - - 0 1";
    const toastSuccess = jest.requireMock("sonner").toast.success;
    toastSuccess.mockClear();
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/experience")) {
        return Promise.resolve(response({ experience_version: "legacy" }));
      }
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "unified-resume" }] }));
      }
      if (url.endsWith("/coach/play/state/unified-resume")) {
        return Promise.resolve(response({
          ...state("unified-resume", fen),
          session: {
            ...session("unified-resume"),
            experience_version: "unified_v1",
            game_mode: "play",
            evidence_mode: "just_play",
            coaching_context: {
              primary_focus: { label: "Piece safety", topic_key: "piece_safety" },
            },
            move_history: [{ move: "e4", uci: "e2e4", by: "player" }],
          },
        }));
      }
      if (url.endsWith("/coach/play/trigger-coach-move")) {
        return Promise.resolve(response({ success: true, is_player_turn: true, current_fen: fen }));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();

    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("unified-resume");
    expect(global.fetch.mock.calls.some(
      ([url]) => url.endsWith("/coach/play/messages/unified-resume")
    )).toBe(false);
    expect(mockHandleStartLesson).not.toHaveBeenCalled();
    expect(toastSuccess).not.toHaveBeenCalled();
  });

  test("a unified warning expands the single mobile coach sheet", async () => {
    const fen = "8/8/8/8/8/8/4K3/6k1 w - - 0 1";
    useCoachFlow.mockReturnValue({
      ...flowState(),
      activeCoachingMoment: {
        text: "That move leaves your queen open to capture.",
        shownAt: Date.now(),
      },
      pendingMove: { san: "Qh5", uci: "d1h5", fenBefore: fen },
      isInHold: true,
    });
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/experience")) {
        return Promise.resolve(response({ experience_version: "legacy" }));
      }
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "warning-session" }] }));
      }
      if (url.endsWith("/coach/play/state/warning-session")) {
        return Promise.resolve(response({
          ...state("warning-session", fen),
          session: {
            ...session("warning-session"),
            experience_version: "unified_v1",
            game_mode: "coach",
            coaching_context: {
              primary_focus: { label: "Piece safety", topic_key: "piece_safety" },
            },
          },
        }));
      }
      if (url.endsWith("/coach/play/journey-event")) {
        return Promise.resolve(response({ success: true }));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();

    expect(container.querySelector(".pwc-coach-col").classList).toContain("pwc-sheet-open");
    expect(container.querySelectorAll("[data-testid='unified-coach-panel']")).toHaveLength(1);
  });

  test("a late message poll from the replaced session cannot enter the new game", async () => {
    jest.useFakeTimers();
    const oldMessages = deferred();
    const fen1 = "8/8/8/8/8/8/4K3/6k1 w - - 0 1";
    const fen2 = "8/8/8/8/8/8/3K4/6k1 w - - 0 1";
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "session-1" }] }));
      }
      if (url.endsWith("/coach/play/state/session-1")) {
        return Promise.resolve(response(state("session-1", fen1)));
      }
      if (url.endsWith("/coach/play/messages/session-1")) return oldMessages.promise;
      if (url.endsWith("/coaching/current-prescriptions")) {
        return Promise.resolve(response({ prescriptions: [] }));
      }
      if (url.endsWith("/coach/active-focus")) {
        return Promise.resolve(response({ personal_improvement_cycle: { eligible: false } }));
      }
      if (url.endsWith("/lab-coach-pick")) return Promise.resolve(response({}));
      if (url.endsWith("/coach/play/start")) {
        return Promise.resolve(response({
          session: session("session-2"),
          current_fen: fen2,
          is_player_turn: true,
          evaluation: { score: 0, mate_in: null },
        }));
      }
      if (url.endsWith("/coach/play/state/session-2")) {
        return Promise.resolve(response(state("session-2", fen2)));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    act(() => jest.advanceTimersByTime(2001));
    await flush();
    expect(global.fetch.mock.calls.some(([url]) => url.endsWith("/coach/play/messages/session-1"))).toBe(true);

    act(() => container.querySelector("[data-testid='new-game']").click());
    await flush();
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();
    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("session-2");
    const startCall = global.fetch.mock.calls.find(
      ([url]) => url.endsWith("/coach/play/start")
    );
    expect(JSON.parse(startCall[1].body)).toMatchObject({
      game_mode: "coach",
      evidence_mode: "practice_assisted",
    });

    oldMessages.resolve(response({ messages: [{ content: "OLD SESSION MESSAGE" }] }));
    await flush();
    expect(container.querySelector("[data-testid='chat-messages']").textContent).not.toContain("OLD SESSION MESSAGE");
    expect(container.querySelector("[data-testid='sidebar-session']").textContent).toBe("session-2");
  });

  test("an in-flight staleness check cannot resurrect the replaced session", async () => {
    jest.useFakeTimers();
    const oldStalenessCheck = deferred();
    const fen1 = "8/8/8/8/8/8/4K3/6k1 w - - 0 1";
    const fen2 = "8/8/8/8/8/8/3K4/6k1 w - - 0 1";
    let sessionOneStateCalls = 0;
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "session-1" }] }));
      }
      if (url.endsWith("/coach/play/state/session-1")) {
        sessionOneStateCalls += 1;
        return sessionOneStateCalls === 1
          ? Promise.resolve(response(state("session-1", fen1)))
          : oldStalenessCheck.promise;
      }
      if (url.endsWith("/coach/play/messages/session-1")) {
        return Promise.resolve(response({ messages: [] }));
      }
      if (url.endsWith("/coaching/current-prescriptions")) {
        return Promise.resolve(response({ prescriptions: [] }));
      }
      if (url.endsWith("/coach/active-focus")) {
        return Promise.resolve(response({ personal_improvement_cycle: { eligible: false } }));
      }
      if (url.endsWith("/lab-coach-pick")) return Promise.resolve(response({}));
      if (url.endsWith("/coach/play/start")) {
        return Promise.resolve(response({
          session: session("session-2"), current_fen: fen2, is_player_turn: true,
        }));
      }
      if (url.endsWith("/coach/play/state/session-2")) {
        return Promise.resolve(response(state("session-2", fen2)));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    act(() => jest.advanceTimersByTime(5001));
    await flush();
    expect(sessionOneStateCalls).toBe(2);

    act(() => container.querySelector("[data-testid='new-game']").click());
    await flush();
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();
    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("session-2");

    oldStalenessCheck.resolve(response({
      ...state("session-1", fen1),
      session: { ...session("session-1"), move_history: [{ san: "e4" }] },
    }));
    await flush();

    expect(sessionOneStateCalls).toBe(2);
    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("session-2");
    expect(container.querySelector("[data-testid='board-fen']").textContent).toBe(fen2);
  });

  test("a trap deep link starts the requested lesson only for the committed session", async () => {
    mockSearchParams = new URLSearchParams("trap=legal_trap");
    const fen = "8/8/8/8/8/8/4K3/6k1 w - - 0 1";
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "ignored" }] }));
      }
      if (url.endsWith("/coaching/current-prescriptions")) {
        return Promise.resolve(response({ prescriptions: [] }));
      }
      if (url.endsWith("/coach/active-focus")) {
        return Promise.resolve(response({ personal_improvement_cycle: { eligible: false } }));
      }
      if (url.endsWith("/lab-coach-pick")) return Promise.resolve(response({}));
      if (url.endsWith("/coach/play/start")) {
        return Promise.resolve(response({
          session: session("trap-session"), current_fen: fen, is_player_turn: true,
        }));
      }
      if (url.endsWith("/coach/play/state/trap-session")) {
        return Promise.resolve(response(state("trap-session", fen)));
      }
      if (url.endsWith("/coach/play/teaching/start")) {
        return Promise.resolve(response({
          lesson_id: "legal_trap", teaching_fen: fen, instruction: "Find the idea",
        }));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();

    const teachingCall = global.fetch.mock.calls.find(([url]) => url.endsWith("/coach/play/teaching/start"));
    expect(teachingCall).toBeTruthy();
    expect(JSON.parse(teachingCall[1].body)).toMatchObject({
      session_id: "trap-session",
      lesson_type: "trap",
      trap_key: "legal_trap",
    });
    expect(mockHandleStartLesson).toHaveBeenCalledTimes(1);
    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("trap-session");
  });

  test("manual start wins over a late active-session discovery", async () => {
    const activeDiscovery = deferred();
    const newFen = "8/8/8/8/8/8/3K4/6k1 w - - 0 1";
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/active")) return activeDiscovery.promise;
      if (url.endsWith("/coaching/current-prescriptions")) {
        return Promise.resolve(response({ prescriptions: [] }));
      }
      if (url.endsWith("/coach/active-focus")) {
        return Promise.resolve(response({ personal_improvement_cycle: { eligible: false } }));
      }
      if (url.endsWith("/lab-coach-pick")) return Promise.resolve(response({}));
      if (url.endsWith("/coach/play/start")) {
        return Promise.resolve(response({
          session: session("session-new"), current_fen: newFen, is_player_turn: true,
        }));
      }
      if (url.endsWith("/coach/play/state/session-new")) {
        return Promise.resolve(response(state("session-new", newFen)));
      }
      if (url.endsWith("/coach/play/state/session-old")) {
        throw new Error("late discovery must not resume the old session");
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();
    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("session-new");

    activeDiscovery.resolve(response({ active_sessions: [{ session_id: "session-old" }] }));
    await flush();

    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("session-new");
    expect(global.fetch.mock.calls.some(([url]) => url.endsWith("/coach/play/state/session-old"))).toBe(false);
  });

  test("an unassisted checkpoint starts pure play and bypasses every coaching hold", async () => {
    const startFen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    const afterE4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [] }));
      }
      if (url.endsWith("/coaching/current-prescriptions")) {
        return Promise.resolve(response({ prescriptions: [] }));
      }
      if (url.endsWith("/coach/active-focus")) {
        return Promise.resolve(response({
          coaching_context: {
            primary_focus: {
              topic_key: "piece_safety",
              detector_quality_id: "gap:piece_safety:destination_safety_exact",
              focus_id: "focus-1",
              instruction_id: "instruction-1",
            },
          },
        }));
      }
      if (url.endsWith("/coach/play/start")) {
        return Promise.resolve(response({
          session: {
            ...session("checkpoint-session"),
            game_mode: "play",
            evidence_mode: "checkpoint_unassisted",
          },
          current_fen: startFen,
          is_player_turn: true,
        }));
      }
      if (url.endsWith("/coach/play/move")) {
        return Promise.resolve(response({
          current_fen: afterE4,
          awaiting_coach: false,
          game_over: false,
        }));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    act(() => container.querySelector("[data-testid='choose-checkpoint']").click());
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();

    const startCall = global.fetch.mock.calls.find(
      ([url]) => url.endsWith("/coach/play/start")
    );
    expect(JSON.parse(startCall[1].body)).toMatchObject({
      game_mode: "play",
      evidence_mode: "checkpoint_unassisted",
    });

    act(() => container.querySelector("[data-testid='make-e4']").click());
    await flush();

    expect(mockEvaluateMove).not.toHaveBeenCalled();
    expect(mockHandleFlowUserMove).not.toHaveBeenCalled();
    expect(global.fetch.mock.calls.some(
      ([url]) => url.endsWith("/coach/play/move")
    )).toBe(true);
  });

  test("a unified coached move uses one coach-flow evaluation and no Guardian evaluation", async () => {
    jest.useFakeTimers();
    const startFen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    const afterE4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";
    mockHandleFlowUserMove.mockImplementation(async (_move, commit, timeSpent) => {
      await commit("e4", timeSpent);
      return { autoCommitted: true, moveQuality: "good" };
    });
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/experience")) {
        return Promise.resolve(response({
          experience_version: "unified_v1",
          access: { coach: { allowed: true }, play: { allowed: true } },
          coaching_context: {
            primary_focus: { label: "Piece safety", topic_key: "piece_safety" },
          },
        }));
      }
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [] }));
      }
      if (url.endsWith("/coaching/current-prescriptions")) {
        return Promise.resolve(response({ prescriptions: [] }));
      }
      if (url.endsWith("/coach/active-focus")) {
        return Promise.resolve(response({ personal_improvement_cycle: { eligible: false } }));
      }
      if (url.endsWith("/lab-coach-pick")) return Promise.resolve(response({}));
      if (url.endsWith("/coach/play/start")) {
        return Promise.resolve(response({
          experience_version: "unified_v1",
          session: {
            ...session("unified-session"),
            experience_version: "unified_v1",
            game_mode: "coach",
            coaching_context: {
              primary_focus: { label: "Piece safety", topic_key: "piece_safety" },
            },
          },
          current_fen: startFen,
          is_player_turn: true,
        }));
      }
      if (url.endsWith("/coach/play/move")) {
        return Promise.resolve(response({
          current_fen: afterE4,
          awaiting_coach: false,
          game_over: false,
        }));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();
    act(() => jest.advanceTimersByTime(2100));
    await flush();
    expect(global.fetch.mock.calls.some(
      ([url]) => url.endsWith("/coach/play/messages/unified-session")
    )).toBe(false);
    act(() => container.querySelector("[data-testid='make-e4']").click());
    await flush();

    const startCall = global.fetch.mock.calls.find(
      ([url]) => url.endsWith("/coach/play/start")
    );
    const startBody = JSON.parse(startCall[1].body);
    expect(startBody.experience_version).toBe("unified_v1");
    expect(startBody).not.toHaveProperty("evidence_mode");
    expect(mockEvaluateMove).not.toHaveBeenCalled();
    expect(mockHandleFlowUserMove).toHaveBeenCalledTimes(1);
    expect(global.fetch.mock.calls.filter(
      ([url]) => url.endsWith("/coach/play/move")
    )).toHaveLength(1);
    expect(global.fetch.mock.calls.some(
      ([url]) => url.includes("/v5/interactive-feedback")
    )).toBe(false);
  });

  test("a checkpoint downgraded by the server is explained to the player", async () => {
    const startFen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [] }));
      }
      if (url.endsWith("/coaching/current-prescriptions")) {
        return Promise.resolve(response({ prescriptions: [] }));
      }
      if (url.endsWith("/coach/active-focus")) {
        return Promise.resolve(response({ personal_improvement_cycle: { eligible: false } }));
      }
      if (url.endsWith("/lab-coach-pick")) return Promise.resolve(response({}));
      if (url.endsWith("/coach/play/start")) {
        return Promise.resolve(response({
          session: {
            ...session("ordinary-session"),
            game_mode: "play",
            evidence_mode: "just_play",
          },
          current_fen: startFen,
          is_player_turn: true,
        }));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    act(() => container.querySelector("[data-testid='choose-checkpoint']").click());
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();

    expect(jest.requireMock("sonner").toast.info).toHaveBeenCalledWith(
      "I don’t have a lesson ready to test yet, so I started a regular game instead."
    );
  });

  test("a late coach response cannot overwrite a replacement session", async () => {
    const oldCoachPoll = deferred();
    const startFen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    const newFen = "8/8/8/8/8/8/3K4/6k1 w - - 0 1";
    let oldStateCalls = 0;
    const currentFlow = flowState();
    currentFlow.handleUserMove = jest.fn(async (moveData, commit, timeSpent) => ({
      autoCommitted: await commit(moveData.san, timeSpent),
    }));
    useCoachFlow.mockReturnValue(currentFlow);
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "session-old" }] }));
      }
      if (url.endsWith("/coach/play/state/session-old")) {
        oldStateCalls += 1;
        return oldStateCalls === 1
          ? Promise.resolve(response(state("session-old", startFen)))
          : oldCoachPoll.promise;
      }
      if (url.endsWith("/coach/play/move")) {
        return Promise.resolve(response({ current_fen: startFen, awaiting_coach: true }));
      }
      if (url.endsWith("/coaching/current-prescriptions")) return Promise.resolve(response({ prescriptions: [] }));
      if (url.endsWith("/coach/active-focus")) {
        return Promise.resolve(response({ personal_improvement_cycle: { eligible: false } }));
      }
      if (url.endsWith("/lab-coach-pick")) return Promise.resolve(response({}));
      if (url.endsWith("/coach/play/start")) {
        return Promise.resolve(response({ session: session("session-new"), current_fen: newFen, is_player_turn: true }));
      }
      if (url.endsWith("/coach/play/state/session-new")) return Promise.resolve(response(state("session-new", newFen)));
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    act(() => container.querySelector("[data-testid='make-e4']").click());
    await flush();
    expect(oldStateCalls).toBe(2);

    act(() => container.querySelector("[data-testid='new-game']").click());
    await flush();
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();

    oldCoachPoll.resolve(response({
      ...state("session-old", startFen),
      session: { ...session("session-old"), coach_move_pending: false },
    }));
    await flush();

    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("session-new");
    expect(container.querySelector("[data-testid='board-fen']").textContent).toBe(newFen);
  });

  test("the end of a game puts nothing over the coach's words", async () => {
    /* There was a popup here. It covered the board and everything the coach
       had just said, to report a number nothing measured: "0 of 1 tactical
       opportunities found (0%)" and "Keep Working" to a student who had just
       won by checkmate, because three of its four focus areas read
       mission_scoreboard keys that are written nowhere (ad, 10 Dec). It is
       gone, and so is the endpoint behind it -- which is what this asks. */
    const fen = "8/8/8/8/8/8/4K3/6k1 w - - 0 1";
    const asked = [];
    global.fetch = jest.fn((url) => {
      asked.push(String(url));
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "session-1" }] }));
      }
      if (url.endsWith("/coach/play/state/session-1")) return Promise.resolve(response(state("session-1", fen)));
      if (url.endsWith("/coach/play/end")) {
        return Promise.resolve(response({ summary: {}, cpr: {}, identity: {} }));
      }
      if (url.endsWith("/coach/play/improvement-proof")) return Promise.resolve(response({ show_proof: false }));
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    act(() => container.querySelector("[data-testid='resign-game']").click());
    await flush();

    expect(asked.filter((url) => url.includes("session-reflection"))).toEqual([]);
    expect(container.querySelector("[data-testid='reflection-card']")).toBeNull();
    expect(container.textContent).not.toMatch(/Keep Working|0 of 1|Goal Achieved/);
    // And the coach is still there, with this game's session under it.
    expect(container.querySelector("[data-testid='sidebar-session']").textContent)
      .toBe("session-1");

    // A new game still starts from nothing in hand: the setup screen, with
    // no board and no session. (This read "board-session is none", which
    // newGame never gives -- it unmounts the board -- and went unseen while
    // the suite looped on the motion mock.)
    act(() => container.querySelector("[data-testid='new-game']").click());
    await flush();
    expect(container.querySelector("[data-testid='board-session']")).toBeNull();
    expect(container.querySelector("[data-testid='start-game']")).not.toBeNull();
  });

  test("unified postgame owns the resignation message without a legacy toast", async () => {
    const fen = "8/8/8/8/8/8/4K3/6k1 w - - 0 1";
    const toastInfo = jest.requireMock("sonner").toast.info;
    toastInfo.mockClear();
    global.fetch = jest.fn((url) => {
      if (url.endsWith("/coach/play/experience")) {
        return Promise.resolve(response({ experience_version: "legacy" }));
      }
      if (url.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "unified-resign" }] }));
      }
      if (url.endsWith("/coach/play/state/unified-resign")) {
        return Promise.resolve(response({
          ...state("unified-resign", fen),
          session: {
            ...session("unified-resign"),
            experience_version: "unified_v1",
            game_mode: "coach",
          },
        }));
      }
      if (url.endsWith("/coach/play/end")) {
        return Promise.resolve(response({ summary: {}, cpr: {}, identity: {} }));
      }
      if (url.endsWith("/coach/play/improvement-proof")) {
        return Promise.resolve(response({ show_proof: false }));
      }
      return fallback(url);
    });

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    act(() => container.querySelector("[data-testid='resign-game']").click());
    await flush();

    expect(toastInfo).not.toHaveBeenCalled();
    expect(container.textContent).toContain("one clear takeaway");
  });
});

describe("arriving to replay one position from his own games", () => {
  // "Play from here" on Learn/Home stashes the position and navigates to
  // /play-with-coach?mode=practice. Reported 2026-12-04: it did nothing.
  //
  // The cause was here: the mount check resumed whatever active session the
  // player had lying around, exempting only ?opening and ?trap. 68 of the 86
  // people who have ever played have one, most with no moves in them, so the
  // old game loaded, the setup screen never appeared, and the chosen position
  // was never sent. Measured the same day: 0 of 516 coach sessions have ever
  // carried practice_mode.
  let container;
  let root;

  const PRACTICE_FEN = "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/3P1N2/PPP2PPP/RNBQK2R w KQkq - 0 1";

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockSearchParams = new URLSearchParams("mode=practice");
    window.history.replaceState({}, "", "/play-with-coach?mode=practice");
    sessionStorage.setItem(
      "practice_position",
      JSON.stringify({ fen: PRACTICE_FEN, userColor: "white", source: "coach_file", gameId: "game-77" }),
    );
    mockHandleStartLesson.mockReset();
    mockEvaluateMove.mockReset();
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
    sessionStorage.clear();
    window.history.replaceState({}, "", "/");
    delete global.fetch;
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  const flush = async () => {
    await act(async () => {
      for (let i = 0; i < 24; i += 1) await Promise.resolve();
    });
  };

  /** An account that already has an abandoned game, like most real ones. */
  const withAbandonedGame = (extra = () => null) => {
    const calls = [];
    global.fetch = jest.fn((url, options) => {
      calls.push({ url: String(url), body: options?.body ? JSON.parse(options.body) : null });
      if (String(url).endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [{ session_id: "old-game" }] }));
      }
      if (String(url).endsWith("/coach/play/state/old-game")) {
        return Promise.resolve(response(state("old-game", "8/8/8/8/8/8/4K3/6k1 w - - 0 1")));
      }
      if (String(url).endsWith("/coach/play/start")) {
        return Promise.resolve(response({ success: true, session: session("practice-1"), current_fen: PRACTICE_FEN, is_player_turn: true }));
      }
      const made = extra(String(url));
      if (made) return made;
      if (String(url).includes("/geometry?")) return Promise.resolve(response({ plans: [] }));
      return Promise.resolve(response({}));
    });
    return calls;
  };

  test("does not resume the abandoned game over the position he asked for", async () => {
    withAbandonedGame();
    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();

    // The old game must not have loaded; the setup screen is what he sees.
    expect(container.querySelector("[data-testid='board-session']")).toBeNull();
    expect(container.querySelector("[data-testid='start-game']")).not.toBeNull();
  });

  test("never asks the server for the abandoned game's state", async () => {
    const calls = withAbandonedGame();
    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();

    expect(calls.some((c) => c.url.endsWith("/coach/play/state/old-game"))).toBe(false);
  });

  test("starts the game from that position, not from move one", async () => {
    const calls = withAbandonedGame();
    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    act(() => container.querySelector("[data-testid='start-game']").click());
    await flush();

    const start = calls.find((c) => c.url.endsWith("/coach/play/start"));
    expect(start).toBeDefined();
    expect(start.body.starting_fen).toBe(PRACTICE_FEN);
    expect(start.body.practice_mode).toBe(true);
    expect(start.body.source_game_id).toBe("game-77");
  });

  test("survives the double mount a click through the app causes", async () => {
    // ProtectedRoute still has isResolved=true from the previous route, so it
    // renders this page once, then its own effect flips isResolved to false,
    // swaps in the loading state, and mounts the page again once /auth/me
    // returns. Reading-and-deleting the stash meant the first, discarded
    // mount ate it. Verified in a real browser against the live site on
    // 2026-12-04: after a client-side navigation the key was already gone and
    // the ordinary "let's play a game" setup was on screen.
    const calls = withAbandonedGame();

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    // The throw-away first mount.
    await act(async () => root.render(<div />));
    await flush();
    // The real one.
    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();

    act(() => container.querySelector("[data-testid='start-game']").click());
    await flush();

    const start = calls.filter((c) => c.url.endsWith("/coach/play/start")).pop();
    expect(start).toBeDefined();
    expect(start.body.starting_fen).toBe(PRACTICE_FEN);
    expect(start.body.practice_mode).toBe(true);
  });

  test("keeps the stashed position until the replay actually starts", async () => {
    withAbandonedGame();
    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();

    // Still there while the setup screen is up -- a remount must not lose it.
    expect(sessionStorage.getItem("practice_position")).not.toBeNull();

    act(() => container.querySelector("[data-testid='start-game']").click());
    await flush();

    // Spent, so a later ordinary visit cannot replay it by accident.
    expect(sessionStorage.getItem("practice_position")).toBeNull();
  });

  test("an ordinary visit still resumes the game he left", async () => {
    // The exemption must be narrow: without ?mode=practice, coming back to
    // the page has to put him back in the game he was playing.
    mockSearchParams = new URLSearchParams();
    window.history.replaceState({}, "", "/play-with-coach");
    sessionStorage.clear();
    withAbandonedGame();

    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();

    expect(container.querySelector("[data-testid='board-session']").textContent).toBe("old-game");
  });
});

describe("clock practice starts as a plain game", () => {
  // Mohit, 18 Dec: a clock position starts in "play". The free plan allows
  // one coached game a day and a clock run is several positions, so in
  // "coach" mode the second position hit the daily limit. The practice card
  // grades the move itself, so the run needs no coach.
  let container;
  let root;

  const CLOCK_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
  const AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockSearchParams = new URLSearchParams("mode=practice&clock=1");
    window.history.replaceState({}, "", "/play-with-coach?mode=practice&clock=1");
    sessionStorage.clear();
    mockHandleStartLesson.mockReset();
    mockEvaluateMove.mockReset();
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
    window.history.replaceState({}, "", "/");
    delete global.fetch;
    jest.restoreAllMocks();
  });

  const flush = async () => {
    await act(async () => {
      for (let i = 0; i < 24; i += 1) await Promise.resolve();
    });
  };

  const withClockPositions = () => {
    const calls = [];
    global.fetch = jest.fn((url, options) => {
      const u = String(url);
      calls.push({ url: u, body: options?.body ? JSON.parse(options.body) : null });
      if (u.endsWith("/coach/play/clock-practice")) {
        return Promise.resolve(response({
          positions: [{
            position_id: "pos-1",
            fen: CLOCK_FEN,
            to_move: "white",
            game_id: "game-9",
            topic_key: "time_management",
            time_control: "1+0",
            seconds: 20,
          }, {
            position_id: "pos-2",
            fen: CLOCK_FEN,
            to_move: "white",
            game_id: "game-10",
            topic_key: "time_management",
            time_control: "1+0",
            seconds: 20,
          }],
        }));
      }
      if (u.endsWith("/coach/play/active")) {
        return Promise.resolve(response({ active_sessions: [] }));
      }
      if (u.endsWith("/coach/play/start")) {
        return Promise.resolve(response({
          session: { ...session("clock-1"), game_mode: "play" },
          current_fen: CLOCK_FEN,
          is_player_turn: true,
        }));
      }
      if (u.endsWith("/coach/play/move")) {
        return Promise.resolve(response({
          current_fen: AFTER_E4,
          awaiting_coach: false,
          game_over: false,
        }));
      }
      if (u.endsWith("/coach/play/clock-practice/attempt")) {
        return Promise.resolve(response({ recorded: true }));
      }
      if (u.includes("/geometry?")) return Promise.resolve(response({ plans: [] }));
      return Promise.resolve(response({}));
    });
    return calls;
  };

  test("asks the server for a plain game, not a coached one", async () => {
    const calls = withClockPositions();
    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();

    const start = calls.find((c) => c.url.endsWith("/coach/play/start"));
    expect(start).toBeDefined();
    expect(start.body).toMatchObject({
      game_mode: "play",
      starting_fen: CLOCK_FEN,
      practice_mode: true,
      clock_practice: true,
      time_control: "1+0",
    });
  });

  test("commits his move at once and still grades it as a clock try", async () => {
    const calls = withClockPositions();
    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();

    act(() => container.querySelector("[data-testid='make-e4']").click());
    await flush();

    // No "are you sure?" pause: that would tell him whether the move was safe.
    expect(mockEvaluateMove).not.toHaveBeenCalled();
    expect(mockHandleFlowUserMove).not.toHaveBeenCalled();
    expect(calls.some((c) => c.url.endsWith("/coach/play/move"))).toBe(true);
    const attempt = calls.find((c) => c.url.endsWith("/coach/play/clock-practice/attempt"));
    expect(attempt).toBeDefined();
    expect(calls.some((c) => c.url.endsWith("/coach/play/practice-attempt"))).toBe(false);
  });

  test("after a clock position ends in mate, the next position takes moves", async () => {
    const calls = withClockPositions();
    const plain = global.fetch.getMockImplementation();
    let moves = 0;
    global.fetch.mockImplementation((url, options) => {
      if (String(url).endsWith("/coach/play/move")) {
        moves += 1;
        calls.push({ url: String(url), body: null });
        // The first move ends the game, as a mate would.
        return Promise.resolve(response(moves === 1
          ? { current_fen: AFTER_E4, game_over: true, result: "win" }
          : { current_fen: AFTER_E4, awaiting_coach: false, game_over: false }));
      }
      return plain(url, options);
    });
    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();
    act(() => container.querySelector("[data-testid='make-e4']").click());
    await flush();
    expect(moves).toBe(1);

    await act(async () => container.querySelector("[data-testid='clock-next']").click());
    await flush();
    act(() => container.querySelector("[data-testid='make-e4']").click());
    await flush();

    expect(calls.filter((c) => c.url.endsWith("/coach/play/start"))).toHaveLength(2);
    expect(moves).toBe(2);
  });

  test("an ordinary replay of a position is still a coached game", async () => {
    mockSearchParams = new URLSearchParams("mode=practice");
    window.history.replaceState({}, "", "/play-with-coach?mode=practice");
    sessionStorage.setItem(
      "practice_position",
      JSON.stringify({ fen: CLOCK_FEN, userColor: "white", source: "coach_file", gameId: "game-77" }),
    );
    const calls = withClockPositions();
    await act(async () => root.render(<CoachPlay user={{ user_id: "student-1" }} />));
    await flush();
    await act(async () => container.querySelector("[data-testid='start-game']").click());
    await flush();

    const start = calls.find((c) => c.url.endsWith("/coach/play/start"));
    expect(start.body.game_mode).toBe("coach");
    expect(start.body.clock_practice).toBeUndefined();
  });
});
