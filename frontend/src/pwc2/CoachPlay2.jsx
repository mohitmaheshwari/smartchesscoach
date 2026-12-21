/**
 * CoachPlay — Main "Play with Coach" page
 *
 * This file is the orchestrator that holds all state and logic.
 * Rendering is delegated to:
 *   - CoachPlaySetup  (pre-game screen)
 *   - CoachPlayBoard  (left: board + eval + controls)
 *   - CoachPlaySidebar (right: coaching panels)
 */

import { useState, useEffect, useLayoutEffect, useCallback, useRef } from "react";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Chess } from "chess.js";
import { motion } from "framer-motion";
import { navFade, fadeInUp } from "@/lib/motion";
import { coachPlayFocusRule } from "@/lib/coachingContext";
import { nextLessonPrompt } from "@/lib/teachingLessonPrompt";
import { API } from "@/App";
import Layout from "@/components/Layout";
import { toast } from "sonner";
import { Target } from "lucide-react";
import { PostGameStreakResult } from "@/components/streak";
import EnforcementCheckboxModal from "@/components/coach-play/EnforcementCheckboxModal";
import CoachPlaySetup from "@/components/coach/CoachPlaySetup";
import CoachPlayBoard from "./CoachPlayBoard";
import CoachPlaySidebar from "@/components/coach/CoachPlaySidebar";
import UnifiedCoachPanel from "./UnifiedCoachPanel";
import CoachChat from "./CoachChat";
import useTeachingMode from "@/hooks/useTeachingMode";
import usePlayerData from "@/hooks/usePlayerData";
import useGuardian from "@/hooks/useGuardian";
import { isOnAuthoredLine } from "@/pages/openingLineGuard";
import { playBlunder } from "@/lib/chessSounds";  // moves are heard by LichessBoard itself
import useStockfishEval from "@/hooks/useStockfishEval";
import { INTERACTION_STATES, CLOCK_STATES } from "@/coachFlow";
import useCoachFlow from "./useCoachFlow";
import ActiveCoachingCard from "@/components/coach/ActiveCoachingCard";
import ActiveCoachStrip from "@/components/coach/ActiveCoachStrip";
import OpeningPracticeCard from "@/components/coach/OpeningPracticeCard";
import StartDoor from "./StartDoor";
import useRoomFonts from "./useRoomFonts";
import OpeningLessonRoom from "./OpeningLessonRoom";
import { openingToLearn } from "./openingToLearn";
import { openingPracticeFromSearch } from "@/lib/openingPractice";
import CoachTimelinePanel from "@/components/coach/CoachTimelinePanel";
import CommentaryPanel from "@/components/coach/CommentaryPanel";
import PredictMovePanel from "@/components/coach/PredictMovePanel";
import RateMovePanel from "@/components/coach/RateMovePanel";
import "@/styles/pwc-theme.css";
import "./pwc-room.css";
import { applyOf } from "./applyRow";

// KILL-SWITCHES (2026-06-11): the "withhold the reveal after /move applied it" approach LEAKS — the
// coach move shows on the board + in the COACH PLAYED sidebar while the panel still asks you to predict
// it. The reveal must be deferred at the SOURCE (the /move flow), not withheld after. Disabled until
// that rework lands. Flip to true only after the deferred-at-source fix is verified.
// How long the setup screen will wait on /coach/play/experience before it
// renders the legacy setup anyway. Measured 2026-12-08: that endpoint answers
// in 0.09-0.10s, so this never fires in normal operation -- it exists so a
// slow or hanging read cannot hold back the coach's practice card.
const EXPERIENCE_WAIT_BUDGET_MS = 1200;

const PREDICT_MOVE_ENABLED = true;  // re-enabled with the defer-at-source fix (coach move not applied
                                    // until you guess, so nothing leaks).
const RATE_MOVE_ENABLED = true;     // ON 2026-07-14 (W4): verified fail-open live; self-grades now feed
                                    // the calibration insight (/coach/play/rate-move/calibration) shown
                                    // on /progress — the student model's first read consumer.
// A clock-practice position as this page's practice state.
function clockPracticePosition(p) {
  return {
    fen: p.fen,
    userColor: p.to_move || "white",
    source: "clock_practice",
    gameId: p.game_id || null,
    objectiveKey: p.topic_key || "time_management",
    positionId: p.position_id,
    question: p.question || null,
    timeControl: p.time_control,
    seconds: p.seconds,
    theirSeconds: p.their_seconds ?? null,
    clock: true,
  };
}

// One in-flight clock-practice request at a time, shared by both mounts of
// this page (it mounts twice on a client-side arrival).
let pendingClockPractice = null;
function sharedClockPracticeRequest() {
  if (!pendingClockPractice) {
    pendingClockPractice = fetch(`${API}/coach/play/clock-practice`, { credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .finally(() => {
        pendingClockPractice = null;
      });
  }
  return pendingClockPractice;
}

const THINKING_MESSAGES = [
  "Studying your move...",
  "Looking at the board...",
  "Working out the reply...",
  "Checking the candidates...",
];

const CoachPlay = ({ user, onPlayLichess }) => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const boardRef = useRef(null);
  const resumeSessionRef = useRef(null);
  const checkActiveSessionRef = useRef(null);
  const startGameRef = useRef(null);
  const handleStartLessonRef = useRef(null);
  const pollCoachMessagesRef = useRef(null);
  const currentSessionIdRef = useRef(null);
  const resumeRequestRef = useRef(0);
  const startRequestRef = useRef(0);
  const sessionLifecycleRequestRef = useRef(0);
  const executeMoveRef = useRef(null);
  const pollTimerRef = useRef(null);
  const pollFnRef = useRef(null);
  const eventSourceRef = useRef(null);
  const coachResponsePollGenerationRef = useRef(0);
  const coachResponsePollAbortRef = useRef(null);
  const unifiedSetupTrackedRef = useRef(false);
  const unifiedFirstMoveTrackedRef = useRef(false);

  const invalidateCoachResponsePoll = useCallback(() => {
    coachResponsePollGenerationRef.current += 1;
    coachResponsePollAbortRef.current?.abort();
    coachResponsePollAbortRef.current = null;
    if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
    pollTimerRef.current = null;
    pollFnRef.current = null;
  }, []);

  // Read opening and focus from URL query params
  const openingFromUrl = searchParams.get("opening");
  const focusFromUrl = searchParams.get("focus");
  const geometryFocusFromUrl = searchParams.get("geometry_focus");
  // From Home 2's "Play a game": the key of the lesson it just taught. The
  // server checks it against Home 2's list and supplies the words.
  const homeLessonFromUrl = searchParams.get("lesson");
  // From today's Apply row (HOME_AND_MY_COACH piece 6): the row and its day.
  // The server checks them against the day plan and ticks the row when this
  // game ends. `from=my-coach` keeps the way back through the game.
  const applyFromUrl = applyOf(searchParams);
  const fromMyCoach = searchParams.get("from") === "my-coach";
  // Deep-link from the Lab "Practice the <trap>" CTA — auto-launch that trap lesson.
  const trapFromUrl = searchParams.get("trap");
  // Deep-link from "Play from here" on Learn/Home — replay one position out of
  // his own games. Read from the URL rather than from practiceMode state,
  // because the active-session check below runs before that state is set.
  const practiceFromUrl = searchParams.get("mode") === "practice";
  // An opening lesson on this board, before any game starts.
  const lessonFromUrl = searchParams.get("mode") === "lesson" ? searchParams.get("lesson") : null;
  const [openingLesson, setOpeningLesson] = useState(() => (lessonFromUrl ? {
    key: lessonFromUrl,
    color: searchParams.get("color"),
    objective: searchParams.get("objective"),
  } : null));
  const choosingOpeningRef = useRef(false);
  const [startAfterLesson, setStartAfterLesson] = useState(false);
  // The game this URL names. `actuallyStartGame` stamps ?session=<id> into the
  // address bar the moment a game starts, so a reload, a bookmark or a link
  // the student sends himself names one specific game. Honoured below.
  const sessionFromUrl = searchParams.get("session");

  // Session state
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(false);
  const [gameStarted, setGameStarted] = useState(false);
  const [experienceConfig, setExperienceConfig] = useState(null);
  const [experienceLoading, setExperienceLoading] = useState(true);
  const [unifiedHelp, setUnifiedHelp] = useState(null);
  const [unifiedHelpLoading, setUnifiedHelpLoading] = useState(false);
  // The coach's answer to "What should I look for here?", about one position.
  const [spokenAnswer, setSpokenAnswer] = useState(null);
  const unifiedExperience = (
    session?.experience_version === "unified_v1"
    || (!gameStarted && experienceConfig?.experience_version === "unified_v1")
  );

  useRoomFonts(unifiedExperience);

  useEffect(() => {
    setUnifiedHelp(null);
    setUnifiedHelpLoading(false);
    setSpokenAnswer(null);
  }, [session?.session_id]);

  // Which setup variant to render. This read gates the whole setup screen,
  // the coach's practice card included, so two things matter: it must happen
  // once, and it must never be the reason the student is left looking at a
  // spinner.
  //
  // It used to abort itself on cleanup, so the dev double-mount threw away a
  // request already in flight and issued a second one. Measured 2026-12-08:
  // the endpoint answers in 0.09-0.10s and returns experience_version
  // "legacy", so the wasted round trip bought nothing at all.
  // The request is held in a ref rather than guarded by a boolean, so it is
  // issued once while every mount still subscribes to its result. A plain
  // "already fetched, return early" guard is wrong here: the second mount
  // would skip the effect and nothing would ever clear the loading flag,
  // leaving the student on the spinner for good.
  const experienceReadRef = useRef(null);
  useEffect(() => {
    let ignore = false;
    if (!experienceReadRef.current) {
      experienceReadRef.current = fetch(`${API}/coach/play/experience`, {
        credentials: "include",
      }).then((response) => (response.ok ? response.json() : null));
    }
    // Falling back to the legacy setup is already what a failed read does.
    // A read that has not answered in time is the same situation, so treat
    // it the same way instead of waiting indefinitely.
    const fallback = setTimeout(() => {
      if (!ignore) setExperienceLoading(false);
    }, EXPERIENCE_WAIT_BUDGET_MS);
    experienceReadRef.current
      .then((data) => {
        if (!ignore && data) setExperienceConfig(data);
      })
      .catch((error) => {
        if (!ignore) {
          console.warn("[CoachPlay] Experience preload failed; using legacy setup.", error);
        }
      })
      .finally(() => {
        clearTimeout(fallback);
        if (!ignore) setExperienceLoading(false);
      });
    return () => {
      ignore = true;
      clearTimeout(fallback);
    };
  }, []);

  useEffect(() => {
    if (
      experienceConfig?.experience_version !== "unified_v1"
      || gameStarted
      || unifiedSetupTrackedRef.current
    ) return;
    unifiedSetupTrackedRef.current = true;
    const entrySource = trapFromUrl
      ? "trap"
      : geometryFocusFromUrl
        ? "geometry"
        : openingFromUrl
          ? "opening"
          : focusFromUrl
            ? "focus"
            : "direct";
    track(ANALYTICS_EVENTS.PWC_UNIFIED_SETUP_VIEWED, {
      experience_version: "unified_v1",
      entry_source: entrySource,
    });
  }, [
    experienceConfig?.experience_version,
    gameStarted,
    trapFromUrl,
    geometryFocusFromUrl,
    openingFromUrl,
    focusFromUrl,
  ]);

  useLayoutEffect(() => {
    const sessionId = session?.session_id || null;
    invalidateCoachResponsePoll();
    currentSessionIdRef.current = sessionId;
    // A session replacement invalidates any state request still in flight.
    resumeRequestRef.current += 1;
    return () => {
      if (currentSessionIdRef.current === sessionId) {
        currentSessionIdRef.current = null;
        resumeRequestRef.current += 1;
      }
    };
  }, [session?.session_id, invalidateCoachResponsePoll]);

  // Board state
  const [currentFen, setCurrentFen] = useState("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
  const [boardOrientation, setBoardOrientation] = useState("white");
  const [lastMove, setLastMove] = useState(null);
  const [userLastMoveSquare, setUserLastMoveSquare] = useState(null); // persists after coach moves
  const [coachLastMoveSquare, setCoachLastMoveSquare] = useState(null);
  const [isPlayerTurn, setIsPlayerTurn] = useState(true);
  const [coachingLocked, setCoachingLocked] = useState(false); // board locked until student responds to coaching

  // Game settings
  const [gameMode, setGameMode] = useState("coach"); // "coach" | "play" — coach has captions, play is just chess
  const [evidenceMode, setEvidenceMode] = useState("practice_assisted");
  const [selectedColor, setSelectedColor] = useState("white");
  const [selectedOpening, setSelectedOpening] = useState(openingFromUrl || null);
  const [guidedMode, setGuidedMode] = useState(true); // true = Guide Me, false = I Know It
  const [activeBranch, setActiveBranch] = useState(null); // current variation being taught
  const [allBranches, setAllBranches] = useState(null); // all available branches {key: {name, branch_move, ideas}}
  const [branchPoint, setBranchPoint] = useState(null); // ply where branches diverge
  const [openingTraps, setOpeningTraps] = useState([]); // traps for current opening

  // Sync opening from URL when navigating from Progress page
  useEffect(() => {
    if (openingFromUrl && !gameStarted) {
      setSelectedOpening(openingFromUrl);
    }
  }, [openingFromUrl, gameStarted]);

  // ─── SSE: push notifications for coach events ────────────────────────
  // Opens a single EventSource per session. On `coach_turn_ready` or `game_over`,
  // cancels the safety-net poll timer and triggers an immediate state fetch.
  // If SSE fails (bad Nginx config, mobile network), the 2s safety poll still
  // catches up — the UI degrades gracefully, it doesn't hang.
  useEffect(() => {
    const sessionId = session?.session_id;
    if (!sessionId) return;
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }

    let es;
    try {
      es = new EventSource(`${API}/coach/play/events/${sessionId}`, { withCredentials: true });
    } catch {
      return;
    }
    eventSourceRef.current = es;

    es.addEventListener("message", (e) => {
      try {
        const evt = JSON.parse(e.data);
        if (evt.type === "coach_turn_ready" || evt.type === "game_over" || evt.type === "coach_turn_failed") {
          if (pollTimerRef.current) {
            clearTimeout(pollTimerRef.current);
            pollTimerRef.current = null;
          }
          if (pollFnRef.current) {
            pollFnRef.current();
          }
        }
      } catch {}
    });

    es.addEventListener("error", () => {
      // EventSource auto-reconnects; safety poll covers us meanwhile.
    });

    return () => {
      es.close();
      if (eventSourceRef.current === es) eventSourceRef.current = null;
    };
  }, [session?.session_id]);

  const [timeControl, setTimeControl] = useState("15+10");
  const [coachingMode, setCoachingMode] = useState("intermediate"); // "beginner" | "intermediate" | "advanced"
  
  // Timer state
  const [moveStartTime, setMoveStartTime] = useState(null);
  
  // Game over state
  const [gameOver, setGameOver] = useState(false);
  const [gameResult, setGameResult] = useState(null);
  const [summary, setSummary] = useState(null);
  const [cprResult, setCprResult] = useState(null);
  const [playerIdentity, setPlayerIdentity] = useState(null);

  // ─── Resync on tab becoming visible again ────────────────────────────
  // Long-running tabs can have their poll timers throttled or their SSE
  // connection silently die (backgrounded tab, network blip, mobile OS
  // suspending the page) with no visible error — the board then shows a
  // stale position until the user manually reloads. Re-fetch the real
  // state via the same resumeSession() path used on initial load
  // whenever the tab regains focus, so a refresh is never required.
  useEffect(() => {
    const sessionId = session?.session_id;
    if (!sessionId || gameOver) return;
    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        resumeSessionRef.current?.(sessionId);
      }
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => document.removeEventListener("visibilitychange", handleVisibility);
  }, [session?.session_id, gameOver]);

  // ─── Periodic staleness check, independent of poll/SSE ────────────────
  // The move-triggered poll + SSE push can drift out of sync with the
  // server WHILE the tab stays continuously focused, not just when
  // backgrounded — reported live: a legal move kept getting rejected
  // because the client's position no longer matched reality, with no
  // tab-switch involved to trigger the visibility-resync above. This
  // check doesn't depend on the poll/SSE machinery at all: every few
  // seconds, cheaply compare the server's real move count to what's
  // on screen, and only force a full resync if they've actually
  // diverged — avoids disruptive re-renders during normal, in-sync play.
  useEffect(() => {
    const sessionId = session?.session_id;
    if (!sessionId || gameOver) return;
    const localMoveCount = session?.move_history?.length ?? null;
    const interval = setInterval(async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const res = await fetch(`${API}/coach/play/state/${sessionId}`, { credentials: "include" });
        if (currentSessionIdRef.current !== sessionId) return;
        if (!res.ok) return;
        const data = await res.json();
        if (currentSessionIdRef.current !== sessionId) return;
        // The coach's own moment for this session's objective. It arrives on
        // this read rather than a channel of its own, so watching the game
        // costs no extra request. Never clears a moment the student is
        // currently answering.
        if (data.session_moment !== undefined) {
          setSessionMoment((prev) => {
            const incoming = data.session_moment;
            if (!incoming) return prev && prev.answered ? prev : null;
            if (prev && prev.decision_id === incoming.decision_id) return prev;
            // The coach may ask him to show the line instead of describing
            // it. Hand him the board from the position he moved from.
            if (incoming.input_mode === "board" && incoming.fen_before) {
              setMomentLine({ startFen: incoming.fen_before,
                              fen: incoming.fen_before, moves: [] });
            }
            // A coach who speaks from behind a collapsed sheet is not
            // speaking. On a phone the card sits in the peek strip and the
            // reply was cut off mid-sentence with its button out of reach.
            //
            // EXCEPT when the coach asked him to play the line: on a phone the
            // open sheet covers the board, so opening it would hide the very
            // thing he was just asked to use. Measured 2026-12-09 at 390x844 --
            // the drag landed on the card and the line stayed empty.
            if (incoming.input_mode !== "board") {
              setCoachSheetOpen(true);
            }
            return incoming;
          });
        }
        if (data.session_objective !== undefined) {
          setSessionObjective(data.session_objective || null);
        }
        const realMoveCount = data.session?.move_history?.length;
        // Self-heal the turn/position flags on every tick, not only when the
        // move count diverges.
        //
        // This poll already holds the server's authoritative is_player_turn,
        // current_fen and game_over -- and used to throw all three away,
        // acting only on a move-count difference. On a fresh game both counts
        // are 0, so nothing ever fired, and if the client had loaded with a
        // stale/false isPlayerTurn the board stayed permanently unresponsive:
        // every click hit the silent `return false` in makeMove, no request
        // was ever sent, and the user saw a dead board with no error.
        // Observed live 2026-09-08 on a 0-move session (HAR: 23 requests in
        // 23s, zero POST /move, while /state kept returning
        // is_player_turn: true).
        //
        // Applying what we already fetched costs nothing and makes the board
        // recover within one tick from ANY cause of a stale flag.
        if (typeof data.is_player_turn === "boolean") {
          setIsPlayerTurn((prev) => (
            prev === data.is_player_turn ? prev : data.is_player_turn
          ));
        }
        if (typeof data.game_over === "boolean") {
          setGameOver((prev) => (prev === data.game_over ? prev : data.game_over));
        }
        const serverFen = data.current_fen || data.session?.current_fen;
        if (serverFen) {
          setCurrentFen((prev) => (prev ? prev : serverFen));
        }

        if (typeof realMoveCount === "number" && realMoveCount !== localMoveCount) {
          resumeSessionRef.current?.(sessionId);
        }
      } catch { /* best-effort — never break the game */ }
    }, 5000);
    return () => clearInterval(interval);
  }, [session?.session_id, gameOver, session?.move_history?.length]);

  // Evaluation state for eval bar
  const [evaluation, setEvaluation] = useState({ score: 0.0, mate_in: null });

  // Pre-game focus rule
  const [focusRule, setFocusRule] = useState(null);
  const [showFocusBanner, setShowFocusBanner] = useState(false);

  // Premium upsell — set when /coach/play/start returns 402 (Free tier
  // has used today's allowed PwC session). Renders the upgrade modal
  // so the user gets a clear path forward instead of an error toast.
  const [upgradeInfo, setUpgradeInfo] = useState(null);

  // SSE (push-based coach notifications) — replaces the old 300ms poll.
  // pollTimerRef holds the safety-net setTimeout handle so the SSE handler
  // can cancel it and trigger the next poll tick immediately.
  // ?trap= deep-link guards (each step fires once)
  const trapGameStartRef = useRef(false);
  const trapLessonStartRef = useRef(false);
  // Stash the latest user-move client eval (browser WASM) so the caption call can
  // use it and skip the server recompute. Holds {fenBefore, san, promise}.
  const clientEvalRef = useRef(null);
  
  // Practice mode state (from Lab alternate timeline)
  const [practiceMode, setPracticeMode] = useState(false);
  const [practicePosition, setPracticePosition] = useState(null);
  // Is the opening card speaking? One coach voice at a time (2026-12-09).
  const [openingVoice, setOpeningVoice] = useState(null);

  // Objective -> practice (docs/objective_practice_connection_scope.md).
  // The coach picks a position from the student's own games for the
  // objective they are actually on, and grades the one move it is about.
  // `null` until the read answers; `has_practice: false` is a real answer and
  // means no card is shown rather than a card with nothing behind it.
  const [practiceSuggestion, setPracticeSuggestion] = useState(null);
  const [practiceVerdict, setPracticeVerdict] = useState(null);
  // What this game is about, and the coach's moment on it. Both arrive on
  // the state poll the page already runs.
  const [sessionObjective, setSessionObjective] = useState(null);
  const [sessionMoment, setSessionMoment] = useState(null);
  const [momentReplying, setMomentReplying] = useState(false);
  // When the coach asks him to PLAY the line he had in mind, the board becomes
  // his line rather than the game for a moment. Nothing answers back: both
  // sides are his, because what we are trying to learn is the reply HE
  // expected. The real game position is untouched and is restored after.
  const [momentLine, setMomentLine] = useState(null);

  // The student answers the coach, in whatever form the coach offered: his own
  // words, a line played out, one of the choices the coach wrote for THIS
  // position, or nothing at all. All four go to the same reader, which is why
  // there is one function and not four.
  const answerSessionMoment = useCallback(async (answer) => {
    const sessionId = session?.session_id;
    if (!sessionId || !sessionMoment || momentReplying) return;
    setMomentReplying(true);
    // Give the board back the moment he has answered, not when the coach
    // finishes. A reply can take tens of seconds and he must never be held at
    // a demonstration position waiting for it -- it is his game, and the
    // answer lands in the card whenever it arrives.
    setMomentLine(null);
    try {
      const res = await fetch(`${API}/coach/play/session-moment/respond`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          decision_id: sessionMoment.decision_id,
          text: answer?.text || "",
          moves: answer?.moves || [],
          option: answer?.option || "",
          skipped: !!answer?.skipped,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        setSessionMoment((prev) => (prev ? {
          ...prev,
          answered: true,
          answeredWith: data.answered_with,
          followUp: data.coach_said || "",
          // The coach may keep the conversation going rather than close it.
          followUpMode: data.input_mode || "none",
          followUpOptions: data.options || [],
        } : prev));
        // Give him the real game position back.
        setMomentLine(null);
        // He has finished with the board, so the sheet may have it now. During
        // a board question it is deliberately left closed (the open sheet
        // covers the board on a phone); once he has answered, the reply is the
        // thing to show, and a half-open sheet clips it mid-sentence.
        setCoachSheetOpen(true);
      }
    } catch {
      /* the student is mid-game; a failed reply must never block the board */
    } finally {
      setMomentReplying(false);
    }
  }, [session?.session_id, sessionMoment, momentReplying]);

  const dismissSessionMoment = useCallback(() => {
    setSessionMoment(null);
    setMomentLine(null);
  }, []);

  // Take back the last move of the line he is showing.
  const undoMomentLineMove = useCallback(() => {
    setMomentLine((prev) => {
      if (!prev || !prev.moves.length) return prev;
      const moves = prev.moves.slice(0, -1);
      const replay = new Chess(prev.startFen);
      moves.forEach((san) => {
        try { replay.move(san); } catch { /* the line was already legal */ }
      });
      return { ...prev, fen: replay.fen(), moves };
    });
  }, []);
  const practiceGradedRef = useRef(false);
  // The coach stopped a move before the practice move was made, so whatever
  // is played next was not found without help.
  const practiceWarnedRef = useRef(false);

  // Chat state (replaces popup modal)
  const [chatMessages, setChatMessages] = useState([]);
  const [chatInput, setChatInput] = useState("");
  const [chatOpen, setChatOpen] = useState(false);
  const [isSendingChat, setIsSendingChat] = useState(false);
  const [feedbackMessage, setFeedbackMessage] = useState(null);
  const [feedbackType, setFeedbackType] = useState("");
  const [feedbackComment, setFeedbackComment] = useState("");
  const [feedbackCorrectPattern, setFeedbackCorrectPattern] = useState("");
  const chatEndRef = useRef(null);
  const pollIntervalRef = useRef(null);

  // NEW: Visual move hints state
  const [moveHints, setMoveHints] = useState([]);
  
  // ── Hooks: Teaching, Player Data, Guardian ──
  const teaching = useTeachingMode({
    session: unifiedExperience ? null : session,
    currentFen,
    setChatMessages,
    setCurrentFen,
    setCurrentInsight: (v) => setCurrentInsight(v),
    newGameFn: () => newGame(),
    startGameFn: () => startGame(),
  });

  const playerData = usePlayerData({
    user,
    session: unifiedExperience ? null : session,
    gameOver: unifiedExperience ? false : gameOver,
    selectedColor,
  });

  const handleCancelRestore = useCallback((originalFen) => {
    setCurrentFen(originalFen);
    setLastMove(null);
    setIsPlayerTurn(true);
    if (boardRef.current?.setPosition) {
      boardRef.current.setPosition(originalFen);
    }
  }, []);

  const guardian = useGuardian({
    session: unifiedExperience ? null : session,
    onCancelRestore: handleCancelRestore,
  });

  // Coach Flow — pending move, hold states, clock commit, timeline
  const coachFlow = useCoachFlow({
    session,
    userRating: session?.coaching_rating || session?.user_rating || 1200,
    gameMode,
    experienceVersion: session?.experience_version || "legacy",
  });
  const {
    setOpeningGuidance: setFlowOpeningGuidance,
    setTrapWarning: setFlowTrapWarning,
    handleUserMove: handleFlowUserMove,
    isInHold: flowIsInHold,
    cancelPendingMove: cancelFlowPendingMove,
    pendingMove: flowPendingMove,
  } = coachFlow;

  // Destructure for backwards compatibility with existing code
  const {
    teachingOffer, setTeachingOffer,
    activeLesson, setActiveLesson,
    lessonInstruction, setLessonInstruction,
    lessonComplete, setLessonComplete,
    isInTeachingMode, setIsInTeachingMode,
    openingGuidance, setOpeningGuidance,
    inlineOpening, setInlineOpening,
    inlineTrap, setInlineTrap,
    coachIntroMessage, setCoachIntroMessage,
    curriculumFeedback, setCurriculumFeedback,
    lastCoachMoveSan, setLastCoachMoveSan,
    positionCoaching, setPositionCoaching,
    openingCorrectionCount, setOpeningCorrectionCount,
    handleStartLesson, handleSkipTeachingOffer, handleExitLesson,
    handleTeachingMove, resetTeachingState,
  } = teaching;

  const {
    pastGamesHistory, playerIdentityData,
    blundersThisGame, setBlundersThisGame,
    recentResults,
    showPreGameStreakPopup, setShowPreGameStreakPopup,
    showPostGameStreakResult, setShowPostGameStreakResult,
    postGameStreakResult,
    hasCastled, developedPieces,
    playerWeaknesses,
    showChecklist, setShowChecklist,
    hideEvalBar, setHideEvalBar,
    opportunitiesFound, setOpportunitiesFound,
    opportunitiesMissed, setOpportunitiesMissed,
    resetPlayerData,
  } = playerData;

  const {
    guardianIntervention, setGuardianIntervention,
    pendingMove,
    remainingInterventions, setRemainingInterventions,
    evaluateMove,
    cancelRiskyMove,
    setIntervention: setGuardianPending,
    clearIntervention: clearGuardian,
  } = guardian;
  
  // NEW: Real-time move feedback state
  // ── One verdict per move ─────────────────────────────────────────
  // The badge on the played square renders v5Coaching.severity, and THREE
  // code paths write v5Coaching for the same move: two from
  // /coach/play/v5/interactive-feedback and one from /coach/play/v5/feedback.
  // They do not all derive the verdict from the same numbers -- the
  // interactive path uses stored analysis when it exists and falls back to a
  // live quick eval when it does not -- so the square could read "inaccuracy"
  // and then "good" about two seconds later.
  //
  // Reported by Mohit 2026-09-24: "it showed inaccuracy first and then after 2
  // seconds showed as good, best in the position, this is so unpremium."
  //
  // The later writes still land: they carry the narrative, the question, the
  // arrows. Only the VERDICT is pinned, to whatever was decided first for that
  // exact move. The backend already intends this -- the interactive route
  // persists its evaluated facts so the coach phase "never needs a second
  // engine verdict" -- but nothing enforced it at the surface.
  const pinnedVerdictRef = useRef({ key: null, severity: null });

  const moveVerdictKey = (c) =>
    c && c.move_san ? `${c.fen_before || ""}|${c.move_san}` : null;

  const applyV5Coaching = useCallback((next) => {
    if (!next) {
      pinnedVerdictRef.current = { key: null, severity: null };
      setV5Coaching(next);
      return;
    }
    const key = moveVerdictKey(next);
    const pin = pinnedVerdictRef.current;
    if (key && pin.key === key && pin.severity && next.severity !== pin.severity) {
      console.log(
        "[V2-BOARD] verdict pinned:", pin.severity,
        "— ignoring later", next.severity, "for", key
      );
      setV5Coaching({ ...next, severity: pin.severity });
      return;
    }
    if (key && next.severity) {
      pinnedVerdictRef.current = { key, severity: next.severity };
    }
    setV5Coaching(next);
  }, []);

  const [moveFeedback, setMoveFeedback] = useState(null);
  const [loadingFeedback, setLoadingFeedback] = useState(false);
  
  // Board arrows for coaching visualization
  const [coachArrows, setCoachArrows] = useState([]);

  // PLAY MODE: Master override - always clear arrows in play mode.
  // Belt-and-suspenders alongside the render-time gate below (CoachPlayBoard's
  // coachArrows prop) — that gate is the authoritative fix; this just keeps
  // internal state consistent so a later mode switch doesn't show stale arrows.
  useEffect(() => {
    if (gameMode === "play") {
      setCoachArrows([]);
    }
  }, [gameMode]);
  // Coach geometry overlay (Phase 1) — living plan arrows for BOTH sides.
  // green = your plan, yellow = coach's plan, pale = latent line to watch.
  // Behind PWC_GEOMETRY_ARROWS: backend returns [] when off, so it's a no-op
  // by default. docs/coach_geometry_arrows_scope.md
  const [geometryPlans, setGeometryPlans] = useState([]);
  useEffect(() => {
    if (!gameStarted || isInTeachingMode || gameOver || !currentFen || gameMode === "play") return;
    let cancelled = false;
    const brushFor = (p) =>
      p.color === "green"
        ? (p.style === "dashed" ? "paleGreen" : "green")
        : (p.style === "dashed" ? "paleGrey" : "yellow");
    fetch(
      `${API}/coach/play/geometry?fen=${encodeURIComponent(currentFen)}&user_color=${selectedColor}`,
      { credentials: "include" }
    )
      .then((r) => (r.ok ? r.json() : { plans: [] }))
      .then((d) => {
        if (cancelled) return;
        const plans = d.plans || [];
        setGeometryPlans(plans);
        if (plans.length) {
          const tuples = plans.flatMap((p) =>
            (p.arrows || []).map(([f, t]) => [f, t, brushFor(p)])
          );
          setCoachArrows(tuples);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [currentFen, gameStarted, isInTeachingMode, gameOver, selectedColor, gameMode]);
  // Coach move explanation — shown after coach plays
  const [coachMoveExplanation, setCoachMoveExplanation] = useState(null);
  // Track last commentary observation titles to suppress repeats
  const lastObservationTitles = useRef(new Set());

  // Client-side opening guidance — no server dependency for arrows
  const [openingIdeas, setOpeningIdeas] = useState([]); // ALL move ideas from /start
  const [gamePly, setGamePly] = useState(0); // total half-moves played
  // V5 coaching state — hoisted up here from line ~441 because a useEffect
  // higher in this function listed v5Coaching as a dep, which threw
  // 'Cannot access yn before initialization' under Vite/Rollup minification.
  const [v5Coaching, setV5Coaching] = useState(null);
  const [geometryMoment, setGeometryMoment] = useState(null);

  // Client-side Stockfish (WASM) — computes the eval facts locally so PWC captions
  // route through the same central door as review with no server Stockfish call.
  // Falls back to the server-supplied eval when not ready/unavailable.
  // docs/pwc_client_eval_scope.md. Gated so it's a no-op until the WASM asset ships.
  const CLIENT_EVAL_ENABLED = process.env.REACT_APP_CLIENT_EVAL === "true";
  const { ready: sfReady, evalMove: sfEvalMove } = useStockfishEval();

  // Compute and show guidance arrow from local data
  useEffect(() => {
    if (!openingIdeas.length || !isPlayerTurn || gameOver || gameMode === "play") return;

    // Only guide while the board still matches the authored line. Without
    // this the arrow keeps pointing into a line nobody is playing.
    if (!isOnAuthoredLine(session?.move_history, openingIdeas)) {
      setCoachArrows([]);
      setFlowOpeningGuidance(null);
      return;
    }

    // The user's next move is at the current gamePly
    const idea = openingIdeas[gamePly];
    // The coach's last move (just played) is at gamePly - 1
    const coachIdea = gamePly > 0 ? openingIdeas[gamePly - 1] : null;

    if (idea?.arrow) {
      setCoachArrows([[idea.arrow[0], idea.arrow[1], "green"]]);
      // Update guidance for CommentaryPanel
      setFlowOpeningGuidance({
        opening_key: openingIdeas._key || "",
        move_idea: idea.idea,
        expected_move: idea.move,
        arrow: idea.arrow,
        coach_move_idea: coachIdea?.idea || null,
        coach_move: coachIdea?.move || null,
      });
    } else if (idea && !idea.arrow) {
      // User move exists but has no arrow (shouldn't happen for user moves, but handle it)
      setFlowOpeningGuidance({
        move_idea: idea.idea,
        expected_move: idea.move,
        arrow: null,
        coach_move_idea: coachIdea?.idea || null,
        coach_move: coachIdea?.move || null,
      });
      setCoachArrows([]);
    } else {
      // Past the teaching line — clear guidance
      setCoachArrows([]);
      setFlowOpeningGuidance(null);
    }
  }, [gamePly, openingIdeas, isPlayerTurn, gameOver, gameMode, session?.move_history, setFlowOpeningGuidance]);

  // Note: server-side guidance (coachFlow.openingGuidance) is used for CommentaryPanel text only.
  // Arrows are driven exclusively by client-side openingIdeas to avoid conflicts.

  // ─── Teaching-lesson hint arrow (2026-07-08) ─────────────────────────
  // When a trap or opening lesson is active AND the current instruction
  // is for the user's move, the backend attaches an `arrow: {from, to}`
  // to instruction (opening_teaching_integration._get_teaching_instruction).
  // Render it as a green arrow so the user sees exactly what to play,
  // instead of parsing SAN in their head. Clears the arrow when the
  // instruction becomes an opponent-auto-play or the lesson exits.
  useEffect(() => {
    if (!isInTeachingMode) return;
    const arrow = lessonInstruction?.arrow;
    if (arrow?.from && arrow?.to && lessonInstruction?.is_user_move) {
      setCoachArrows([[arrow.from, arrow.to, "green"]]);
    } else {
      setCoachArrows([]);
    }
  }, [lessonInstruction, isInTeachingMode]);

  // Auto-render candidate moves as arrows on the board, Lichess-style.
  // When v5Coaching surfaces candidate_moves (after a mistake), we
  // overlay all of them simultaneously with rank-varying colors:
  //   best → green (strongest, the engine's choice)
  //   2nd  → blue
  //   3rd+ → yellow
  // User can still click a single candidate in the panel to override
  // (setCoachArrows fires from the click handler, replacing this set).
  useEffect(() => {
    if (!v5Coaching || !currentFen || gameMode === "play") return;
    const candidates = v5Coaching.candidate_moves || [];
    if (candidates.length === 0) return;
    // Don't overlay during opening-curriculum teaching — the
    // single-line arrow set up by openingIdeas takes priority there.
    if (openingIdeas.length && gamePly < openingIdeas.length) return;

    try {
      const probe = new Chess(currentFen);
      const arrowTuples = [];
      const colors = ["green", "blue", "yellow"];
      // Sort: is_best first, then by order they came in
      const sorted = [...candidates].sort((a, b) => {
        if (a.is_best && !b.is_best) return -1;
        if (!a.is_best && b.is_best) return 1;
        return 0;
      });
      sorted.slice(0, 3).forEach((cand, i) => {
        if (!cand.move) return;
        try {
          // Reset probe and parse SAN to get from/to squares
          const probe2 = new Chess(currentFen);
          const moveObj = probe2.move(cand.move);
          if (moveObj && moveObj.from && moveObj.to) {
            arrowTuples.push([moveObj.from, moveObj.to, colors[i] || "yellow"]);
          }
        } catch (_e) {
          // Skip un-parseable candidates
        }
      });
      if (arrowTuples.length > 0) {
        setCoachArrows(arrowTuples);
      }
    } catch (_e) {
      // Ignore — fall back to whatever arrows were there
    }
  }, [v5Coaching, currentFen, openingIdeas.length, gamePly, gameMode]);

  // Opening line completion summary
  const [openingComplete, setOpeningComplete] = useState(null);

  // Detect when the teaching line is finished
  useEffect(() => {
    if (!openingIdeas.length || gameOver || openingComplete) return;
    if (gamePly >= openingIdeas.length && isPlayerTurn) {
      const playedTheLine = isOnAuthoredLine(session?.move_history, openingIdeas);
      // All teaching moves played — show summary
      const branchName = activeBranch?.name || selectedOpening || "opening";
      const otherBranches = allBranches
        ? Object.values(allBranches).filter(b => b.name !== activeBranch?.name).map(b => b.name)
        : [];

      // Get current eval from coachFlow or evaluation state
      const evalScore = evaluation?.score || 0;
      const evalText = evalScore > 150 ? "You have a clear advantage"
        : evalScore > 50 ? "You have a slight advantage"
        : evalScore < -50 ? "Black has a slight edge"
        : "The position is roughly equal";

      setOpeningComplete({
        branchName,
        evalText,
        evalScore,
        otherBranches,
        totalMoves: openingIdeas.length,
        // Reaching the end of the line does not mean it was followed: the
        // ply counter advances on ANY move. Ask the board.
        deviations: playedTheLine ? 0 : 1,
      });

      // Log to backend for mastery tracking
      if (session?.session_id) {
        fetch(`${API}/coach/play/opening-line-complete`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({
            session_id: session.session_id,
            opening_key: activeBranch?.key || selectedOpening,
            branch_key: activeBranch?.key || null,
            guided_mode: guidedMode,
            moves_total: openingIdeas.length,
            // Was reported as always-true, so mastery tracking recorded a
            // perfect opening for games that had left the line entirely.
            played_perfectly: playedTheLine,
          }),
        }).catch(() => {}); // fire-and-forget
      }

      // Clear teaching data — game continues freely
      setOpeningIdeas([]);
      setCoachArrows([]);
      setFlowOpeningGuidance(null);
    }
  }, [
    gamePly,
    openingIdeas,
    isPlayerTurn,
    gameOver,
    openingComplete,
    activeBranch?.key,
    activeBranch?.name,
    allBranches,
    evaluation?.score,
    guidedMode,
    selectedOpening,
    session?.session_id,
    // Read by isOnAuthoredLine to decide played_perfectly. Without it this
    // effect can report on a stale history and claim a clean line for a game
    // that deviated - the exact thing the guard exists to stop.
    session?.move_history,
    setFlowOpeningGuidance,
  ]);

  // Opening deviation state — shown when user plays wrong move
  const [openingDeviation, setOpeningDeviation] = useState(null);

  // Client-side trap detection — check if we're approaching a known trap
  useEffect(() => {
    if (!openingTraps.length || !openingIdeas.length || !isPlayerTurn || gameOver) return;
    // Build the moves played so far from openingIdeas[0..gamePly-1]
    const movesPlayed = openingIdeas.slice(0, gamePly).map(i => i.move);
    if (movesPlayed.length < 3) return; // too early

    for (const trap of openingTraps) {
      const setup = trap.setup_moves;
      // Check if current moves match the trap setup prefix
      const matchLen = Math.min(movesPlayed.length, setup.length);
      let matches = true;
      for (let i = 0; i < matchLen; i++) {
        if (movesPlayed[i]?.replace(/[+#]/g, "").toLowerCase() !== setup[i]?.replace(/[+#]/g, "").toLowerCase()) {
          matches = false;
          break;
        }
      }
      if (matches) {
        const remaining = setup.length - movesPlayed.length;
        if (remaining >= 0 && remaining <= 2) {
          // We're close to a trap — warn the user
          setFlowTrapWarning({
            trap_name: trap.name,
            warning: trap.explanation,
            refutation: trap.refutation,
            trap_move: trap.trap_move,
            remaining_moves: remaining,
          });
          return;
        }
      }
    }
    // No trap nearby — clear warning
    setFlowTrapWarning(null);
  }, [gamePly, openingTraps, openingIdeas, isPlayerTurn, gameOver, setFlowTrapWarning]);

  // V5 Coaching State - Unified with Lab
  // (v5Coaching itself is declared earlier — useEffect deps need it hoisted)
  const [acknowledgedConcepts, setAcknowledgedConcepts] = useState(new Set());
  const [preMoveTrap, setPreMoveTrap] = useState(null);
  const [fundamentalViolations, setFundamentalViolations] = useState([]);
  const [improvementProof, setImprovementProof] = useState(null);
  
  // Interactive Coaching State - Two-part dialogue (user move + coach move)
  const [interactiveCoaching, setInteractiveCoaching] = useState({
    userMoveCoaching: null,
    coachMoveCoaching: null
  });
  
  // Behavioral Coaching State - Smart Coach habits feedback
  const [behavioralCoaching, setBehavioralCoaching] = useState(null);
  
  // Clean UX State
  const [currentInsight, setCurrentInsight] = useState(null);
  const [isCoachThinking, setIsCoachThinking] = useState(false);
  const [activeTrapAlert, setActiveTrapAlert] = useState(null);
  const [cleanUIMode, setCleanUIMode] = useState(true);
  // Mobile coach bottom-sheet: collapsed peek (board owns the screen) vs expanded.
  // Ignored at >=1024px where the coach is a static side column.
  const [coachSheetOpen, setCoachSheetOpen] = useState(false);

  // After a real loss the coach offers the move back, once (take_back in the
  // state read). "Play on" puts the offer away.
  const [takeBackBusy, setTakeBackBusy] = useState(false);
  const [takeBackDeclined, setTakeBackDeclined] = useState(null);
  const [tookBackTo, setTookBackTo] = useState(null);
  const takeBack = (
    unifiedExperience && isPlayerTurn && !gameOver
    && session?.take_back?.fen === currentFen
    && takeBackDeclined !== session.session_id
  ) ? session.take_back : null;

  // On phones the coach is a collapsed bottom sheet. A verified warning is
  // an explicit choice that blocks the previewed move, so reveal that choice
  // immediately instead of leaving it clipped behind the peek state.
  // A clock position is the exception: its answer rides in the held sheet
  // below, with the board still in view, even when the position ends the game.
  const clockPosition = Boolean(practiceMode && practicePosition?.clock);
  useEffect(() => {
    if (
      unifiedExperience
      && (coachFlow.activeCoachingMoment || (gameOver && !clockPosition))
    ) {
      setCoachSheetOpen(true);
      practiceWarnedRef.current = true;
    }
  }, [unifiedExperience, coachFlow.activeCoachingMoment, gameOver, clockPosition]);
  useEffect(() => {
    if (takeBack) setCoachSheetOpen(true);
  }, [takeBack]);
  // Clock practice's answer and Next use the same held sheet: the student must
  // still see the position they just played (coordinator, 21 Dec: the full
  // sheet hid the whole board on a phone).
  const clockAnswered = Boolean(unifiedExperience && clockPosition && practiceVerdict?.coaching);
  const unifiedHold = Boolean(
    unifiedExperience && (((coachFlow.activeCoachingMoment || takeBack) && !gameOver) || clockAnswered)
  );
  
  // Pedagogical state (not in hooks)
  const [consequenceFeedback, setConsequenceFeedback] = useState(null);

  // Punishment-puzzle feedback. Set from /move's puzzle_feedback field
  // when the user answers an armed puzzle. Cleared when the next coach
  // move arms a new puzzle (so we don't show stale feedback).
  const [puzzleFeedback, setPuzzleFeedback] = useState(null);

  // Escape Squares Quiz state
  const [escapeSquaresQuiz, setEscapeSquaresQuiz] = useState(null);

  // Predict-coach-move state ("Call My Move"). pendingPrediction holds the options while the board is
  // held at the pre-coach position; lastOfferedFenRef stops re-offering for the same move. Fully
  // additive + fail-open — see docs/predict_coach_move_scope.md.
  const [pendingPrediction, setPendingPrediction] = useState(null);
  const lastOfferedFenRef = useRef(null);

  // Rate-your-move state (self-grade the move before the verdict). ratedFenRef stops re-offering for the
  // same move; ratingsThisGameRef is a simple per-game cap. Additive + fail-open — see rate_your_move_scope.md.
  const [pendingRating, setPendingRating] = useState(null);
  const ratedFenRef = useRef(null);
  const ratingsThisGameRef = useRef(0);

  // Check for escape squares teaching moment
  const checkEscapeSquares = useCallback(async () => {
    if (!session?.session_id || isInTeachingMode || gameOver) return;
    try {
      const res = await fetch(`${API}/coach/play/escape-squares/check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ session_id: session.session_id }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data.has_quiz) {
          setEscapeSquaresQuiz(data.quiz);
        }
      }
    } catch (e) {
      // Silently fail — quiz is optional
    }
  }, [session?.session_id, isInTeachingMode, gameOver]);

  // Auto-scroll chat to bottom
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatMessages]);

  // Fetch post-game reflection when game ends
  useEffect(() => {
    const sessionId = session?.session_id;
    if (gameOver && sessionId && !summary) {
      const controller = new AbortController();
      (async () => {
        try {
          const res = await fetch(`${API}/coach/play/postgame/${sessionId}`, {
            credentials: "include",
            signal: controller.signal,
          });
          if (res.ok && !controller.signal.aborted) {
            const data = await res.json();
            if (!controller.signal.aborted) setSummary(data);
          }
        } catch (e) {
          if (e.name !== "AbortError") console.error("Postgame fetch failed:", e);
        }
      })();
      return () => controller.abort();
    }
    return undefined;
  }, [gameOver, session?.session_id, summary]);

  // Poll for coach messages when game is active (skip during curriculum — curriculum handles coaching)
  useEffect(() => {
    const sessionId = session?.session_id;
    const curriculumActive = Boolean(session?.curriculum_active || session?.teaching_opening);
    if (sessionId && gameStarted && !gameOver && !curriculumActive && !unifiedExperience) {
      // Start polling for coach messages
      const interval = setInterval(() => pollCoachMessagesRef.current?.(), 2000);
      pollIntervalRef.current = interval;
      return () => {
        clearInterval(interval);
        if (pollIntervalRef.current === interval) pollIntervalRef.current = null;
      };
    }
    return undefined;
  }, [
    session?.session_id,
    session?.curriculum_active,
    session?.teaching_opening,
    gameStarted,
    gameOver,
    unifiedExperience,
  ]);

  // Poll for new coach messages
  const pollCoachMessages = async () => {
    const sessionId = session?.session_id;
    if (!sessionId) return;
    
    // Don't poll during active interactive teaching lessons (not regular game teaching)
    if (isInTeachingMode && lessonInstruction) return;
    
    try {
      const response = await fetch(`${API}/coach/play/messages/${sessionId}`, {
        credentials: "include"
      });
      if (currentSessionIdRef.current !== sessionId) return;
      if (response.ok) {
        const data = await response.json();
        if (currentSessionIdRef.current !== sessionId) return;
        if (data.messages && data.messages.length > 0) {
          // Check for opening teaching offers
          const teachingOffers = data.messages.filter(msg => 
            msg.type === "opening_teaching_offer"
          );
          
          if (teachingOffers.length > 0 && !teachingOffer) {
            // Show the first teaching offer
            const offer = teachingOffers[0];
            // Only set if we have valid data
            if (offer.opening_name) {
              // Set inline opening lesson (new non-disruptive approach)
              setInlineOpening({
                name: offer.opening_name,
                key: offer.opening_key,
                main_idea: offer.message || `We're in the ${offer.opening_name}!`,
                simple_explanation: offer.message,
                key_moves: offer.main_moves || [],
                key_squares: offer.key_squares || []
              });
              
              // Set inline trap if available
              if (offer.trap_name) {
                setInlineTrap({
                  name: offer.trap_name,
                  opening_key: offer.opening_key,
                  description: `A trap in the ${offer.opening_name}`,
                  moves: offer.trap_moves || [],
                  trigger_move: offer.trap_trigger
                });
              }
              
              // Also set legacy teaching offer as fallback
              setTeachingOffer({
                opening_name: offer.opening_name,
                opening_key: offer.opening_key,
                message: offer.message || `We're in the ${offer.opening_name}! Want to learn more?`,
                options: offer.options || [
                  { id: "learn_trap", label: "Learn a trap", description: "Interactive trap lesson" },
                  { id: "learn_main_line", label: "Learn the main line", description: "Step-by-step opening theory" },
                  { id: "just_play", label: "Just play", description: "Continue without lesson" }
                ],
                trap_name: offer.trap_name
              });
            }
          }
          
          // Check for position coaching offers
          const positionCoachingOffers = data.messages.filter(msg => 
            msg.type === "position_coaching"
          );
          
          if (positionCoachingOffers.length > 0 && !positionCoaching) {
            const coaching = positionCoachingOffers[0];
            setPositionCoaching({
              structure_name: coaching.structure_name,
              structure_type: coaching.structure_type,
              game_phase: coaching.game_phase,
              main_idea: coaching.message,
              key_characteristics: coaching.key_characteristics || [],
              strategic_plans: coaching.strategic_plans || [],
              tactical_features: coaching.tactical_features || {},
              tactical_insights: coaching.tactical_insights || [],
              teaching_points: coaching.teaching_points || [],
              critical_squares: coaching.critical_squares || [],
              options: coaching.options || []
            });
          }
          
          // Filter out teaching offers from regular messages
          const regularMessages = data.messages.filter(msg => 
            msg.type !== "opening_teaching_offer" && msg.type !== "position_coaching"
          );
          
          // Track blunders for emotional state
          const newBlunders = regularMessages.filter(msg => 
            msg.trigger === "warning" || msg.trigger === "blunder"
          ).length;
          if (newBlunders > 0) {
            setBlundersThisGame(prev => prev + newBlunders);
          }
          
          // Add regular messages to chat (preserve id for feedback button!)
          if (regularMessages.length > 0) {
            setChatMessages(prev => [
              ...prev,
              ...regularMessages.map(msg => ({
                id: msg.id,  // CRITICAL: Preserve ID for feedback button
                type: msg.type,
                message: msg.message,
                trigger: msg.trigger,
                move: msg.move,
                isCoachMove: msg.is_coach_move,  // Track if this is about coach's move
                question: msg.question,  // For Socratic questions
                isSocratic: msg.is_socratic,  // Track Socratic messages
                emotionalState: msg.emotional_state,  // Track emotional adaptation
                // Phase 1.1 V5 teaching block fields (when type === "v5_teaching")
                anchor_name: msg.anchor_name,
                anchor_detail: msg.anchor_detail,
                principle_id: msg.principle_id,
                shape_pattern_id: msg.shape_pattern_id,
                polish_status: msg.polish_status,
                is_coach_move_teaching: msg.is_coach_move_teaching,
                move_san: msg.move_san,
                // Phase 2.4 — cross-game recall block (optional, may be undefined)
                recall_block: msg.recall_block,
                // 800-1400 vocab — first-encounter glossary prefix (optional)
                glossary_prefix: msg.glossary_prefix,
                context: {
                  fen: msg.fen,
                  move_number: msg.move_number,
                  classification: msg.trigger
                },
                timestamp: Date.now()
              }))
            ]);
            
            // Update currentInsight for clean UI mode (latest message)
            const latestCoachMsg = regularMessages.filter(m => m.type === "coach").pop();
            if (latestCoachMsg) {
              setCurrentInsight({
                quality: latestCoachMsg.trigger || latestCoachMsg.classification || "neutral",
                main_insight: latestCoachMsg.message,
                why: latestCoachMsg.detailed_feedback || null,
                next_idea: latestCoachMsg.question?.prompt || latestCoachMsg.socratic_question,
                has_better_move: false,
                can_explain: true,
                deeper_explanation: null
              });
              setIsCoachThinking(false);
            }
          }
        }
      }
    } catch (error) {
      // Silent fail - polling is background task
    }
  };

  // Check for active session on mount
  useEffect(() => {
    const controller = new AbortController();
    checkActiveSessionRef.current?.(controller.signal);
    return () => controller.abort();
  }, []);

  // ── Deep-link: arrive with ?trap=<key> from the Lab "Practice the <trap>"
  //    CTA → auto-start a session, then launch that trap's lesson. Fail-open:
  //    any error just leaves a normal game. Guards make each step fire once.
  useEffect(() => {
    if (trapFromUrl && !gameStarted && !loading && !trapGameStartRef.current) {
      trapGameStartRef.current = true;
      startGameRef.current?.();
    }
  }, [trapFromUrl, gameStarted, loading]);

  useEffect(() => {
    const sessionId = session?.session_id;
    if (!trapFromUrl || !gameStarted || !sessionId) return;
    if (trapLessonStartRef.current) return;
    trapLessonStartRef.current = true;
    const controller = new AbortController();
    (async () => {
      try {
        const res = await fetch(`${API}/coach/play/teaching/start`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          signal: controller.signal,
          body: JSON.stringify({
            session_id: sessionId,
            lesson_type: "trap",
            trap_key: trapFromUrl,
          }),
        });
        if (controller.signal.aborted || currentSessionIdRef.current !== sessionId) return;
        if (res.ok) {
          const data = await res.json();
          if (controller.signal.aborted || currentSessionIdRef.current !== sessionId) return;
          if (data && !data.error) {
            handleStartLessonRef.current?.(data);
          } else {
            toast.info("Couldn't load that trap lesson — playing a normal game instead.");
          }
        }
      } catch (e) {
        // fail-open: stay in the normal game
      }
    })();
    return () => controller.abort();
  }, [trapFromUrl, gameStarted, session?.session_id]);

  // Check for practice mode from Lab alternate timeline
  useEffect(() => {
    const urlParams = new URLSearchParams(window.location.search);
    // "Practise this opening" carries its position in the link itself.
    const openingPractice = openingPracticeFromSearch(window.location.search);
    if (openingPractice) {
      setPracticeMode(true);
      setPracticePosition(openingPractice);
      setSelectedColor(openingPractice.userColor);
      return;
    }
    // Clock practice: a position from the student's own games with a short
    // clock. Same board and same start-from-a-position path as any practice.
    if (urlParams.get('mode') === 'practice' && urlParams.get('clock') === '1') {
      // Positions are kept after each analysed game, so this is usually
      // instant. For games analysed before that, the server reads them in
      // the background and says `preparing`: ask again until they are there.
      // The page mounts twice on a client-side arrival: the first mount's
      // loop is cancelled, and both share one request.
      let tries = 0;
      let told = false;
      let cancelled = false;
      const load = () => sharedClockPracticeRequest()
        .then((data) => {
          if (cancelled) return;
          const p = data?.positions?.[0];
          if (!p) {
            if (data?.preparing && tries < 40) {
              tries += 1;
              if (!told) {
                told = true;
                toast.info("Finding positions from your own games…");
              }
              setTimeout(load, 3000);
            }
            return;
          }
          setPracticeMode(true);
          setPracticePosition({
            ...clockPracticePosition(p),
            run: data.positions,
            index: 0,
            results: [],
            endLines: data.end_lines || null,
          });
          setSelectedColor(p.to_move || "white");
          setTimeControl(p.time_control);
        })
        .catch(() => {
          /* no positions: the page stays an ordinary start screen */
        });
      load();
      return () => {
        cancelled = true;
      };
    }
    if (urlParams.get('mode') === 'practice') {
      const practiceData = sessionStorage.getItem('practice_position');
      if (practiceData) {
        try {
          const data = JSON.parse(practiceData);
          setPracticeMode(true);
          setPracticePosition(data);
          setSelectedColor(data.userColor || 'white');
          // Deliberately NOT cleared here. This page mounts TWICE on a
          // client-side navigation: ProtectedRoute still has isResolved=true
          // from the previous route, so it renders this page once, then its
          // own effect sets isResolved=false, swaps in the loading state, and
          // mounts it again once /auth/me returns. Reading-and-deleting meant
          // the first, discarded mount ate the position and the surviving one
          // found nothing -- so arriving by a click showed an ordinary new
          // game while arriving by a page load worked. Verified in a browser
          // against the live site on 2026-12-04: after the click the key was
          // already gone and practice mode was off.
          //
          // Cleared instead once a practice game has actually started.
          // Leaving it is safe: it is only ever read under ?mode=practice,
          // and playFrom() overwrites it before every navigation.
        } catch (e) {
          console.error('Error parsing practice position:', e);
        }
      }
    }
  }, []);

  // The coach's own practice suggestion for the current objective. Read once
  // on the setup screen, and only there: during a game there is nothing to
  // offer, and after one is launched the suggestion is already in hand.
  useEffect(() => {
    if (gameStarted || practiceMode) return undefined;
    // Not aborted on cleanup: this is an idempotent read with no parameters,
    // and throwing it away on the dev double-mount only bought a second
    // round trip and an ERR_ABORTED in the log.
    let ignore = false;
    fetch(`${API}/coach/play/practice-suggestion`, { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (!ignore && data) setPracticeSuggestion(data);
      })
      .catch(() => {
        /* no suggestion is a normal outcome; the goal still shows */
      });
    return () => {
      ignore = true;
    };
  }, [gameStarted, practiceMode]);

  // Launching one. This does NOT navigate: the existing practice plumbing in
  // startGame already reads practicePosition for starting_fen, practice_mode
  // and source_game_id, so setting the state here is the whole connection.
  const startObjectivePractice = useCallback((suggestion) => {
    if (!suggestion?.fen) return;
    setPracticeMode(true);
    setPracticePosition({
      fen: suggestion.fen,
      userColor: suggestion.to_move || "white",
      source: "objective_practice",
      gameId: suggestion.source?.game_id || null,
      objectiveKey: suggestion.topic_key || null,
      positionId: suggestion.position_id || null,
      question: suggestion.question || null,
      recall: suggestion.recall || null,
      targetMoves: suggestion.target_moves || null,
      carryLine: suggestion.carry?.opening_line || null,
      // The hint is only present when the coach decided to offer it. It
      // travels with the attempt so a solve that followed a nudge is never
      // read later as an unaided one.
      hint: suggestion.hint || null,
    });
    // The board must open for whoever is to move in the stored position, not
    // for the colour the student last chose.
    setSelectedColor(suggestion.to_move || "white");
    setPracticeVerdict(null);
    practiceGradedRef.current = false;
    practiceWarnedRef.current = false;
  }, []);

  // Clock practice: the next position of the run, on a fresh game from it.
  // The start runs after the new position is committed (startGameRef holds
  // the latest startGame), so it reads the new FEN and clock.
  const [clockNextToken, setClockNextToken] = useState(0);
  const clockNext = useCallback(() => {
    setPracticePosition((prev) => {
      const next = prev?.run?.[(prev.index || 0) + 1];
      if (!next) return prev;
      setSelectedColor(next.to_move || "white");
      setTimeControl(next.time_control);
      return { ...prev, ...clockPracticePosition(next), index: (prev.index || 0) + 1 };
    });
    setPracticeVerdict(null);
    practiceGradedRef.current = false;
    // A clock position can end its game (a mating move). This goes straight
    // to the next start, so the game-over state is cleared here, or the next
    // board refuses every move (old page, 18 Dec run).
    setGameOver(false);
    setGameResult(null);
    setSummary(null);
    // The verdict opened the coach sheet on a phone; the next position needs
    // the board.
    setCoachSheetOpen(false);
    setClockNextToken((t) => t + 1);
  }, []);
  useEffect(() => {
    if (clockNextToken) startGameRef.current?.();
  }, [clockNextToken]);

  // Keyboard arrow navigation — browse through move history
  const [browseIndex, setBrowseIndex] = useState(-1); // -1 = live position
  
  useEffect(() => {
    if (!session?.move_history) return;
    const handleKeyDown = (e) => {
      if (e.target.tagName === 'TEXTAREA' || e.target.tagName === 'INPUT') return;
      const history = session.move_history || [];
      if (history.length === 0) return;
      
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        setBrowseIndex(prev => {
          const newIdx = prev === -1 ? history.length - 2 : Math.max(0, prev - 1);
          const move = history[newIdx];
          if (move?.fen_before) setCurrentFen(move.fen_before);
          return newIdx;
        });
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        setBrowseIndex(prev => {
          if (prev === -1) return -1;
          const newIdx = prev + 1;
          if (newIdx >= history.length) {
            // Back to live position
            const lastMove = history[history.length - 1];
            if (lastMove?.fen_after) setCurrentFen(lastMove.fen_after);
            else setCurrentFen(session.current_fen);
            return -1;
          }
          const move = history[newIdx];
          if (move?.fen_before) setCurrentFen(move.fen_before);
          return newIdx;
        });
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [session?.move_history, session?.current_fen]);

  // Reset browse when new moves come in
  useEffect(() => {
    setBrowseIndex((current) => current === -1 ? current : -1);
  }, [session?.move_history?.length]);

  // Auto-dismiss opening suggestions once past the opening phase
  useEffect(() => {
    const moveCount = session?.move_history?.length || 0;
    if (moveCount >= 14 && (inlineOpening || inlineTrap)) {
      setInlineOpening(null);
      setInlineTrap(null);
    }
  }, [session?.move_history?.length, inlineOpening, inlineTrap, setInlineOpening, setInlineTrap]);

  const checkActiveSession = async (signal) => {
    // Reassigned after a named-session attempt below: resumeSession bumps the
    // lifecycle counter, and the guards further down compare against it.
    let discoveryRequest = sessionLifecycleRequestRef.current;
    try {
      // When the URL names a game, open THAT game — without going through the
      // discovery list at all. /coach/play/active returns at most the five
      // newest active sessions (routes/coach_play.py:647-652), and 68 of the
      // 86 people who have ever played have abandoned active games, so a named
      // game can sit outside those five. The named game was then "not found"
      // and the student got the setup screen: on 2026-12-14 a reload with
      // ?session= during a mid-game freeze threw the game away.
      //
      // requireActive keeps the expired-link behaviour: if the game is over or
      // no longer active, this falls through to the list below.
      if (
        sessionFromUrl
        && !openingFromUrl && !trapFromUrl && !practiceFromUrl && !lessonFromUrl
      ) {
        const opened = await resumeSessionRef.current?.(sessionFromUrl, {
          announce: true, requireActive: true,
        });
        if (signal?.aborted) return;
        if (opened) return;
        discoveryRequest = sessionLifecycleRequestRef.current;
      }

      const response = await fetch(`${API}/coach/play/active?pwc2=true`, {
        credentials: "include",
        signal,
      });
      if (signal?.aborted || discoveryRequest !== sessionLifecycleRequestRef.current) return;
      if (response.ok) {
        const data = await response.json();
        if (signal?.aborted || discoveryRequest !== sessionLifecycleRequestRef.current) return;
        if (
          data.active_sessions
          && data.active_sessions.length > 0
          && !openingFromUrl
          && !trapFromUrl
          && !practiceFromUrl
          && !lessonFromUrl
        ) {
          // Resume existing session -- but NOT when the player arrived here to
          // do one specific thing: an opening, a trap, or one position out of
          // their own games.
          //
          // `practiceFromUrl` was missing until 2026-12-04, and it is why
          // "Play from here" did nothing. 68 of the 86 people who have ever
          // played have an abandoned active session, most of them empty, so
          // the click navigated here and this silently resumed that old game
          // instead. `setGameStarted(true)` below then skips the setup screen,
          // so startGame never runs and the chosen position is never sent.
          // Measured the same day: 0 of 516 coach sessions have ever carried
          // practice_mode.
          // When the URL names a game, that is the game to open. The list is
          // sorted newest-first, so resuming `[0]` put the student in a
          // DIFFERENT game than the one the link named -- measured on live
          // prod 2026-12-09: opening ?session=<a practice position, black to
          // move> loaded a newer unrelated session's starting position with
          // white at the bottom. "Play from here" stamps this parameter
          // itself, so every reload of a practice game was exposed to it.
          //
          // A named game that is no longer active means the link has expired.
          // Show the setup screen: dropping the student into some other game
          // is the failure this guard exists to prevent, not a fallback.
          // A URL that named a game has already had its one chance above, by
          // id. Reaching here means that game is over or gone, so the list is
          // not a second chance at it: dropping the student into some other
          // game is the failure this guard exists to prevent.
          if (sessionFromUrl) return;
          const activeSession = data.active_sessions[0];
          // The one genuine resume: the student arrived and an older game
          // was waiting. Every other caller of this is a silent resync.
          await resumeSessionRef.current?.(activeSession.session_id,
                                           { announce: true });
        }
      }
    } catch (error) {
      if (error.name !== "AbortError") console.error("Error checking active session:", error);
    }
  };

  // `announce` says this is the student actually picking up an older game,
  // not one of the three background resyncs that share this function (tab
  // regained focus, move-count divergence, opening correction). Those used to
  // pop "Resumed your game!" too, so a game started seconds earlier announced
  // itself as resumed the first time the tab was re-focused. Default off: a
  // resync is invisible by definition.
  const resumeSession = async (sessionId, { announce = false, requireActive = false } = {}) => {
    sessionLifecycleRequestRef.current += 1;
    const lifecycleRequest = sessionLifecycleRequestRef.current;
    resumeRequestRef.current += 1;
    const request = resumeRequestRef.current;
    startRequestRef.current += 1;
    const ownsRequest = () => (
      request === resumeRequestRef.current &&
      lifecycleRequest === sessionLifecycleRequestRef.current
    );
    try {
      const response = await fetch(`${API}/coach/play/state/${sessionId}`, {
        credentials: "include"
      });
      if (!ownsRequest()) return false;
      if (response.ok) {
        const data = await response.json();
        if (!ownsRequest()) return false;
        // `requireActive` is for a game named in the URL: open it only if it
        // is still a game. An expired link shows the setup screen, which is
        // what the caller does when this returns false.
        if (requireActive) {
          const status = (data.session?.status || "active").toLowerCase();
          if (status !== "active" || data.game_over) return false;
        }
        const resumedUnified = data.session?.experience_version === "unified_v1";
        const resumedGameMode = data.session?.game_mode || "coach";
        setSession(data.session);
        unifiedFirstMoveTrackedRef.current = Boolean(
          data.session?.move_history?.some((item) => item?.by === "player")
        );
        setGameMode(resumedGameMode);
        setEvidenceMode(
          data.session?.evidence_mode
          || (resumedGameMode === "coach" ? "practice_assisted" : "just_play")
        );
        if (data.session?.coaching_context) {
          const resumedRule = coachPlayFocusRule(
            data.session.coaching_context,
            resumedGameMode
          );
          setFocusRule(resumedRule);
          setShowFocusBanner(!resumedUnified && Boolean(resumedRule));
        } else if (resumedGameMode === "play") {
          setFocusRule(null);
          setShowFocusBanner(false);
        }
        // Always ensure we have a valid FEN - fall back to starting position
        const validFen = data.current_fen || data.session?.current_fen || "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
        setCurrentFen(validFen);
        setBoardOrientation(data.session.user_color);
        setSelectedColor(data.session.user_color);
        setIsPlayerTurn(data.is_player_turn);
        setGameStarted(true);
        setGameOver(data.game_over);
        
        // Set evaluation for eval bar
        if (data.evaluation) {
          setEvaluation(data.evaluation);
        }
        
        // The coach's move, named. The poll that normally arrives with the
        // reply sets this; a reload never goes through the poll, so without
        // it the panel said "COACH PLAYED ?" over a real move (tester,
        // R92/R93 retest, game c29cb389). Same field the poll reads.
        const resumedCoachMove = data.session.last_coach_move;
        if (resumedCoachMove?.san || resumedCoachMove?.move) {
          setLastCoachMoveSan(resumedCoachMove.san || resumedCoachMove.move);
        }

        // Highlight last move
        if (data.session.move_history?.length > 0) {
          const lastMoveData = data.session.move_history[data.session.move_history.length - 1];
          if (lastMoveData.uci) {
            setLastMove([lastMoveData.uci.slice(0, 2), lastMoveData.uci.slice(2, 4)]);
          }

          // Legacy sessions recover their legacy message surface. Unified
          // sessions restore the one-panel state directly from the session
          // contract and must never poll the old message pipeline.
          if (!resumedUnified) {
            setTimeout(() => {
              if (currentSessionIdRef.current === sessionId) fetchInteractiveCoaching(sessionId);
            }, 500);
          }
        }
        
        if (data.is_player_turn) {
          setMoveStartTime(Date.now());
        } else if (!data.game_over) {
          // It's coach's turn - trigger coach to make a move
          // The coach might have been interrupted mid-move
          setTimeout(() => {
            if (currentSessionIdRef.current === sessionId) triggerCoachMove(sessionId);
          }, 500);
        }
        
        // Restore teaching mode state if session is in teaching mode
        // Don't auto-resume - show suggestion to continue instead
        if (!resumedUnified && data.session.teaching_mode && data.session.teaching_data) {
          const td = data.session.teaching_data;
          const lessonName = td.trap_name || td.variation_name;
          // Show as a suggestion, not active teaching
          // User must click "Start" to continue the lesson
          if (td.trap_name) {
            setInlineTrap({
              name: lessonName,
              key: data.session.teaching_opening,
              moves: td.trap_moves || [],
              explanation: td.explanation
            });
          } else {
            setInlineOpening({
              name: lessonName,
              key: data.session.teaching_opening,
              main_idea: "Continue where you left off",
              key_moves: td.main_line_moves || []
            });
          }
          toast.info(`You were learning "${lessonName}" - click Start to continue`);
        }
        // If not in teaching mode, check for opening suggestion
        else if (!resumedUnified && data.opening_teaching && !data.game_over) {
          const ot = data.opening_teaching;
          const openingKey = ot.opening_key;
          // The server's name, or none — see the other call of this below.
          const openingName = ot.opening_name || null;

          // Set trap suggestion if available
          if (ot.suggested_trap) {
            setInlineTrap({
              name: ot.suggested_trap.name,
              opening_key: openingKey,
              explanation: ot.suggested_trap.explanation || `A trap in the ${openingName || 'opening'}`,
              moves: ot.suggested_trap.moves || []
            });
          } else if (openingName) {
            setInlineOpening({
              name: openingName,
              key: openingKey,
              main_idea: ot.why || ot.guidance?.message || `Learn the ${openingName}`,
              key_moves: ot.first_moves || []
            });
          }
          
          // Also set opening guidance
          setOpeningGuidance(ot);
        }
        
        if (announce && !resumedUnified) {
          toast.success("Resumed your game!");
        }
        if (resumedUnified) {
          track(ANALYTICS_EVENTS.PWC_UNIFIED_SESSION_RESUMED, {
            experience_version: "unified_v1",
            game_mode: resumedGameMode,
          });
          fetch(`${API}/coach/play/journey-event`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "include",
            body: JSON.stringify({ session_id: sessionId, event: "resumed" }),
          }).catch(() => {});
        }
        return true;
      }
      return false;
    } catch (error) {
      if (ownsRequest()) console.error("Error resuming session:", error);
      return false;
    }
  };

  useEffect(() => {
    if (!session?.session_id || openingCorrectionCount === 0) return;
    resumeSessionRef.current?.(session.session_id);
  }, [openingCorrectionCount, session?.session_id]);
  
  // Trigger coach to make a move (used after resume when it's coach's turn)
  const triggerCoachMove = async (sessionId, fenBefore = null) => {
    setCoachThinking(true);
    setThinkingMessage("Coach is thinking...");
    
    try {
      const response = await fetch(`${API}/coach/play/trigger-coach-move`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ session_id: sessionId })
      });
      
      // Read body once to avoid "body stream already read" errors
      const data = await response.json();
      if (response.ok) {
        if (data.success) {
          setCurrentFen(data.current_fen);
          setIsPlayerTurn(data.is_player_turn);

          if (fenBefore && data.coach_move) {
            try {
              const played = new Chess(fenBefore).move(data.coach_move);
              highlightMove(played.from + played.to);
            } catch { /* the board is right either way */ }
          }
          
          if (data.coach_move && data.message) {
            toast.success(data.message || `Coach played ${data.coach_move}`);
            // Update last move highlight
            // coach_move is SAN (the endpoint returns coach_move_san).
            if (data.coach_move.length >= 4) {
              // For SAN moves, we need to get UCI from the API response
              // For now, just refetch the state to get proper lastMove
              setTimeout(() => {
                fetchInteractiveCoaching(sessionId);
              }, 500);
            }
          }
          
          setMoveStartTime(Date.now());
        } else {
          toast.info(data.message || "It's your turn!");
        }
      } else {
        toast.error(data.detail || "Couldn't get coach move");
      }
    } catch (error) {
      console.error("Error triggering coach move:", error);
      toast.error("Error getting coach move");
    } finally {
      setCoachThinking(false);
    }
  };

  // Fetch active training prescriptions to personalize coaching
  const fetchActiveTrainingFocus = useCallback(async () => {
    try {
      const res = await fetch(`${API}/coaching/current-prescriptions`, {
        credentials: "include"
      });
      if (res.ok) {
        // Response shape: { prescriptions: [...], total_active, ... } — the list
        // includes BOTH active and pending; only an accepted (active) plan is a
        // training focus. Field is issue_detected (there is no cognitive_gap
        // field on PrescriptionResponse).
        const data = await res.json();
        const active = (data.prescriptions || []).filter(
          (p) => p.status === "active" && p.issue_detected
        );
        if (active.length > 0) {
          return active[0].issue_detected; // e.g., "piece_safety", "king_safety"
        }
      }
    } catch (e) {
      console.warn("[CoachPlay] Failed to fetch training focus:", e);
    }
    return null;
  }, []);

  const startGame = async (options) => {
    await actuallyStartGame(options);
  };

  // From the lesson straight into a game that opens on it.
  const playTheLesson = ({ fen, userColor, lesson, objective }) => {
    setPracticeMode(true);
    setPracticePosition({
      fen, userColor, source: "opening_practice", gameId: null,
      openingPractice: { lesson, objective },
    });
    setSelectedColor(userColor);
    setGameMode("coach");
    setStartAfterLesson(true);
  };
  useEffect(() => {
    if (!startAfterLesson) return;
    setStartAfterLesson(false);
    startGameRef.current?.({ gameMode: "coach" });
  }, [startAfterLesson]);
  // The lesson is over once its game begins, or when today's coached game is
  // used up: the start screen is where that is explained.
  useEffect(() => {
    if (gameStarted || upgradeInfo) setOpeningLesson(null);
  }, [gameStarted, upgradeInfo]);

  // Long-lived listeners and timers call only callbacks from the latest
  // committed render. Publishing here avoids both first-render closures and
  // functions from a concurrent render React later abandons.
  useLayoutEffect(() => {
    resumeSessionRef.current = resumeSession;
    checkActiveSessionRef.current = checkActiveSession;
    startGameRef.current = startGame;
    handleStartLessonRef.current = handleStartLesson;
    pollCoachMessagesRef.current = pollCoachMessages;
  });

  const actuallyStartGame = async ({ gameMode: gameModeOverride } = {}) => {
    // The setup screen may start a game in a mode it has only just chosen —
    // when the coached game is gated but an uncoached one is not, it switches
    // to "play" and starts in the same click. `setGameMode` is not visible in
    // this closure on that tick, so the caller passes the mode as well.
    //
    // A clock-practice position starts as a plain game (Mohit, 18 Dec). The
    // free plan allows one coached game a day, and a clock run is several
    // positions; the practice card grades the move, so it needs no coach.
    // Moves then commit at once with no "are you sure?" pause -- that pause
    // would tell the student whether the move was safe.
    const clockStart = Boolean(
      practiceMode && practicePosition?.fen && practicePosition?.clock
    );
    const effectiveGameMode = clockStart ? "play" : gameModeOverride || gameMode;
    if (clockStart && gameMode !== "play") setGameMode("play");
    sessionLifecycleRequestRef.current += 1;
    const lifecycleRequest = sessionLifecycleRequestRef.current;
    startRequestRef.current += 1;
    const startRequest = startRequestRef.current;
    resumeRequestRef.current += 1;
    const ownsStart = () => (
      startRequest === startRequestRef.current &&
      lifecycleRequest === sessionLifecycleRequestRef.current
    );
    track(ANALYTICS_EVENTS.FUNNEL_PWC_STARTED);
    setShowPreGameStreakPopup(false);
    setLoading(true);
    // An earlier refusal must not follow the student into a game he is
    // allowed to play: the in-game upsell modal is keyed on this.
    setUpgradeInfo(null);
    // Reset emotional state tracking for new game
    setBlundersThisGame(0);

    // Fetch active training focus + pre-game banner
    let trainingFocusCognitivGap = null;
    try {
      trainingFocusCognitivGap = await fetchActiveTrainingFocus();
      if (!ownsStart()) return;
    } catch (e) {
      console.warn("[CoachPlay] Error fetching training focus:", e);
    }

    // PIC uses the canonical active-focus instruction and mastery projection.
    // Legacy users keep the Lab Coach's Pick compatibility path.
    try {
      const canonicalRes = await fetch(`${API}/coach/active-focus`, {
        credentials: "include",
      });
      const canonical = canonicalRes.ok ? await canonicalRes.json() : null;
      if (!ownsStart()) return;
      const context = canonical?.coaching_context;
      const canonicalRule = coachPlayFocusRule(context, effectiveGameMode);
      if (context) {
        trainingFocusCognitivGap = context.primary_focus?.topic_key || null;
        setFocusRule(canonicalRule);
        setShowFocusBanner(Boolean(canonicalRule));
      } else {
        const pic = canonical?.personal_improvement_cycle;
        if (pic?.eligible) {
        trainingFocusCognitivGap = "piece_safety";
        setFocusRule({
          name: `${pic.focus_label} · ${pic.learner_state?.label || "Learning"}`,
          rule:
            pic.instruction_text ||
            "Before moving, check whether the piece will be safe on its new square.",
          pattern: "piece_safety",
          evidenceMode: "practice_assisted",
        });
        setShowFocusBanner(true);
        setTimeout(() => setShowFocusBanner(false), 6000);
        } else {
          const focusRes = await fetch(`${API}/lab-coach-pick`, { credentials: "include" });
          if (!ownsStart()) return;
          if (focusRes.ok) {
            const focusData = await focusRes.json();
            if (!ownsStart()) return;
            const coaching = focusData.coaching;
            if (coaching?.rule && coaching?.diagnosis) {
              setFocusRule({
                name: coaching.rule.name,
                rule: coaching.rule.rule,
                pattern: coaching.root_problem?.pattern,
              });
              setShowFocusBanner(true);
              // Auto-hide after 6 seconds
              setTimeout(() => setShowFocusBanner(false), 6000);
            }
          }
        }
      }
    } catch (e) { /* non-fatal */ }
    
    // Clear any stale teaching state from previous games
    setActiveLesson(null);
    setLessonInstruction(null);
    setIsInTeachingMode(false);
    setTeachingOffer(null);
    setInlineTrap(null);
    setInlineOpening(null);
    setOpeningGuidance(null);
    setLessonComplete(false);
    setPositionCoaching(null);
    
    try {
      // Build request body
      const requestBody = {
        user_color: selectedColor,
        time_control: timeControl,
        game_mode: effectiveGameMode, // "coach" (with captions) or "play" (no coaching)
      };
      if (unifiedExperience) {
        requestBody.experience_version = "unified_v1";
        requestBody.entry_source = practiceMode
          ? "practice"
          : trapFromUrl
            ? "trap"
            : geometryFocusFromUrl
              ? "geometry"
              : openingFromUrl
                ? "opening"
                : focusFromUrl
                  ? "focus"
                  : "direct";
      } else {
        requestBody.evidence_mode = practiceMode ? "practice_assisted" : evidenceMode;
      }

      // If user selected a specific opening to practice, pass it
      console.log("[CoachPlay] selectedOpening:", selectedOpening, "openingFromUrl:", openingFromUrl);
      if (selectedOpening) {
        requestBody.opening_name = selectedOpening;
        requestBody.guided_mode = guidedMode;
      }
      // Pass teaching focus from URL (when coming from "Fix this" or Home page)
      if (focusFromUrl) {
        requestBody.teaching_focus = focusFromUrl;
        console.log("[CoachPlay] Sending opening_name:", selectedOpening, "guided_mode:", guidedMode);
      }
      // Pass active training prescription's cognitive gap for personalized coaching
      if (trainingFocusCognitivGap) {
        requestBody.training_focus_cognitive_gap = trainingFocusCognitivGap;
        console.log("[CoachPlay] Training focus cognitive gap:", trainingFocusCognitivGap);
      }
      requestBody.pwc2 = true; // a game of this page's own
      if (geometryFocusFromUrl) {
        requestBody.geometry_focus = geometryFocusFromUrl;
      }
      if (homeLessonFromUrl) {
        requestBody.home_lesson = homeLessonFromUrl;
      }
      if (applyFromUrl) {
        requestBody.day_task = applyFromUrl;
      }
      
      // If in practice mode, use custom starting position
      if (practiceMode && practicePosition?.fen) {
        requestBody.starting_fen = practicePosition.fen;
        requestBody.practice_mode = true;
        requestBody.source_game_id = practicePosition.gameId;
        if (practicePosition.clock) {
          requestBody.time_control = practicePosition.timeControl;
          requestBody.clock_practice = true;
        }
        if (practicePosition.openingPractice) {
          requestBody.opening_practice = practicePosition.openingPractice;
        }
      }
      
      const response = await fetch(`${API}/coach/play/start`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify(requestBody)
      });

      // Read body once to avoid "body stream already read" errors
      const data = await response.json();
      if (!ownsStart()) return;
      if (!response.ok) {
        // 402 Payment Required → daily PwC limit reached on Free tier.
        // Surface as upsell modal, not an error toast.
        if (response.status === 402 && data.detail && typeof data.detail === "object") {
          setUpgradeInfo(data.detail);
          // Both setup screens read this. Legacy used to be skipped here, and
          // its only other answer -- the modal below -- is in the game
          // screen's tree, which is not mounted yet: the student pressed
          // Start and nothing happened at all.
          setExperienceConfig((current) => ({
            ...(current || {}),
            access: {
              ...(current?.access || {}),
              coach: {
                ...data.detail,
                allowed: false,
              },
            },
          }));
          setLoading(false);
          return;
        }
        throw new Error(data.detail || "Failed to start game");
      }
      const effectiveEvidenceMode = data.session?.evidence_mode || evidenceMode;
      if (
        !unifiedExperience &&
        evidenceMode === "checkpoint_unassisted" &&
        effectiveEvidenceMode !== "checkpoint_unassisted"
      ) {
        setEvidenceMode(effectiveEvidenceMode);
        toast.info(
          "I don’t have a lesson ready to test yet, so I started a regular game instead."
        );
      }
      setSession(data.session);
      unifiedFirstMoveTrackedRef.current = false;
      if (data.session?.experience_version === "unified_v1") {
        track(ANALYTICS_EVENTS.PWC_UNIFIED_SESSION_STARTED, {
          experience_version: "unified_v1",
          game_mode: data.session?.game_mode || effectiveGameMode,
          has_selected_opening: Boolean(selectedOpening),
          entry_source: requestBody.entry_source,
        });
      }
      if (data.coaching_context) {
        const canonicalRule = coachPlayFocusRule(data.coaching_context, effectiveGameMode);
        setFocusRule(canonicalRule);
        setShowFocusBanner(!unifiedExperience && Boolean(canonicalRule));
      } else if (effectiveGameMode === "play") {
        setFocusRule(null);
        setShowFocusBanner(false);
      }
      // Ensure we have a valid FEN
      const validFen = data.current_fen || "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
      setCurrentFen(validFen);
      setBoardOrientation(selectedColor);
      setIsPlayerTurn(data.is_player_turn);
      setGameStarted(true);
      // On a phone the start button is below the fold, and the board then
      // opened with its top row under the header.
      window.scrollTo(0, 0);
      setMoveStartTime(Date.now());

      // The replay has begun, so the stashed position has done its job. This
      // is the only place it is cleared -- see the mount effect above for why
      // clearing it at read time broke arriving here by a click.
      if (practiceMode) {
        try {
          sessionStorage.removeItem('practice_position');
        } catch (e) {
          /* private mode: nothing was stored to begin with */
        }
      }

      // Add gameMode to URL so we can verify it without asking
      console.log("[CoachPlay] URL update: gameMode=", effectiveGameMode, "sessionId=", data.session?.session_id);
      const newUrl = `/play-with-coach-2?mode=${effectiveGameMode}&session=${data.session?.session_id || 'unknown'}${fromMyCoach ? '&from=my-coach' : ''}`;
      console.log("[CoachPlay] Setting URL to:", newUrl);
      window.history.replaceState({ gameMode: effectiveGameMode, sessionId: data.session?.session_id }, '', newUrl);

      // A lesson can hand over a position where the coach is the one to move.
      if (data.session?.experience_version === "unified_v1" && practiceMode && !data.is_player_turn) {
        triggerCoachMove(data.session.session_id, validFen);
      }

      // Clear all coaching state at game start (especially important for Play Mode)
      setCoachArrows([]);
      applyV5Coaching(null);

      // Set initial opening guidance — store ALL ideas for client-side arrows
      console.log("[CoachPlay] Start response openingGuidance:", data.openingGuidance);
      if (data.openingGuidance) {
        setFlowOpeningGuidance(data.openingGuidance);
        // Store full ideas list for client-side guidance (no server dependency)
        if (data.openingGuidance.all_ideas?.length) {
          console.log("[CoachPlay] Loaded", data.openingGuidance.all_ideas.length, "opening move ideas, branch:", data.openingGuidance.branch?.name || "default");
          setOpeningIdeas(data.openingGuidance.all_ideas);
          // PLAY MODE: Immediately clear any arrows that might get set from opening ideas
          if (effectiveGameMode === "play") {
            setCoachArrows([]);
          }
        }
        // Store branch info for variation awareness
        if (data.openingGuidance.branch) {
          setActiveBranch(data.openingGuidance.branch);
        }
        if (data.openingGuidance.all_branches) {
          setAllBranches(data.openingGuidance.all_branches);
        }
        if (data.openingGuidance.branch_point != null) {
          setBranchPoint(data.openingGuidance.branch_point);
        }
        // Store traps for client-side awareness
        if (data.openingGuidance.traps?.length) {
          console.log("[CoachPlay] Loaded", data.openingGuidance.traps.length, "traps for", data.openingGuidance.opening_key);
          setOpeningTraps(data.openingGuidance.traps);
        }
        setGamePly(0); // Reset ply counter for new game
      }

      // Set initial evaluation
      if (data.evaluation) {
        setEvaluation(data.evaluation);
      }
      
      // The coach may have moved first: White in a full game, either side
      // from a practice position.
      if (data.session.move_history?.length > 0) {
        const coachMove = data.session.move_history[0];
        if (coachMove.uci) {
          setLastMove([coachMove.uci.slice(0, 2), coachMove.uci.slice(2, 4)]);
        }
        // Coach already played move 0, so user's first move is at ply 1
        if (openingIdeas.length) setGamePly(1);
      }
      
      // Store intro message for coach panel (don't toast — show in panel instead)
      if (data.message) {
        setCoachIntroMessage(data.message);
      }
      
      // Fetch session state to get opening guidance info
      // (This is updated in DB after session creation)
      try {
        const stateResponse = await fetch(`${API}/coach/play/state/${data.session.session_id}`, {
          credentials: "include"
        });
        if (!ownsStart()) return;
        if (stateResponse.ok) {
          const stateData = await stateResponse.json();
          if (!ownsStart()) return;
          if (stateData.opening_teaching) {
            setOpeningGuidance(stateData.opening_teaching);
            
            // Also set inline suggestion for the prominent card
            // BUT only if game has actually started with some moves
            const moveCount = data.session?.move_history?.length || 0;
            
            // Only show opening guidance after a few moves (don't overwhelm at start)
            if (moveCount >= 2 && stateData.opening_teaching) {
              const ot = stateData.opening_teaching;
              const openingKey = ot.opening_key;
              // The server's name, or none. Title-casing the key produced
              // "Italian Game Black" on the screen of a student playing
              // White (report_2026-12-14); a key is not a name.
              const openingName = ot.opening_name || null;

              // Set trap suggestion if available (prioritize trap over opening)
              if (ot.suggested_trap) {
                setInlineTrap({
                  name: ot.suggested_trap.name,
                  opening_key: openingKey,
                  explanation: ot.suggested_trap.explanation || `A trap in the ${openingName || 'opening'}`,
                  moves: ot.suggested_trap.moves || []
                });
                
                // Also trigger trap alert for clean UI mode
                setActiveTrapAlert({
                  name: ot.suggested_trap.name,
                  message: ot.suggested_trap.explanation || `Watch out for the ${ot.suggested_trap.name}!`,
                  moves: ot.suggested_trap.moves || []
                });
              } else if (openingName) {
                // No trap, but we have an opening
                setInlineOpening({
                  name: openingName,
                  key: openingKey,
                  main_idea: ot.why || ot.teaching_message || ot.guidance?.message || `Learn the ${openingName}`,
                  key_moves: ot.first_moves || []
                });
              }
            }
          }
        }
      } catch (stateError) {
        console.error("Error fetching opening guidance:", stateError);
      }
    } catch (error) {
      if (ownsStart()) toast.error(error.message || "Failed to start game");
    } finally {
      if (ownsStart()) setLoading(false);
    }
  };

  // Fetch comprehensive move feedback after coach responds
  const fetchMoveFeedback = async () => {
    if (!session?.session_id) return;
    fetchMoveFeedbackForSession(session.session_id);
  };
  
  // Fetch feedback for a specific session ID (used for resume)
  const fetchMoveFeedbackForSession = async (sessionId) => {
    if (!sessionId) return;

    setLoadingFeedback(true);
    setIsCoachThinking(true);
    try {
      const response = await fetch(`${API}/coach/play/feedback/${sessionId}`, {
        credentials: "include"
      });

      if (response.ok) {
        const data = await response.json();

        // PLAY MODE: Skip all coaching state updates
        if (gameMode !== "play" && data.feedback) {
          setMoveFeedback(data.feedback);

          // ═══ BOARD ANNOTATIONS — Draw arrows via props (not ref) ═══
          {
            const fb = data.feedback;
            const newArrows = [];

            // Show best move as green arrow when user made a mistake
            const q = fb.user_move_quality || fb.quality || "";
            if (fb.best_move_uci && ["mistake", "blunder", "inaccuracy"].includes(q)) {
              const uci = fb.best_move_uci;
              if (uci.length >= 4) {
                newArrows.push([uci.slice(0, 2), uci.slice(2, 4), "green"]);
              }
            }

            if (newArrows.length > 0) {
              setCoachArrows(newArrows);
              // Clear after 6 seconds
              setTimeout(() => setCoachArrows([]), 6000);
            } else {
              setCoachArrows([]);
            }
          }

          // Determine severity from quality
          const quality = data.feedback.user_move_quality || data.feedback.quality || "neutral";

          // A move that cost material gets its own sound. Fires only on
          // mistake/blunder, never on an inaccuracy -- a 900 plays a lot of
          // slightly imprecise moves and a noise on each one is nagging, not
          // coaching. Deliberately after the move sound, so the player hears
          // the piece land and THEN that it was expensive.
          if (quality === "mistake" || quality === "blunder") {
            try { playBlunder(); } catch { /* audio is never load-bearing */ }
          }
          const severity = quality === "best" ? "good" :
                          quality === "good" ? "good" :
                          quality === "inaccuracy" ? "inaccuracy" :
                          quality === "mistake" ? "mistake" :
                          quality === "blunder" ? "blunder" : "good";
          
          // Transform to V5 format - NO EXTRA API CALL!
          // Use the analysis data that's already available
          const v5Data = {
            narrative: transformToFunLanguage(data.feedback, severity),
            severity: severity,
            current_problem: data.feedback.best_move_explanation || data.feedback.detailed_feedback,
            consequence: data.feedback.consequence || data.feedback.what_happens_next,
            better_approach: data.feedback.best_move ? 
              `${data.feedback.best_move} was better${data.feedback.best_move_explanation ? ` - ${data.feedback.best_move_explanation}` : ''}` : null,
            transferable_learning: data.feedback.pattern_reference || data.feedback.golden_rule || data.feedback.learning,
            concept_id: data.feedback.concept_id || data.feedback.pattern_id,
            candidate_moves: data.feedback.candidate_moves || transformCandidates(data.feedback),
            best_move: data.feedback.best_move,
            your_plan_now: data.feedback.suggestion || data.feedback.next_idea,
            move_san: data.feedback.user_move,
            fen_before: data.feedback.fen_before
          };
          
          console.log("[V2-DEBUG] V5 coaching set:", JSON.stringify({
            severity: v5Data.severity,
            fundamental: v5Data.fundamental_violated,
            socratic: v5Data.socratic_question?.substring(0, 50),
            hide_best: v5Data.hide_best_move,
            checklist: v5Data.checklist_snapshot,
            narrative: v5Data.narrative?.substring(0, 50),
          }));

          // ── RATE YOUR MOVE (additive, FAIL-OPEN) — grade the move before the verdict shows ──
          // Fire only on instructive moves (best / mistake / blunder), once per move, capped per game.
          // Withhold the verdict via early-return; the grade re-fetches and reveals it. Any error falls
          // through to the normal verdict below. See docs/rate_your_move_scope.md.
          try {
            const _q = (quality || "").toLowerCase();
            const _fen = v5Data.fen_before;
            const _instructive = _q === "best" || _q === "mistake" || _q === "blunder";
            if (RATE_MOVE_ENABLED && _instructive && _fen && _fen !== ratedFenRef.current && !pendingRating
                && ratingsThisGameRef.current < 3) {
              ratedFenRef.current = _fen;
              ratingsThisGameRef.current += 1;
              setPendingRating({
                playedMove: v5Data.move_san,
                fenBefore: _fen,
                actualQuality: _q,
                revealText: v5Data.narrative,
              });
              return; // withhold the verdict; reveal resumes when they grade (onComplete re-fetches)
            }
          } catch (_e) {
            /* fail-open: fall through to the normal verdict below */
          }

          applyV5Coaching(v5Data);

          // Track fundamental violations for post-game summary
          if (v5Data.fundamental_violated) {
            setFundamentalViolations(prev => [...prev, {
              fundamental: v5Data.fundamental_violated,
              label: v5Data.fundamental_label,
            }]);
          }

          // Also update currentInsight for compatibility
          setCurrentInsight({
            quality: quality,
            main_insight: v5Data.narrative,
            why: v5Data.consequence || v5Data.current_problem,
            next_idea: v5Data.your_plan_now || v5Data.better_approach,
            has_better_move: data.feedback.best_move && data.feedback.best_move !== data.feedback.user_move,
            can_explain: !!v5Data.transferable_learning,
            deeper_explanation: v5Data.transferable_learning,
            best_move: data.feedback.best_move,
            candidate_moves: v5Data.candidate_moves,
            concept_id: v5Data.concept_id
          });
        }
      }
    } catch (error) {
      console.error("Error fetching move feedback:", error);
    } finally {
      setLoadingFeedback(false);
      setIsCoachThinking(false);
    }
  };
  
  // Phase 1: Fetch V5 coaching for user's move (called RIGHT after user plays)
  const fetchUserMoveCoaching = async (sessionId) => {
    if (!sessionId) return;

    setLoadingFeedback(true);

    try {
      const response = await fetch(`${API}/coach/play/v5/interactive-feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ session_id: sessionId, phase: "user_move" })
      });

      if (response.ok) {
        const data = await response.json();

        // PLAY MODE: Skip all coaching state updates
        if (gameMode !== "play" && data.user_move_coaching) {
          applyV5Coaching(data.user_move_coaching);
          setInteractiveCoaching(prev => ({
            ...prev,
            userMoveCoaching: data.user_move_coaching
          }));

          // ═══ BOARD ARROWS from V5 coaching ═══
          const v5 = data.user_move_coaching;
          const sev = v5.severity || "";
          if (v5.best_move && v5.fen_before && ["mistake", "blunder", "inaccuracy"].includes(sev)) {
            try {
              // best_move is in SAN — we need to find UCI from the response
              // Check if best_move_uci exists directly or in raw feedback
              const rawUci = data.best_move_uci || v5.best_move_uci || "";
              if (rawUci && rawUci.length >= 4) {
                setCoachArrows([[rawUci.slice(0, 2), rawUci.slice(2, 4), "green"]]);
                setTimeout(() => setCoachArrows([]), 6000);
              }
            } catch (e) {}
          } else if (v5.trap_opportunity) {
            // Show trap opportunity on board — highlight escape squares + suggested reducer
            const trap = v5.trap_opportunity;
            const trapArrows = [];

            // Green arrow for suggested blocking move
            if (trap.reduction_moves && trap.reduction_moves.length > 0) {
              const reducer = trap.reduction_moves[0];
              if (reducer.from && reducer.to) {
                trapArrows.push([reducer.from, reducer.to, "green"]);
              }
            }

            // Red arrow pointing at the trapped piece (from nearest attacker if any)
            // For now just show the suggested move
            if (trapArrows.length > 0) {
              setCoachArrows(trapArrows);
              setTimeout(() => setCoachArrows([]), 8000);
            }
          } else {
            setCoachArrows([]);
          }
        }

        // Behavioral coaching (Smart Coach)
        setBehavioralCoaching(data.behavioral_coaching || null);
      }
    } catch (error) {
      console.error("Error fetching user move coaching:", error);
    } finally {
      setLoadingFeedback(false);
    }
  };
  
  // Phase 2: Fetch coach's move explanation (called AFTER coach responds)
  const fetchCoachMoveExplanation = async (sessionId) => {
    if (!sessionId) return;

    try {
      const response = await fetch(`${API}/coach/play/v5/interactive-feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ session_id: sessionId, phase: "coach_move" })
      });

      if (response.ok) {
        const data = await response.json();

        // PLAY MODE: Skip all coaching state updates
        if (gameMode === "play") return;
        console.log("[COACH-MOVE-DEBUG] Full response:", JSON.stringify({
          coach_move_coaching: data.coach_move_coaching ? "YES" : "NO",
          pre_move_trap: data.pre_move_trap ? "YES" : "NO",
          behavioral_coaching: data.behavioral_coaching ? "YES" : "NO"
        }));

        if (data.coach_move_coaching) {
          console.log("[V2-DEBUG] Coach move coaching received:", JSON.stringify({
            v2_intent: data.coach_move_coaching.v2_intent,
            v2_label: data.coach_move_coaching.v2_label,
            v2_explanation: data.coach_move_coaching.v2_explanation,
            explanation: data.coach_move_coaching.explanation,
            move_san: data.coach_move_coaching.move_san,
          }));
          setInteractiveCoaching(prev => ({
            ...prev,
            coachMoveCoaching: data.coach_move_coaching
          }));
        }

        // Pre-move trap prompt — show BEFORE user's next move
        if (data.pre_move_trap) {
          setPreMoveTrap(data.pre_move_trap);
          // Show trap arrows on board
          if (data.pre_move_trap.reduction_moves?.length > 0) {
            const r = data.pre_move_trap.reduction_moves[0];
            if (r.from && r.to) {
              setCoachArrows([[r.from, r.to, "green"]]);
              setTimeout(() => setCoachArrows([]), 10000);
            }
          }
        } else {
          setPreMoveTrap(null);
        }
      }
    } catch (error) {
      console.error("Error fetching coach move explanation:", error);
    }
  };
  
  // Combined fetch for resume/trigger (gets both at once)
  const fetchInteractiveCoaching = async (sessionId, phase = null) => {
    if (!sessionId) {
      console.log("[V2-FLOW] fetchInteractiveCoaching called with no sessionId — skipping");
      return;
    }

    console.log("[V2-FLOW] fetchInteractiveCoaching START for session:", sessionId);
    setLoadingFeedback(true);

    try {
      // Client-side eval for the just-played user move (browser WASM): await the
      // stashed promise (already running since the move was made) and pass it so the
      // server skips its ~2s quick_stockfish_eval recompute. Absent → server eval.
      let _clientEval = null;
      const _ce = clientEvalRef.current;
      if (_ce && _ce.promise) {
        try {
          const facts = await _ce.promise;
          if (facts) {
            _clientEval = {
              best_move: facts.best_move,
              eval_before: facts.eval_before,
              eval_after: facts.eval_after,
              pv_after_played: facts.pv_after_played,
              pv_after_best: facts.pv_after_best,
            };
          }
        } catch (e) { /* fall back to server eval */ }
      }
      const response = await fetch(`${API}/coach/play/v5/interactive-feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          session_id: sessionId,
          ...(phase ? { phase } : {}),                 // "user_move" => only the user card
          ...(_clientEval ? { client_eval: _clientEval } : {}),
        })
      });

      console.log("[V2-FLOW] interactive-feedback response status:", response.status);

      if (response.ok) {
        const data = await response.json();

        // Log EVERYTHING we received
        console.log("[V2-COACHING] === FULL RESPONSE ===");
        console.log("[USER-MOVE-DEBUG] Play Mode Check - user_move_coaching is:", data.user_move_coaching === null ? "NULL" : (data.user_move_coaching ? "YES" : "NO"));
        console.log("[V2-COACHING] user_move_coaching:", data.user_move_coaching ? JSON.stringify({
          severity: data.user_move_coaching.severity,
          narrative: data.user_move_coaching.narrative?.substring(0, 80),
          fundamental_violated: data.user_move_coaching.fundamental_violated,
          fundamental_label: data.user_move_coaching.fundamental_label,
          socratic_question: data.user_move_coaching.socratic_question?.substring(0, 80),
          socratic_hint: data.user_move_coaching.socratic_hint?.substring(0, 80),
          hide_best_move: data.user_move_coaching.hide_best_move,
          checklist_snapshot: data.user_move_coaching.checklist_snapshot,
          best_move: data.user_move_coaching.best_move,
          cp_loss: data.user_move_coaching.cp_loss,
          eval_label: data.user_move_coaching.eval_label,
          position_read: data.user_move_coaching.position_read ? "YES" : "NO",
          trap_opportunity: data.user_move_coaching.trap_opportunity ? "YES" : "NO",
        }) : "NONE");

        console.log("[V2-COACHING] coach_move_coaching:", data.coach_move_coaching ? JSON.stringify({
          move_san: data.coach_move_coaching.move_san,
          explanation: data.coach_move_coaching.explanation?.substring(0, 80),
          plan: data.coach_move_coaching.plan?.substring(0, 80),
          hint_for_user: data.coach_move_coaching.hint_for_user?.substring(0, 80),
          teaching_point: data.coach_move_coaching.teaching_point?.substring(0, 80),
          v2_intent: data.coach_move_coaching.v2_intent,
          v2_label: data.coach_move_coaching.v2_label,
          threats: data.coach_move_coaching.threats,
        }) : "NONE");

        console.log("[V2-COACHING] behavioral:", data.behavioral_coaching ? "YES" : "NO");
        console.log("[V2-COACHING] pre_move_trap:", data.pre_move_trap ? "YES" : "NO");

        if (phase !== "user_move" && data.geometry_moment) {
          setGeometryMoment(data.geometry_moment);
          setCoachMoveExplanation(null);
        }

        setInteractiveCoaching(prev => ({
          ...(prev || {}),
          userMoveCoaching: data.user_move_coaching || null,
          trapResult: data.trap_result || null,
          // On a user-move-only fetch the coach hasn't replied yet — keep the existing
          // coach card instead of clobbering it to null.
          ...(phase !== "user_move" ? { coachMoveCoaching: data.coach_move_coaching || null } : {}),
        }));

        if (data.user_move_coaching) {
          console.log("[V2-FLOW] Setting v5Coaching with severity:", data.user_move_coaching.severity);
          applyV5Coaching(data.user_move_coaching);

          // Coaching is NON-BLOCKING (Mohit 2026-07-07): show the feedback card
          // but NEVER freeze the board. The old lock-on-mistake + "I understand —
          // let me play" gate interrupted the game. The card still renders; the
          // player just keeps playing.
        } else {
          console.log("[V2-FLOW] No user_move_coaching in response");
          // Play Mode: clear coaching state and arrows
          applyV5Coaching(null);
          setCoachArrows([]);
        }

        // Non-blocking: the coach's teaching-move explanation ("Coach played Bd7…")
        // still shows, but we no longer freeze the board or force an "I see it —
        // let me play" click. (Mohit 2026-07-07 — the popups stopped the game.)

        // Update CommentaryPanel with v2 coach explanation (replaces generic text)
        setCoachMoveExplanation(
          data.coach_move_coaching?.explanation || null
        );
      } else {
        console.log("[V2-FLOW] interactive-feedback response NOT OK:", response.status);
      }
    } catch (error) {
      console.error("Error fetching interactive coaching:", error);
    } finally {
      // This function raised the "Coach is thinking…" shimmer and never
      // lowered it -- not on success, not on a non-OK response, not on a
      // throw. The spinner therefore stayed on screen ABOVE the coaching it
      // was waiting for, so every move looked like the coach was still
      // working after it had already answered. Seen on both phone and
      // desktop on 2026-12-08, four moves out of four.
      setLoadingFeedback(false);
    }
  };

  // Transform feedback message to fun V5 language
  const transformToFunLanguage = (feedback, severity) => {
    const move = feedback.user_move || "that move";
    const piece = feedback.piece_moved || "";
    
    // Fun language based on severity and piece
    if (severity === "good" || severity === "best") {
      const goodPhrases = [
        `Nice! ${move} is a solid choice!`,
        `Good thinking! ${move} works well here.`,
        `That's the spirit! ${move} keeps you in the game.`
      ];
      return goodPhrases[Math.floor(Math.random() * goodPhrases.length)];
    }
    
    if (piece?.toLowerCase().includes("knight") || move?.toLowerCase().startsWith("n")) {
      if (severity === "blunder" || severity === "mistake") {
        return `Naughty Knight! ${move} gets your Horsey in trouble!`;
      }
      return `Hmm, ${move} - what's your Horsey doing there?`;
    }
    
    if (piece?.toLowerCase().includes("bishop") || move?.toLowerCase().startsWith("b")) {
      return `Your Slicey Boi looks a bit sad after ${move}!`;
    }
    
    if (piece?.toLowerCase().includes("pawn") || /^[a-h]/.test(move?.toLowerCase() || "")) {
      return `Careful with ${move} - Little Soldiers can't go backwards!`;
    }
    
    if (severity === "blunder") {
      return `Oops! ${move} is a blunder - let's see why.`;
    }
    if (severity === "mistake") {
      return `${move} is a mistake - there was something better here.`;
    }
    if (severity === "inaccuracy") {
      return `${move} is okay, but there's a stronger idea here.`;
    }
    
    return feedback.coaching_message || feedback.explanation || `Let's look at ${move}.`;
  };
  
  // Transform existing feedback to candidate moves format
  const transformCandidates = (feedback) => {
    const candidates = [];
    
    // Add best move if available
    if (feedback.best_move && feedback.best_move !== feedback.user_move) {
      candidates.push({
        move: feedback.best_move,
        idea: feedback.best_move_explanation || `${feedback.best_move} was the engine's top choice`,
        type: feedback.best_move_type || "engine_choice",
        is_best: true
      });
    }
    
    // Add alternative moves if available
    if (feedback.alternative_moves) {
      for (const alt of feedback.alternative_moves.slice(0, 2)) {
        candidates.push({
          move: alt.move || alt,
          idea: alt.explanation || alt.idea || `${alt.move || alt} is another good option`,
          type: alt.type || "alternative",
          is_best: false
        });
      }
    }
    
    return candidates.length > 0 ? candidates : null;
  };

  // Fetch V5 coaching feedback - Same style as Lab!
  const fetchV5Coaching = async (moveSan, fenBefore, isUserMove = true, bestMove = null, pvAfterPlayed = [], cpLoss = 0) => {
    if (!session?.session_id) return;
    
    setLoadingFeedback(true);
    setIsCoachThinking(true);

    try {
      // Client-side eval first (no server Stockfish). On success it supplies the
      // full fact shape — eval_before/after, cp_loss, best_move, both PVs — which
      // routes the caption through the central door. On any miss we fall back to
      // the server-passed values. docs/pwc_client_eval_scope.md.
      const body = {
        session_id: session.session_id,
        move_san: moveSan,
        fen_before: fenBefore,
        is_user_move: isUserMove,
        best_move: bestMove,
        pv_after_played: pvAfterPlayed,
        cp_loss: cpLoss,
      };
      if (CLIENT_EVAL_ENABLED && sfReady) {
        try {
          const facts = await sfEvalMove(fenBefore, moveSan);
          if (facts) {
            body.eval_before = facts.eval_before;
            body.eval_after = facts.eval_after;
            body.cp_loss = facts.cp_loss;
            if (facts.best_move) body.best_move = facts.best_move;
            if (facts.pv_after_played?.length) body.pv_after_played = facts.pv_after_played;
            if (facts.pv_after_best?.length) body.pv_after_best = facts.pv_after_best;
          }
        } catch (e) {
          console.warn("[CoachPlay] client eval failed, using server fallback:", e);
        }
      }
      const response = await fetch(`${API}/coach/play/v5/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify(body)
      });
      
      if (response.ok) {
        const coaching = await response.json();
        applyV5Coaching({
          ...coaching,
          move_san: moveSan,
          fen_before: fenBefore
        });
        
        // Also update currentInsight for compatibility with existing UI
        setCurrentInsight({
          quality: coaching.severity === "good" ? "good" : 
                   coaching.severity === "inaccuracy" ? "inaccuracy" :
                   coaching.severity === "mistake" ? "mistake" :
                   coaching.severity === "blunder" ? "blunder" : "neutral",
          main_insight: coaching.narrative || "Let's continue playing.",
          why: coaching.consequence || coaching.current_problem,
          next_idea: coaching.your_plan_now || coaching.better_approach,
          has_better_move: coaching.best_move && coaching.best_move !== moveSan,
          can_explain: !!coaching.transferable_learning,
          deeper_explanation: coaching.transferable_learning,
          best_move: coaching.best_move,
          // V5 specific fields
          candidate_moves: coaching.candidate_moves,
          concept_id: coaching.concept_id
        });
      }
    } catch (error) {
      console.error("Error fetching V5 coaching:", error);
    } finally {
      setLoadingFeedback(false);
      setIsCoachThinking(false);
    }
  };

  // Handle concept acknowledgment
  const handleAcknowledgeConcept = async (conceptId) => {
    if (!conceptId) return;
    
    try {
      await fetch(`${API}/coach/v5/concept/acknowledge`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          concept_id: conceptId,
          session_id: session?.session_id
        })
      });
      
      setAcknowledgedConcepts(prev => new Set([...prev, conceptId]));
    } catch (error) {
      console.error("Error acknowledging concept:", error);
    }
  };

  // Show alternative move on board (for clickable candidate moves)
  const showAlternativeMove = (moveSan) => {
    // Get the fen_before from the user move coaching data
    const fenBefore = v5Coaching?.fen_before || interactiveCoaching?.userMoveCoaching?.fen_before;
    
    if (!fenBefore) {
      console.warn("No fen_before available for alternative move preview");
      return;
    }
    
    try {
      const chess = new Chess(fenBefore);
      const result = chess.move(moveSan);
      
      if (!result) {
        console.error("Invalid move:", moveSan, "from FEN:", fenBefore);
        return;
      }
      
      // Show the alternative position on the board
      setCurrentFen(chess.fen());
      setLastMove([result.from, result.to]);
      
      // Draw arrow on the board if possible
      if (boardRef.current?.drawArrows) {
        boardRef.current.drawArrows([[result.from, result.to, "blue"]]);
      }
      
      // Auto-revert back to the real position after 3 seconds
      setTimeout(() => {
        if (session?.current_fen) {
          setCurrentFen(session.current_fen);
          setLastMove(null);
          if (boardRef.current?.clearArrows) {
            boardRef.current.clearArrows();
          }
        }
      }, 3000);
    } catch (error) {
      console.error("Error showing alternative move:", error);
    }
  };

  const highlightMove = (uci) => {
    if (!uci || uci.length < 4) return;
    const from = uci.slice(0, 2);
    const to = uci.slice(2, 4);
    setLastMove([from, to]);
  };

  // Submit feedback on coach message
  const submitFeedback = async () => {
    if (!feedbackMessage || !feedbackType) return;
    
    try {
      // Submit basic feedback
      const response = await fetch(`${API}/coach/play/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          session_id: session?.session_id,
          message_id: feedbackMessage.id,
          feedback_type: feedbackType,
          comment: feedbackComment
        })
      });
      
      // If feedback type is "wrong" and user provided correction, submit to pattern learning
      if (feedbackType === "wrong" && feedbackCorrectPattern && feedbackMessage.context) {
        try {
          const patternResponse = await fetch(`${API}/coach/pattern-learning/feedback`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "include",
            body: JSON.stringify({
              position_fen: feedbackMessage.context.fen || session?.current_fen || "",
              move_played: feedbackMessage.context.move || "",
              move_san: feedbackMessage.context.move_san || feedbackMessage.context.move || "",
              system_classification: feedbackMessage.context.classification || "UNKNOWN",
              system_explanation: feedbackMessage.message || "",
              correct_classification: feedbackCorrectPattern,
              user_explanation: feedbackComment,
              eval_before: feedbackMessage.context.eval_before || 0,
              eval_after: feedbackMessage.context.eval_after || 0,
              best_move: feedbackMessage.context.best_move || "",
              pv_after_played: feedbackMessage.context.pv || [],
              game_id: session?.session_id || "",
              move_number: feedbackMessage.context.move_number || 0,
              user_color: session?.user_color || "white"
            })
          });
          
          if (patternResponse.ok) {
            const result = await patternResponse.json();
            if (result.corrected_explanation) {
              toast.success("Got it! The coach will learn from this.", {
                description: result.corrected_explanation.substring(0, 100) + "..."
              });
            } else {
              toast.success("Thanks! This helps the coach improve for everyone.");
            }
          }
        } catch (patternError) {
          console.error("Error submitting pattern learning feedback:", patternError);
          // Still show success for basic feedback
          toast.success("Thanks for your feedback!");
        }
      } else if (response.ok) {
        toast.success("Thanks for your feedback!");
      }
    } catch (error) {
      console.error("Error submitting feedback:", error);
    }
    
    // Reset feedback state
    setFeedbackMessage(null);
    setFeedbackType("");
    setFeedbackComment("");
    setFeedbackCorrectPattern("");
  };

  // Coach is thinking
  const [coachThinking, setCoachThinking] = useState(false);
  const [thinkingMessage, setThinkingMessage] = useState("");
  const [undoLoading, setUndoLoading] = useState(false);

  // Execute the move (called after guardian check passes or user confirms)
  const executeMove = async (moveSan, timeSpent, isOverride = false, riskType = null) => {
    // Playing the next move is the same learner choice as "Continue playing".
    // Persist that skip without delaying the move or mounting any placeholder.
    if (geometryMoment?.event_id && session?.session_id && !geometryMoment.revealed) {
      fetch(`${API}/coach/play/geometry-moment/respond`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: session.session_id,
          event_id: geometryMoment.event_id,
          action: "skip",
        }),
      }).catch(() => {});
    }

    const sessionId = session?.session_id;
    if (!sessionId || currentSessionIdRef.current !== sessionId) return false;
    const ownsSession = () => currentSessionIdRef.current === sessionId;
    // IMMEDIATELY clear all coaching state for clean transition
    applyV5Coaching(null);
    setGeometryMoment(null);
    setInteractiveCoaching({ userMoveCoaching: null, coachMoveCoaching: null });
    setBehavioralCoaching(null);
    setCurrentInsight(null);
    setConsequenceFeedback(null);
    setCurriculumFeedback(null);
    // Clear stale puzzle feedback — the response to this move will
    // either repopulate it (if user was answering an armed puzzle)
    // or leave it empty (normal move).
    setPuzzleFeedback(null);
    setIsCoachThinking(true);
    setLoadingFeedback(true);
    setEscapeSquaresQuiz(null);

    try {
      // If this is an override (user confirmed risky move), first log the confirmation
      if (isOverride) {
        const confirmResponse = await fetch(`${API}/coach/play/move/confirm`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({
            session_id: sessionId,
            move: moveSan,
            risk_level: riskType
          })
        });
        
        if (!ownsSession()) return false;
        if (confirmResponse.ok) {
          const confirmData = await confirmResponse.json();
          if (!ownsSession()) return false;
          // Update remaining interventions
          if (confirmData.remaining_interventions !== undefined) {
            setRemainingInterventions(confirmData.remaining_interventions);
          }
        }
        // Continue to execute the move even if confirm fails
      }
      
      // Now execute the actual move via /move endpoint
      const response = await fetch(`${API}/coach/play/move`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          session_id: sessionId,
          move: moveSan,
          thinking_time_ms: Math.round(timeSpent * 1000),
          time_spent: timeSpent,
        })
      });

      // Read body once to avoid "body stream already read" errors
      const data = await response.json();
      if (!ownsSession()) return false;
      if (data.coach_moving) {
        waitForTheCoachAgain(sessionId, data);
        return false;
      }
      if (!response.ok) {
        toast.error(data.detail || "Invalid move");
        return false;
      }
      if (unifiedExperience && !unifiedFirstMoveTrackedRef.current) {
        unifiedFirstMoveTrackedRef.current = true;
        track(ANALYTICS_EVENTS.PWC_UNIFIED_FIRST_MOVE, {
          experience_version: "unified_v1",
          game_mode: gameMode,
        });
      }

      // Objective practice: grade the ONE move the position was about, and
      // record it against the objective. Only the first move counts -- the
      // position was chosen for a single decision, and everything after it is
      // an ordinary game. docs/objective_practice_connection_scope.md.
      if (practiceMode
          && practicePosition?.objectiveKey
          && practicePosition?.fen
          && !practiceGradedRef.current) {
        practiceGradedRef.current = true;
        // Clock practice is graded on two things the objective grader does
        // not know: the move keeps the result, and it was made in time.
        const clockTry = Boolean(practicePosition.clock);
        fetch(`${API}/coach/play/${clockTry ? "clock-practice/attempt" : "practice-attempt"}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify(clockTry ? {
            position_id: practicePosition.positionId,
            fen: practicePosition.fen,
            move: moveSan,
            seconds: timeSpent,
            session_id: sessionId,
          } : {
            position_id: practicePosition.positionId,
            fen: practicePosition.fen,
            objective_key: practicePosition.objectiveKey,
            move: moveSan,
            seconds: timeSpent,
            session_id: sessionId,
            target_moves: practicePosition.targetMoves || null,
            assistance: practicePosition.hint || practiceWarnedRef.current ? "hint_shown" : "none",
          }),
        })
          .then((res) => (res.ok ? res.json() : null))
          .then((graded) => {
            if (!graded?.coaching) return;
            setPracticeVerdict(graded);
            if (clockTry && graded.code) {
              setPracticePosition((prev) => (prev ? {
                ...prev, results: [...(prev.results || []), graded.code],
              } : prev));
            }
            // Open the sheet on a phone. The collapsed peek is 190px and the
            // verdict was being cut off mid-word behind the Moves bar
            // (measured on a 390x844 screen, 2026-12-08). This is the coach
            // answering the one question the board was opened for; it should
            // not arrive clipped behind a handle the student has to find.
            // A clock answer is held instead (unifiedHold), board in view.
            if (!clockTry || !unifiedExperience) setCoachSheetOpen(true);
          })
          .catch(() => {
            // The game carries on. A verdict we could not fetch is better
            // left unsaid than guessed at.
            practiceGradedRef.current = false;
          });
      }
      
      // CURRICULUM ENFORCEMENT: Backend rejected the move
      if (data.curriculum_redirect) {
        toast.error(data.message || "That's not the right move for this lesson.", { duration: 4000 });
        setIsCoachThinking(false);
        setLoadingFeedback(false);
        return false;
      }
      
      // Store curriculum feedback for display in right panel
      if (data.curriculum_feedback) {
        setCurriculumFeedback(data.curriculum_feedback);
      } else {
        setCurriculumFeedback(null);
      }

      // Punishment-puzzle feedback — populated when the user just
      // answered an armed puzzle. The card shows solved/close/missed
      // until the next coach move arrives.
      if (data.puzzle_feedback) {
        setPuzzleFeedback(data.puzzle_feedback);
      }
      
      // Handle consequence feedback from pedagogical opponent
      if (data.consequence_feedback) {
        setConsequenceFeedback(data.consequence_feedback);
        // Unhide eval bar now that user has responded
        setHideEvalBar(false);
      }
      
      // Handle pedagogical state update
      if (data.pedagogical) {
        const ped = data.pedagogical;
        setHideEvalBar(ped.hide_eval || false);
        setOpportunitiesFound(ped.opportunities_found || 0);
        setOpportunitiesMissed(ped.opportunities_missed || 0);
      }
      
      // Update board with user's move immediately - only if we have valid FEN
      if (data.current_fen) {
        setCurrentFen(data.current_fen);
      }
      setIsPlayerTurn(false);
      
      // Check if game is over after user's move
      if (data.game_over) {
        setGameOver(true);
        setGameResult(data.result);
        // Here the coach says it himself, in the panel.
        if (data.result === "win" && !unifiedExperience) {
          toast.success("You won! Great game!");
        }
        return true;
      }
      
      // Show coach thinking state
      if (data.awaiting_coach) {
        // Explain the USER's move RIGHT NOW — don't make them wait for the coach to
        // reply. phase="user_move" returns only the user card (its eval is already
        // computed by evaluate-pending); the coach card still arrives after the coach
        // moves via the existing post-coach fetch. (Mohit 2026-06-27.)
        if (!unifiedExperience) {
          fetchInteractiveCoaching(sessionId, "user_move");
        }

        setCoachThinking(true);
        setThinkingMessage(THINKING_MESSAGES[Math.floor(Math.random() * THINKING_MESSAGES.length)]);
        
        // Skip V5 feedback — the new coaching system (evaluate-pending + coachFlow)
        // already provides fundamentals, commentary, and coaching decisions.
        // V5 was the old system and would show duplicate/conflicting messages.
        setLoadingFeedback(false);
        setIsCoachThinking(false);
        
        // Add thinking message to chat
        setChatMessages(prev => [...prev.filter(m => m.type !== "thinking"), {
          type: "thinking",
          message: THINKING_MESSAGES[Math.floor(Math.random() * THINKING_MESSAGES.length)],
          timestamp: Date.now()
        }]);
        
        // Poll for coach's response
        pollForCoachResponse(sessionId);
      } else {
        // No coach response expected - clear loading state
        setLoadingFeedback(false);
        setIsCoachThinking(false);
      }

      return true;
    } catch (error) {
      if (!ownsSession()) return false;
      console.error("Move error:", error);
      toast.error("Connection error. Please try again.");
      setIsPlayerTurn(true);
      setIsCoachThinking(false);
      setLoadingFeedback(false);
      return false;
    }
  };

  useLayoutEffect(() => {
    executeMoveRef.current = {
      sessionId: session?.session_id || null,
      execute: executeMove,
    };
  });

  const executeMoveForSession = useCallback((sessionId, moveSan, timeSpent) => {
    const current = executeMoveRef.current;
    if (
      !sessionId ||
      currentSessionIdRef.current !== sessionId ||
      current?.sessionId !== sessionId
    ) return Promise.resolve(false);
    return current.execute(moveSan, timeSpent);
  }, []);
  
  // Poll for coach's move and messages
  // The coach still owes its reply to the last move: a deploy can kill the task
  // that makes it (tester, 2026-12-14, game 40f8b01f). The server has restarted
  // it and answered `coach_moving`; the move just tried was NOT played. Go back
  // to waiting instead of handing the student a board where nothing they play
  // counts.
  const waitForTheCoachAgain = (sessionId, data) => {
    if (data.current_fen) setCurrentFen(data.current_fen);
    setIsPlayerTurn(false);
    setIsCoachThinking(false);
    setLoadingFeedback(false);
    setCoachThinking(true);
    setThinkingMessage(THINKING_MESSAGES[Math.floor(Math.random() * THINKING_MESSAGES.length)]);
    toast.info(data.detail || "Your coach is still choosing a move. One moment.");
    pollForCoachResponse(sessionId);
  };

  const pollForCoachResponse = (expectedSessionId) => {
    if (!expectedSessionId || currentSessionIdRef.current !== expectedSessionId) return;
    invalidateCoachResponsePoll();
    const generation = coachResponsePollGenerationRef.current;
    const controller = new AbortController();
    coachResponsePollAbortRef.current = controller;
    // 2026-12-09 — the wait the player feels was mostly this timer, not the
    // server. A flat 2000ms meant a coach reply that was ready at 1.1s still
    // sat on screen as "thinking" until the 2.0s tick: about a second of dead
    // air added to every single move. Ramp instead: check finely for the first
    // few seconds, then back off so a genuinely long think doesn't hammer the
    // API. The cumulative budget is deliberately kept at ~60s, the same as the
    // old 30 x 2000ms, so nothing times out sooner than before.
    const POLL_RAMP_MS = [250, 500, 1000, 2000];
    const delayForAttempt = (n) => {
      if (n <= 8) return POLL_RAMP_MS[0];    // 0.0 - 2.0s
      if (n <= 16) return POLL_RAMP_MS[1];   // 2.0 - 6.0s
      if (n <= 26) return POLL_RAMP_MS[2];   // 6.0 - 16.0s
      return POLL_RAMP_MS[3];                // 16.0 - 60.0s
    };
    const maxAttempts = 48;
    let attempts = 0;
    let inFlight = false;
    // After the first minute: one look every 2 s, and a fresh check of whether the
    // coach still owes the move every 21 looks.
    const SLOW_POLL_FROM = 27;
    let toldStillWaiting = false;
    const ownsPoll = () => (
      !controller.signal.aborted &&
      generation === coachResponsePollGenerationRef.current &&
      currentSessionIdRef.current === expectedSessionId
    );
    const finishPoll = () => {
      if (generation !== coachResponsePollGenerationRef.current) return;
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
      pollFnRef.current = null;
      if (coachResponsePollAbortRef.current === controller) {
        coachResponsePollAbortRef.current = null;
      }
    };
    const scheduleNext = (poll) => {
      if (!ownsPoll()) return;
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      pollTimerRef.current = setTimeout(poll, delayForAttempt(attempts));
    };

    const poll = async () => {
      if (!ownsPoll() || inFlight) return;
      inFlight = true;
      try {
        if (attempts >= maxAttempts) {
          console.warn("[CoachPlay] Poll timeout after", maxAttempts, "attempts");
          const lastCheck = await fetch(`${API}/coach/play/state/${expectedSessionId}`, {
            credentials: "include",
            signal: controller.signal,
          });
          if (!ownsPoll()) return;
          let lastData = null;
          if (lastCheck.ok) {
            lastData = await lastCheck.json();
            if (!ownsPoll()) return;
            if (lastData.game_over || lastData.session?.status === "completed") {
              setGameOver(true);
              setGameResult(lastData.session?.result || "draw");
              setCoachThinking(false);
              setIsCoachThinking(false);
              setLoadingFeedback(false);
              setSession(lastData.session);
              if (lastData.current_fen) setCurrentFen(lastData.current_fen);
              finishPoll();
              return;
            }
            if (!lastData.session?.coach_move_pending && lastData.current_fen) {
              setSession(lastData.session);
              setCurrentFen(lastData.current_fen);
              setIsPlayerTurn(true);
              setCoachThinking(false);
              setIsCoachThinking(false);
              setLoadingFeedback(false);
              setMoveStartTime(Date.now());
              finishPoll();
              return;
            }
          }
          if (!ownsPoll()) return;
          // Never hand the board back while the coach still owes its reply:
          // every move would land on the coach's turn and be refused. Reading
          // /state is also what restarts a reply a deploy killed. Keep waiting.
          const coachStillOwes = lastCheck.ok
            ? Boolean(lastData?.session?.coach_move_pending) && lastData?.is_player_turn !== true
            : lastCheck.status >= 500;
          if (coachStillOwes) {
            if (!toldStillWaiting) {
              toldStillWaiting = true;
              toast.info("Your coach is taking longer than usual. Still waiting for the reply.");
            }
            attempts = SLOW_POLL_FROM;
            scheduleNext(poll);
            return;
          }
          setCoachThinking(false);
          setIsCoachThinking(false);
          setLoadingFeedback(false);
          setIsPlayerTurn(true);
          setMoveStartTime(Date.now());
          toast.error("Coach took too long to respond. Your turn.");
          finishPoll();
          return;
        }

        attempts += 1;
        const response = await fetch(`${API}/coach/play/state/${expectedSessionId}`, {
          credentials: "include",
          signal: controller.signal,
        });
        if (!ownsPoll()) return;

        if (response.ok) {
          const data = await response.json();
          if (!ownsPoll()) return;

          if (!unifiedExperience && PREDICT_MOVE_ENABLED && data.session?.pending_prediction && !pendingPrediction) {
            const prediction = data.session.pending_prediction;
            if (prediction.options?.length) {
              setPendingPrediction({ options: prediction.options, prompt: "What do you think I'll play?" });
              setCoachThinking(false);
              finishPoll();
              return;
            }
          }

          if (data.session && !data.session.coach_move_pending) {
            setChatMessages(prev => prev.filter(m => m.type !== "thinking"));
            setSession(data.session);
            if (data.current_fen) setCurrentFen(data.current_fen);
            if (data.evaluation) setEvaluation(data.evaluation);
            if (data.pedagogical) {
              const ped = data.pedagogical;
              setHideEvalBar(ped.hide_eval || false);
              setOpportunitiesFound(ped.opportunities_found || 0);
              setOpportunitiesMissed(ped.opportunities_missed || 0);
            }
            if (!unifiedExperience) {
              setOpeningGuidance(data.opening_teaching || null);
            }

            const lastMove = data.session.last_coach_move;
            if (lastMove?.uci) {
              highlightMove(lastMove.uci);
              setCoachLastMoveSquare(lastMove.uci.slice(2, 4));
            }
            if (lastMove?.move || lastMove?.san) setLastCoachMoveSan(lastMove.san || lastMove.move);
            setCoachMoveExplanation(lastMove?.explanation || null);

            if (data.game_over || data.session.status === "completed") {
              setGameOver(true);
              setGameResult(data.session.result);
              if (unifiedExperience) {
                // The coach says it himself, in the panel.
              } else if (data.session.result === "loss") {
                toast.info("I won that one — but that's not the point. Let's see what you can take from it.");
              } else if (data.session.result === "draw") {
                toast.info("It's a draw.");
              }
            } else {
              setIsPlayerTurn(data.is_player_turn ?? true);
              setMoveStartTime(Date.now());
              if (!unifiedExperience && openingIdeas.length) {
                setGamePly(prev => prev + 1);
              }
              if (!unifiedExperience) checkEscapeSquares();
            }

            setCoachThinking(false);
            if (!unifiedExperience) {
              fetchInteractiveCoaching(expectedSessionId);
            } else {
              // Legacy clears these when its captions arrive. Unified has no
              // such fetch, so the panel went on saying "I'm choosing my
              // reply" through the whole of the student's turn.
              setIsCoachThinking(false);
              setLoadingFeedback(false);
            }
            finishPoll();
            return;
          }
        }

        if (attempts <= 3 || attempts % 30 === 0) {
          console.log("[CoachPlay] Poll attempt", attempts, "- coach still thinking");
        }
        scheduleNext(poll);
      } catch (error) {
        if (error?.name !== "AbortError" && ownsPoll()) {
          console.error("[CoachPlay] Poll error:", error);
          scheduleNext(poll);
        }
      } finally {
        inFlight = false;
      }
    };

    pollFnRef.current = poll;
    poll();
  };
  
  // Request on-demand position explanation
  const requestPositionExplanation = async () => {
    if (!session) return;
    
    setIsCoachThinking(true);
    
    // Add user request to chat
    setChatMessages(prev => [...prev, {
      type: "user",
      message: "Coach, explain my position!",
      timestamp: Date.now()
    }]);
    
    try {
      const response = await fetch(`${API}/coach/play/explain-position`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          session_id: session.session_id
        })
      });
      
      if (response.ok) {
        const data = await response.json();
        
        // Build a comprehensive explanation message
        let explanationParts = [];
        
        if (data.explanation?.structure_name) {
          explanationParts.push(`**Position Type: ${data.explanation.structure_name}**`);
        }
        
        if (data.explanation?.game_phase) {
          explanationParts.push(`You're in the ${data.explanation.game_phase} phase.`);
        }
        
        if (data.explanation?.main_idea) {
          explanationParts.push(data.explanation.main_idea);
        }
        
        if (data.explanation?.key_characteristics?.length > 0) {
          explanationParts.push("\n**Key features:**");
          data.explanation.key_characteristics.forEach(c => {
            explanationParts.push(`• ${c}`);
          });
        }
        
        if (data.plans?.length > 0) {
          explanationParts.push(`\n**Your strategic plan:** ${data.plans[0].name}`);
          explanationParts.push(data.plans[0].description);
        }
        
        if (data.tips?.length > 0) {
          explanationParts.push("\n**Tips:**");
          data.tips.forEach(tip => {
            explanationParts.push(`• ${tip}`);
          });
        }
        
        const fullMessage = explanationParts.join("\n");
        
        setChatMessages(prev => [...prev, {
          id: `explain_${Date.now()}`,
          type: "coach",
          message: fullMessage || "Let me analyze this position for you...",
          trigger: "position_explanation",
          timestamp: Date.now()
        }]);
        
        // Also set as current insight for the clean UI
        setCurrentInsight({
          quality: "info",
          main_insight: data.explanation?.main_idea || "Position analyzed",
          why: data.plans?.[0]?.description || null,
          next_idea: data.tips?.[0] || null,
          can_explain: false
        });
      } else {
        setChatMessages(prev => [...prev, {
          type: "coach",
          message: "I couldn't analyze this position right now. Try again!",
          timestamp: Date.now()
        }]);
      }
    } catch (error) {
      console.error("Position explanation error:", error);
      setChatMessages(prev => [...prev, {
        type: "coach",
        message: "Sorry, something went wrong. Let me try again later.",
        timestamp: Date.now()
      }]);
    } finally {
      setIsCoachThinking(false);
    }
  };
  
  // On a phone the chat lives in the sheet, so opening one opens the other.
  const openChat = () => {
    setChatOpen(true);
    // Here the answer is read in the resting sheet, with the board in view.
    if (!unifiedExperience) setCoachSheetOpen(true);
  };
  const studentMoves = (session?.move_history || []).filter((m) => m?.by === "player").length;
  useEffect(() => {
    if (unifiedExperience) setChatOpen(false);
  }, [unifiedExperience, studentMoves, gameOver]);

  // Send chat message to coach
  const sendChatMessage = async (directMessage = null) => {
    const messageToSend = directMessage || chatInput.trim();
    if (!messageToSend || !session) return;
    
    if (!directMessage) {
      setChatInput("");
    }
    
    // Special handling for "Explain my position" prompt
    if (messageToSend === "Explain my position") {
      await requestPositionExplanation();
      return;
    }
    
    // Add user message to chat
    setChatMessages(prev => [...prev, {
      type: "user",
      message: messageToSend,
      timestamp: Date.now()
    }]);
    
    setIsSendingChat(true);
    
    try {
      const response = await fetch(`${API}/coach/play/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          session_id: session.session_id,
          message: messageToSend
        })
      });
      
      if (response.ok) {
        const data = await response.json();
        
        // Generate a client-side ID for feedback on chat responses
        const chatResponseId = `chat_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
        
        // Add coach response to chat (with id for feedback button!)
        setChatMessages(prev => [...prev, {
          id: chatResponseId,  // For feedback button
          type: "coach",
          message: data.response,
          trigger: "chat_response",  // Mark as chat response
          suggestion_arrow: data.suggestion_arrow,
          best_move: data.best_move,
          missed_tactic: data.missed_tactic,
          move_quality: data.move_quality,
          context: {
            user_question: messageToSend,
            fen: currentFen,
            best_move: data.best_move,
            move_quality: data.move_quality
          },
          timestamp: Date.now()
        }]);
        
        // Show suggestion arrow on board if available
        if (data.suggestion_arrow && boardRef.current) {
          const from = data.suggestion_arrow.slice(0, 2);
          const to = data.suggestion_arrow.slice(2, 4);
          boardRef.current.drawArrows([[from, to, "green"]]);
          
          // Clear arrow after 8 seconds
          setTimeout(() => {
            if (boardRef.current) {
              boardRef.current.clearArrows();
            }
          }, 8000);
        }
      }
    } catch (error) {
      console.error("Chat error:", error);
    } finally {
      setIsSendingChat(false);
    }
  };

  // Handle user confirming a risky move
  const confirmRiskyMove = async () => {
    if (!pendingMove) return;
    const sessionId = session?.session_id;
    if (!sessionId || currentSessionIdRef.current !== sessionId) return;
    const ownsSession = () => currentSessionIdRef.current === sessionId;
    
    const { moveSan, timeSpent, riskType, chess, originalFen } = pendingMove;
    
    // Update board to show the move
    setCurrentFen(chess.fen());
    setIsPlayerTurn(false);
    
    // Clear intervention state
    clearGuardian();
    
    // Clear coaching state for clean transition
    applyV5Coaching(null);
    setGeometryMoment(null);
    setInteractiveCoaching({ userMoveCoaching: null, coachMoveCoaching: null });
    setBehavioralCoaching(null);
    setCurrentInsight(null);
    setConsequenceFeedback(null);
    setIsCoachThinking(true);

    try {
      // Confirm endpoint processes the move AND triggers coach response
      const confirmResponse = await fetch(`${API}/coach/play/move/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          session_id: sessionId,
          move: moveSan,
          time_spent: timeSpent,
          risk_acknowledged: riskType
        })
      });

      const data = await confirmResponse.json();
      if (!ownsSession()) return;
      if (data.coach_moving) {
        waitForTheCoachAgain(sessionId, data);
        return;
      }
      
      if (!confirmResponse.ok) {
        toast.error(data.detail || "Move failed");
        setCurrentFen(originalFen);
        setIsPlayerTurn(true);
        setIsCoachThinking(false);
        setLoadingFeedback(false);
        return;
      }

      // Update remaining interventions
      if (data.remaining_interventions !== undefined) {
        setRemainingInterventions(data.remaining_interventions);
      }

      // Update board with confirmed position
      if (data.current_fen) {
        setCurrentFen(data.current_fen);
      }

      // Check game over
      if (data.game_over) {
        setGameOver(true);
        setGameResult(data.result);
        setIsCoachThinking(false);
        setLoadingFeedback(false);
        return;
      }

      // Coach is now thinking — poll for response
      if (data.awaiting_coach) {
        setCoachThinking(true);
        setThinkingMessage(THINKING_MESSAGES[Math.floor(Math.random() * THINKING_MESSAGES.length)]);
        fetchUserMoveCoaching(sessionId);
        pollForCoachResponse(sessionId);
      } else {
        // PLAY MODE: No coach response expected — immediately ready for next move
        setIsPlayerTurn(true);
        setIsCoachThinking(false);
        setLoadingFeedback(false);
        setMoveStartTime(Date.now());
      }
    } catch (error) {
      if (!ownsSession()) return;
      console.error("Confirm move error:", error);
      toast.error("Connection error. Please try again.");
      setCurrentFen(originalFen);
      setIsPlayerTurn(true);
      setIsCoachThinking(false);
      setLoadingFeedback(false);
    }
  };

  const tryAnotherUnifiedMove = useCallback(() => {
    if (!flowPendingMove) return;
    const originalFen = flowPendingMove.fenBefore;
    const shownAt = coachFlow.activeCoachingMoment?.shownAt;
    fetch(`${API}/coach/play/intervention/revise`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify({
        session_id: session?.session_id,
        uci: flowPendingMove.uci,
        move_index: coachFlow.activeCoachingMoment?.moveIndex || 0,
        interruption_duration_ms: shownAt
          ? Math.max(0, Date.now() - shownAt)
          : 0,
      }),
    }).catch(() => {});
    cancelFlowPendingMove();
    // He answered; give a phone its board back. Left open, the sheet covered
    // the squares he was just told to look at again.
    setCoachSheetOpen(false);
    setCurrentFen(originalFen);
    setLastMove(null);
    setUserLastMoveSquare(null);
    setIsPlayerTurn(true);
    setIsCoachThinking(false);
    setLoadingFeedback(false);
    if (boardRef.current?.setPosition) {
      boardRef.current.setPosition(originalFen);
    }
  }, [
    flowPendingMove,
    cancelFlowPendingMove,
    coachFlow.activeCoachingMoment,
    session?.session_id,
  ]);

  const commitUnifiedWarningMove = async (
    moveSan,
    timeSpent,
    interruptionDurationMs,
  ) => {
    const sessionId = session?.session_id;
    if (!sessionId || currentSessionIdRef.current !== sessionId) return false;
    const ownsSession = () => currentSessionIdRef.current === sessionId;
    setIsPlayerTurn(false);
    setIsCoachThinking(true);
    setLoadingFeedback(true);

    try {
      const response = await fetch(`${API}/coach/play/move/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          session_id: sessionId,
          move: moveSan,
          time_spent: timeSpent,
          risk_level: "verified_unified_warning",
          interruption_duration_ms: interruptionDurationMs,
        }),
      });
      const data = await response.json();
      if (!ownsSession()) return false;
      if (data.coach_moving) {
        waitForTheCoachAgain(sessionId, data);
        return false;
      }
      if (!response.ok || data.success === false) {
        toast.error(data.detail || data.message || "Move failed. Try another move.");
        setCurrentFen(flowPendingMove?.fenBefore || currentFen);
        setIsPlayerTurn(true);
        setIsCoachThinking(false);
        setLoadingFeedback(false);
        return false;
      }
      if (!unifiedFirstMoveTrackedRef.current) {
        unifiedFirstMoveTrackedRef.current = true;
        track(ANALYTICS_EVENTS.PWC_UNIFIED_FIRST_MOVE, {
          experience_version: "unified_v1",
          game_mode: gameMode,
        });
      }

      if (data.remaining_interventions !== undefined) {
        setRemainingInterventions(data.remaining_interventions);
      }
      if (data.current_fen) {
        setCurrentFen(data.current_fen);
        setSession(previous => previous
          ? { ...previous, current_fen: data.current_fen }
          : previous);
      }
      if (data.game_over) {
        setGameOver(true);
        setGameResult(data.result);
        setIsCoachThinking(false);
        setLoadingFeedback(false);
        return true;
      }
      if (data.awaiting_coach) {
        setCoachThinking(true);
        setThinkingMessage(
          THINKING_MESSAGES[Math.floor(Math.random() * THINKING_MESSAGES.length)]
        );
        pollForCoachResponse(sessionId);
      } else {
        setIsPlayerTurn(true);
        setIsCoachThinking(false);
        setLoadingFeedback(false);
      }
      return true;
    } catch (error) {
      if (!ownsSession()) return false;
      console.error("Unified confirm move error:", error);
      toast.error("Connection error. Your move was not committed.");
      setCurrentFen(flowPendingMove?.fenBefore || currentFen);
      setIsPlayerTurn(true);
      setIsCoachThinking(false);
      setLoadingFeedback(false);
      return false;
    }
  };

  const playOnAfterLoss = () => {
    setTakeBackDeclined(session?.session_id);
    setCoachSheetOpen(false);
  };

  const takeBackMove = async () => {
    const sessionId = session?.session_id;
    if (!takeBack || takeBackBusy) return;
    setTakeBackBusy(true);
    try {
      const done = await fetch(`${API}/coach/play/take-back`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ session_id: sessionId, fen: takeBack.fen }),
      });
      if (!done.ok) throw new Error("take-back refused");
      const read = await fetch(`${API}/coach/play/state/${sessionId}`, { credentials: "include" });
      const data = await read.json();
      if (currentSessionIdRef.current !== sessionId) return;
      cancelFlowPendingMove();
      setSession(data.session);
      setCurrentFen(data.current_fen);
      setTookBackTo(data.current_fen);
      setIsPlayerTurn(data.is_player_turn);
      if (data.evaluation) setEvaluation(data.evaluation);
      applyV5Coaching(null);
      setUnifiedHelp(null);
      setUserLastMoveSquare(null);
      const last = data.session?.move_history?.at(-1)?.uci;
      setLastMove(last ? [last.slice(0, 2), last.slice(2, 4)] : null);
      setMoveStartTime(Date.now());
    } catch (error) {
      console.error("take-back failed:", error);
      toast.error("I couldn’t take that move back. Let’s play on.");
      setTakeBackDeclined(sessionId);
    } finally {
      setTakeBackBusy(false);
      setCoachSheetOpen(false);
    }
  };

  const playUnifiedMoveAnyway = async () => {
    if (!flowPendingMove) return;
    const timeSpent = moveStartTime ? (Date.now() - moveStartTime) / 1000 : 0;
    const success = await coachFlow.acceptPendingMove(
      commitUnifiedWarningMove,
      timeSpent,
    );
    if (success) {
      setIsPlayerTurn(false);
      setCoachSheetOpen(false);
    }
  };

  const spokenHere = spokenAnswer?.fen === currentFen ? spokenAnswer : null;
  const requestUnifiedHelp = async (action) => {
    const sessionId = session?.session_id;
    if (!sessionId || !unifiedExperience || gameMode !== "coach") return;
    track(ANALYTICS_EVENTS.PWC_UNIFIED_HELP_REQUESTED, {
      experience_version: "unified_v1",
      game_mode: "coach",
      help_action: action,
    });
    setUnifiedHelpLoading(true);
    setSpokenAnswer(null);
    try {
      const response = await fetch(`${API}/coach/play/help`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ session_id: sessionId, action }),
      });
      const data = await response.json();
      if (currentSessionIdRef.current !== sessionId) return;
      if (!response.ok) {
        toast.error(data.detail || "Coach help is unavailable right now.");
        return;
      }
      setUnifiedHelp(data);
    } catch (error) {
      if (currentSessionIdRef.current === sessionId) {
        console.error("Unified coach help failed:", error);
        toast.error("Coach help is unavailable right now.");
      }
    } finally {
      if (currentSessionIdRef.current === sessionId) {
        setUnifiedHelpLoading(false);
      }
    }
  };

  const recordUnifiedPostgameAction = (actionKind) => {
    const sessionId = session?.session_id;
    if (!sessionId) return;
    track(ANALYTICS_EVENTS.PWC_UNIFIED_POSTGAME_ACTION, {
      experience_version: "unified_v1",
      game_mode: gameMode,
      action_kind: actionKind,
    });
    fetch(`${API}/coach/play/journey-event`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      keepalive: true,
      body: JSON.stringify({
        session_id: sessionId,
        event: "postgame_action",
        action_kind: actionKind,
      }),
    }).catch(() => {});
  };

  const makeMove = useCallback(async (sourceSquare, targetSquare, piece) => {
    // He is showing the coach the line he had in mind. The moves go into that
    // line, not into the game, and the engine does not answer -- he plays both
    // sides exactly as he saw it. Checked first so a demonstration can never
    // be posted as a real move.
    if (momentLine && !sessionMoment?.answered) {
      const probe = new Chess(momentLine.fen);
      let moveObj;
      try {
        moveObj = probe.move({ from: sourceSquare, to: targetSquare,
                               promotion: "q" });
      } catch { return false; }
      if (!moveObj) return false;
      setMomentLine((prev) => (prev ? {
        ...prev,
        fen: probe.fen(),
        moves: [...prev.moves, moveObj.san],
      } : prev));
      return true;
    }

    // If in teaching mode, use teaching move handler
    if (isInTeachingMode && activeLesson) {
      return await handleTeachingMove(sourceSquare, targetSquare);
    }

    // If in hold state, treat as move revision
    if (flowIsInHold) {
      if (unifiedExperience) {
        // Unified V1 makes the choice explicit in the coach panel. The board
        // stays on the preview until the player chooses one of those actions.
        return false;
      }
      const chess = new Chess(currentFen);
      let moveObj;
      try {
        moveObj = chess.move({
          from: sourceSquare,
          to: targetSquare,
          promotion: "q"
        });
      } catch { return false; }
      if (!moveObj) return false;

      // Cancel current hold and re-evaluate with new move
      cancelFlowPendingMove();
      // Reset board to pre-pending state
      const fenBefore = flowPendingMove?.fenBefore || currentFen;
      setCurrentFen(chess.fen());
      highlightMove(moveObj.from + moveObj.to);

      const timeSpent = moveStartTime ? (Date.now() - moveStartTime) / 1000 : 0;
      const moveData = {
        san: moveObj.san,
        uci: moveObj.from + moveObj.to + (moveObj.promotion || ""),
        from: moveObj.from,
        to: moveObj.to,
        promotion: moveObj.promotion || null,
        fenBefore: fenBefore,
        fenAfterPreview: chess.fen(),
        moveIndexPreview: (session?.move_history?.length || 0),
      };

      const { autoCommitted } = await handleFlowUserMove(
        moveData,
        (san, ts) => executeMoveForSession(session?.session_id, san, ts),
        timeSpent
      );

      if (autoCommitted) {
        setIsPlayerTurn(false);
      }
      return true;
    }

    // Never swallow a move silently. This guard returning false is invisible
    // to the player -- the piece simply does not move, with no error, no
    // toast and no request -- which is how a dead board can persist for a
    // whole session without producing a single bug report. Say why.
    if (!session || !isPlayerTurn || gameOver || !currentFen) {
      console.warn(
        "[CoachPlay] move blocked before any request was sent:",
        {
          hasSession: Boolean(session),
          isPlayerTurn,
          gameOver,
          hasFen: Boolean(currentFen),
          from: sourceSquare,
          to: targetSquare,
        }
      );
      return false;
    }
    if (unifiedExperience) setUnifiedHelp(null);

    // Clear coaching state for new move
    setCoachArrows([]);
    setPreMoveTrap(null);
    applyV5Coaching(null);
    setOpeningDeviation(null);
    setCoachMoveExplanation(null);

    // Try to make the move locally first
    const chess = new Chess(currentFen);
    let moveObj;
    try {
      moveObj = chess.move({
        from: sourceSquare,
        to: targetSquare,
        promotion: "q"
      });
    } catch {
      return false;
    }

    if (!moveObj) return false;

    // PLAY MODE: pure chess, no coaching — skip the entire evaluate-pending /
    // guardian / coaching-hold pipeline below and commit instantly. That
    // pipeline can enter a "critical hold" (coachFlow) or a guardian
    // "are you sure?" pause, both of which wait for an explicit clock-tap
    // or confirm that Play Mode's UI never surfaces — leaving real moves
    // stuck showing an uncommitted preview position forever ("coach's
    // move, king in check... game is now frozen").
    if (gameMode === "play") {
      const timeSpentPlay = moveStartTime ? (Date.now() - moveStartTime) / 1000 : 0;
      setCurrentFen(chess.fen());
      highlightMove(moveObj.from + moveObj.to);
      setUserLastMoveSquare(moveObj.to);
      setCoachLastMoveSquare(null);

      await executeMoveForSession(session?.session_id, moveObj.san, timeSpentPlay);
      setIsPlayerTurn(false);
      return true;
    }

    // Kick off client-side eval (browser WASM, non-blocking) for this user move so
    // the caption call can use it and skip the ~2s server recompute. The eval (~800ms)
    // runs while the coach thinks; fetchInteractiveCoaching awaits the stashed promise.
    // sfEvalMove self-guards on engine readiness (returns null if not ready), so no
    // stale-state check needed here.
    if (CLIENT_EVAL_ENABLED) {
      try {
        clientEvalRef.current = {
          fenBefore: currentFen, san: moveObj.san,
          promise: sfEvalMove(currentFen, moveObj.san),
        };
      } catch { clientEvalRef.current = null; }
    } else {
      clientEvalRef.current = null;
    }

    // OPENING DEVIATION CHECK — if teaching is active and user plays wrong move
    let deviationHandled = false;
    if (!unifiedExperience && openingIdeas.length && gamePly < openingIdeas.length) {
      const expected = openingIdeas[gamePly];
      const playedSan = moveObj.san.replace(/[+#]/g, "").toLowerCase();
      const expectedSan = (expected?.move || "").replace(/[+#]/g, "").toLowerCase();
      if (expectedSan && playedSan !== expectedSan) {
        // Check if this move matches ANOTHER variation of the same opening
        if (allBranches && branchPoint != null && gamePly === branchPoint) {
          const matchedBranch = Object.entries(allBranches).find(([key, b]) =>
            b.branch_move?.replace(/[+#]/g, "").toLowerCase() === playedSan
          );
          if (matchedBranch) {
            const [branchKey, branch] = matchedBranch;
            console.log("[CoachPlay] User played into variation:", branch.name, "(" + branchKey + ")");
            // Switch to this branch's ideas — it's a valid variation, not a deviation
            const commonIdeas = openingIdeas.slice(0, branchPoint);
            const branchIdeas = branch.ideas || [];
            setOpeningIdeas([...commonIdeas, ...branchIdeas]);
            setActiveBranch({ key: branchKey, name: branch.name, intro: branch.intro, branch_move: branch.branch_move, branch_point: branchPoint });
            setGamePly(prev => prev + 1);
            // Don't treat as deviation — fall through to normal move handling
            // Skip the rest of the deviation block
            setCurrentFen(chess.fen());
            highlightMove(moveObj.from + moveObj.to);
            const timeSpent2 = moveStartTime ? (Date.now() - moveStartTime) / 1000 : 0;
            const moveData2 = {
              san: moveObj.san, uci: moveObj.from + moveObj.to + (moveObj.promotion || ""),
              from: moveObj.from, to: moveObj.to, promotion: moveObj.promotion || null,
              fenBefore: currentFen, fenAfterPreview: chess.fen(),
              moveIndexPreview: (session?.move_history?.length || 0),
            };
            const { autoCommitted: ac2 } = await handleFlowUserMove(
              moveData2,
              (san, ts) => executeMoveForSession(session?.session_id, san, ts),
              timeSpent2,
            );
            if (ac2) setIsPlayerTurn(false);
            return true;
          }
        }

        console.log("[CoachPlay] Opening deviation:", moveObj.san, "expected:", expected.move);

        // Save ideas before clearing — may need to restore if move is rejected
        const savedIdeas = [...openingIdeas];
        // Immediately stop arrows — prevent the effect from re-setting them during async eval
        setOpeningIdeas([]);
        setCoachArrows([]);
        setFlowOpeningGuidance(null);

        // Show move on board temporarily so user sees what they played
        setCurrentFen(chess.fen());

        // Call evaluate-pending to check if this deviation is acceptable
        try {
          const evalRes = await fetch(`${API}/coach/play/evaluate-pending`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "include",
            body: JSON.stringify({
              sessionId: session.session_id,
              fenBefore: currentFen,
              uci: moveObj.from + moveObj.to + (moveObj.promotion || ""),
              moveIndexPreview: session?.move_history?.length || 0,
              userRating: session?.coaching_rating || session?.user_rating || 1200,
            }),
          });
          const evalData = evalRes.ok ? await evalRes.json() : null;
          const cpLoss = evalData?.moveEvaluation?.cpLoss || 0;
          const quality = evalData?.moveEvaluation?.moveQuality || "good";
          // An unfinished search reports "unknown" and a cpLoss of 0. Treating
          // that as "not a bad move" is the same mistake as labelling it good.
          const evalUsable = quality !== "unknown"
            && evalData?.moveEvaluation?.evalValid !== false;
          const isBadMove = evalUsable
            && (["mistake", "blunder"].includes(quality) || cpLoss > 100);

          console.log("[CoachPlay] Deviation eval:", quality, "cpLoss:", cpLoss, "bad:", isBadMove);

          if (isBadMove) {
            // BAD deviation — reset the move, explain why
            setCurrentFen(currentFen); // Reset board to before the move
            // Restore teaching ideas so user can try again with arrows
            setOpeningIdeas(savedIdeas);
            setOpeningDeviation({
              played: moveObj.san,
              expected: expected.move,
              idea: expected.idea,
              arrow: expected.arrow,
              branch: activeBranch?.name || selectedOpening,
              rejected: true,
              reason: evalData?.commentary?.summary
                || `${moveObj.san} loses position strength. The ${activeBranch?.name || "opening"} plan is ${expected.move}.`,
              quality,
              cpLoss,
            });
            // Show correct move arrow in green
            if (expected.arrow) {
              setCoachArrows([[expected.arrow[0], expected.arrow[1], "green"]]);
            }
            return false; // Move rejected — user must try again
          } else {
            // OK deviation — accept it, but stop teaching this line
            setOpeningDeviation({
              played: moveObj.san,
              expected: expected.move,
              idea: expected.idea,
              arrow: expected.arrow,
              branch: activeBranch?.name || selectedOpening,
              accepted: true,
              reason: `${moveObj.san} is a reasonable move, but it leaves the ${activeBranch?.name || "opening"} line. We'll continue from here.`,
            });
            // openingIdeas already cleared above — teaching is done
            // Increment ply and fall through to normal move handling
            setGamePly(prev => prev + 1);
            deviationHandled = true; // Skip guardian — we already evaluated this move
          }
        } catch (err) {
          console.warn("[CoachPlay] Deviation eval failed, accepting move:", err);
          setOpeningIdeas([]);
          // Fall through to normal move handling
        }
      }
    }

    // Calculate time spent
    const timeSpent = moveStartTime ? (Date.now() - moveStartTime) / 1000 : 0;

    // GUARDIAN CHECK: Evaluate move before making it
    // Skip if deviation check already evaluated this move via evaluate-pending.
    // Unified V1 is guarded too, but by the server inside evaluate-pending
    // (unified_pwc_coaching._guardian_stop): handleFlowUserMove below gets the
    // hold back and the coach panel shows the pause card. Calling /evaluate
    // here as well would search the move twice and ask twice.
    const guardianResult = (
      unifiedExperience || deviationHandled
        ? null
        : await evaluateMove(moveObj.san)
    );

    if (guardianResult?.should_intervene) {
      setGuardianPending(guardianResult, {
        moveSan: moveObj.san,
        moveObj: moveObj,
        timeSpent: timeSpent,
        riskType: guardianResult.risk_type,
        chess: chess,
        originalFen: currentFen
      });
      return false;
    }

    // ─── INSTANT BOARD UPDATE ─────
    // Increment ply for user's move (coach's response adds +1 in pollForCoachResponse)
    if (openingIdeas.length) setGamePly(prev => prev + 1);
    setCurrentFen(chess.fen());
    highlightMove(moveObj.from + moveObj.to);
    setUserLastMoveSquare(moveObj.to);
    setCoachLastMoveSquare(null);

    // ─── COACH FLOW: 400ms eval window ─────
    const moveData = {
      san: moveObj.san,
      uci: moveObj.from + moveObj.to + (moveObj.promotion || ""),
      from: moveObj.from,
      to: moveObj.to,
      promotion: moveObj.promotion || null,
      fenBefore: currentFen,
      fenAfterPreview: chess.fen(),
      moveIndexPreview: (session?.move_history?.length || 0),
    };

    console.log("[V2-FLOW] User move:", moveData.san, "— calling handleUserMove (evaluate-pending)");
    const { autoCommitted, moveQuality } = await handleFlowUserMove(
      moveData,
      (san, ts) => executeMoveForSession(session?.session_id, san, ts),
      timeSpent
    );
    console.log("[V2-FLOW] handleUserMove result: autoCommitted=", autoCommitted, "moveQuality=", moveQuality);

    // The board label no longer comes from evaluate-pending.
    //
    // It used to be painted here, immediately, so the player saw a verdict
    // without waiting. But evaluate-pending is fast_eval -- a nodes-limited
    // search around depth 8 -- and the label it produced was then overwritten
    // by the real evaluation. Measured over 25 games / 761 user moves,
    // depth 8 and depth 14 disagree on 20.5% of moves, and on 67 of them the
    // shallow search called a move a fault that the deep search called good.
    // One was Rd4: cp_loss 129 ("mistake") at depth 8, cp_loss 0 -- a perfect
    // move -- at depth 14.
    //
    // Reported by Mohit 2026-09-24: "it showed inaccuracy first and then after
    // 2 seconds showed as good, best in the position, this is so unpremium."
    //
    // Pinning the FIRST verdict would have pinned the least reliable one. So
    // the shallow search keeps its real job -- deciding whether to interrupt
    // before the move is committed -- and stops painting a word on the board.
    // The label now arrives from the real evaluation, about two seconds later,
    // and does not change afterwards.
    //
    // The same instinct is already in the comment this replaces: "unknown" was
    // dropped here because a move we never evaluated got a tick painted on it,
    // and "no verdict is better than a wrong one". This extends that from the
    // unevaluated case to the under-evaluated one.
    if (moveQuality && moveQuality !== "unknown") {
      console.log(
        "[V2-BOARD] evaluate-pending said", moveQuality,
        "- not painting it; waiting for the real evaluation"
      );
    }

    if (autoCommitted) {
      // Normal flow — move committed, wait for coach
      setIsPlayerTurn(false);
    }
    // If not auto-committed, we're in hold state — board shows the move,
    // but it's pending. Player can revise or tap clock to commit.

    return true;
  }, [
    session,
    currentFen,
    isPlayerTurn,
    gameOver,
    moveStartTime,
    momentLine,
    sessionMoment,
    isInTeachingMode,
    activeLesson,
    openingIdeas,
    gamePly,
    activeBranch,
    allBranches,
    branchPoint,
    selectedOpening,
    gameMode,
    unifiedExperience,
    CLIENT_EVAL_ENABLED,
    sfEvalMove,
    handleTeachingMove,
    flowIsInHold,
    cancelFlowPendingMove,
    flowPendingMove,
    handleFlowUserMove,
    executeMoveForSession,
    evaluateMove,
    setGuardianPending,
    setFlowOpeningGuidance,
  ]);

  const resignGame = async () => {
    if (!session) return;

    try {
      const response = await fetch(`${API}/coach/play/end`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          session_id: session.session_id,
          reason: "resigned"
        })
      });

      if (response.ok) {
        const data = await response.json();
        setGameOver(true);
        setGameResult("loss");
        setSummary(data.summary);
        setCprResult(data.cpr);
        setPlayerIdentity(data.identity);
        setCoachingLocked(false);
        if (!unifiedExperience) {
          toast.info("You resigned. Better luck next time!");
        }

        // Fetch improvement proof
        try {
          const proofRes = await fetch(`${API}/coach/play/improvement-proof`, {
            credentials: "include"
          });
          if (proofRes.ok) {
            const proof = await proofRes.json();
            if (proof.show_proof) setImprovementProof(proof);
          }
        } catch {}
      }
    } catch (error) {
      toast.error("Failed to resign");
    }
  };

  const flipBoard = () => {
    setBoardOrientation(prev => prev === "white" ? "black" : "white");
  };

  const newGame = () => {
    sessionLifecycleRequestRef.current += 1;
    resumeRequestRef.current += 1;
    startRequestRef.current += 1;
    invalidateCoachResponsePoll();
    setSession(null);
    setGameStarted(false);
    setGameOver(false);
    setGameResult(null);
    setSummary(null);
    setCprResult(null);
    setPlayerIdentity(null);
    setCurrentFen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
    setLastMove(null);
    setIsPlayerTurn(true);
    clearGuardian();
    resetTeachingState();
    // Reset move feedback
    setMoveFeedback(null);
    applyV5Coaching(null);
    setInteractiveCoaching({ userMoveCoaching: null, coachMoveCoaching: null });
    setBehavioralCoaching(null);
    setFundamentalViolations([]);
    coachFlow.resetFlow();
    setChatMessages([]);
    resetPlayerData();
    setEscapeSquaresQuiz(null);
    setOpeningIdeas([]);
    setGamePly(0);
    setActiveBranch(null);
    setAllBranches(null);
    setBranchPoint(null);
    setOpeningDeviation(null);
    setOpeningComplete(null);
    setOpeningTraps([]);
  };

  const canUndoLastMove = () => {
    if (!session || gameOver || undoLoading) return false;

    if (isInTeachingMode) {
      return Boolean(activeLesson && lessonInstruction);
    }

    return (session.move_history || []).some((move) => move.by === "player");
  };

  const handleUndoMove = async () => {
    if (!session?.session_id || undoLoading || gameOver) return;

    setUndoLoading(true);
    try {
      const response = await fetch(`${API}/coach/play/undo`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ session_id: session.session_id })
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || data.message || "Could not undo the move");
      }
      setCoachThinking(false);
      setLoadingFeedback(false);
      setMoveFeedback(null);
      setActiveTrapAlert(null);

      if (data.mode === "teaching") {
        if (data.teaching_fen) {
          setCurrentFen(data.teaching_fen);
        }
        if (data.instruction) {
          setLessonInstruction(data.instruction);
          setCurrentInsight({
            quality: "teaching",
            main_insight: data.message || `Undid ${data.undone_move}`,
            why: activeLesson?.opening_name ? `Back in ${activeLesson.opening_name}` : null,
            next_idea: nextLessonPrompt(data.instruction),
            has_better_move: false,
            can_explain: true,
            teaching_mode: true,
            lesson_name: activeLesson?.lesson_name,
            remaining_moves: data.instruction.remaining
          });
        }

        setChatMessages((prev) => [
          ...prev.filter((msg) => msg.type !== "thinking"),
          {
            type: "coach",
            trigger: "teaching",
            message: data.message || `Undid ${data.undone_move}`,
            timestamp: Date.now()
          }
        ]);
      } else {
        setSession(data.session);
        setCurrentFen(data.current_fen);
        setIsPlayerTurn(data.is_player_turn);
        setGameOver(data.game_over);
        setOpeningGuidance(data.opening_teaching || null);
        setEvaluation(data.evaluation || { score: 0, mate_in: null });

        const latestMove = data.session?.move_history?.[data.session.move_history.length - 1];
        if (latestMove?.uci) {
          setLastMove([latestMove.uci.slice(0, 2), latestMove.uci.slice(2, 4)]);
        } else {
          setLastMove(null);
        }

        setCurrentInsight(null);
        setChatMessages((prev) => prev.filter((msg) => {
          if (msg.type === "thinking") return false;
          const moveNumber = msg.context?.move_number;
          return !moveNumber || moveNumber < data.undone_move_number;
        }));
      }

      toast.success(data.message || "Undid your last move");
    } catch (error) {
      console.error("Undo move error:", error);
      toast.error(error.message || "Failed to undo move");
    } finally {
      setUndoLoading(false);
    }
  };

  const learnAnOpening = async () => {
    if (choosingOpeningRef.current) return;
    choosingOpeningRef.current = true;
    const start = startRequestRef.current;
    const lesson = await openingToLearn();
    choosingOpeningRef.current = false;
    if (start !== startRequestRef.current) return; // they began a game instead
    setOpeningLesson({ ...lesson, fromSetup: true });
  };

  // ========================================
  // RENDER
  // ========================================

  // Pre-game setup screen
  // Trap deep-link: skip the setup form — auto-launch is in flight.
  // A refused start (402) is not in flight any more; show the setup screen,
  // which can say so, instead of this line forever.
  if (!gameStarted && trapFromUrl && !upgradeInfo) {
    return (
      <Layout user={user}>
        <div className="flex items-center justify-center h-[60vh] text-muted-foreground text-sm">
          Setting up your trap practice…
        </div>
      </Layout>
    );
  }

  if (!gameStarted && openingLesson && unifiedExperience) {
    return (
      <OpeningLessonRoom
        user={user}
        lessonKey={openingLesson.key}
        color={openingLesson.color}
        objective={openingLesson.objective}
        starting={loading || startAfterLesson}
        onPlay={playTheLesson}
        onPlayAnyway={() => {
          setOpeningLesson(null);
          startGame({ gameMode: "coach" });
        }}
        onExit={() => (openingLesson.fromSetup ? setOpeningLesson(null) : navigate("/home"))}
      />
    );
  }

  if (!gameStarted && unifiedExperience) {
    return (
      <StartDoor
        user={user}
        loading={loading}
        experienceLoading={experienceLoading}
        experienceConfig={experienceConfig}
        upgradeInfo={upgradeInfo}
        practiceMode={practiceMode}
        practicePosition={practicePosition}
        selectedColor={selectedColor}
        setSelectedColor={setSelectedColor}
        startGame={(options) => {
          setGameMode(options.gameMode);
          startGame(options);
        }}
        onLearnOpening={learnAnOpening}
        onPlayLichess={onPlayLichess}
        onModeSelected={(mode) => track(
          ANALYTICS_EVENTS.PWC_UNIFIED_MODE_SELECTED,
          { experience_version: "unified_v1", game_mode: mode }
        )}
      />
    );
  }

  if (!gameStarted) {
    // `pwc-root` carries the PWC design tokens. The setup screen used to
    // render outside it, so a player met the app's own palette here and a
    // different one the moment the game started. One flow, one look.
    return (
      <div className="pwc-root">
      <CoachPlaySetup
        user={user}
        loading={loading}
        practiceMode={practiceMode}
        practicePosition={practicePosition}
        selectedColor={selectedColor}
        setSelectedColor={setSelectedColor}
        selectedOpening={selectedOpening}
        setSelectedOpening={setSelectedOpening}
        guidedMode={guidedMode}
        setGuidedMode={setGuidedMode}
        gameMode={gameMode}
        setGameMode={setGameMode}
        evidenceMode={evidenceMode}
        setEvidenceMode={setEvidenceMode}
        pastGamesHistory={pastGamesHistory}
        playerIdentityData={playerIdentityData}
        practiceSuggestion={practiceSuggestion}
        onStartObjectivePractice={startObjectivePractice}
        startGame={startGame}
        showPreGameStreakPopup={showPreGameStreakPopup}
        setShowPreGameStreakPopup={setShowPreGameStreakPopup}
        actuallyStartGame={actuallyStartGame}
        unifiedExperience={unifiedExperience}
        experienceLoading={experienceLoading}
        experienceConfig={experienceConfig}
        upgradeInfo={upgradeInfo}
        timeControl={timeControl}
        onPlayVsHuman={onPlayLichess}
        onUnifiedModeSelected={(mode) => track(
          ANALYTICS_EVENTS.PWC_UNIFIED_MODE_SELECTED,
          { experience_version: "unified_v1", game_mode: mode }
        )}
      />
      </div>
    );
  }

  // What my last move now threatens, while that position is on the board.
  const threatNow = isPlayerTurn && session?.coach_threat?.fen === currentFen
    ? session.coach_threat.text : null;
  // The coach just named a better move: point at it while those words are up.
  // Left behind by itself on the student's turn it reads as "play this now".
  const saidInstead = threatNow || takeBack || spokenHere?.answer || spokenHere?.loading
    || unifiedHelp?.answer || unifiedHelpLoading;
  const namedMove = gameOver || saidInstead || openingVoice?.speaking
    ? null : coachFlow.activeStripCoaching?.betterMove;
  const betterMoveArrow = namedMove ? [[namedMove.from, namedMove.to, "green"]] : [];

  const lastCoachMoveInGame = [...(session?.move_history || [])]
    .reverse()
    .find((entry) => entry?.by === "coach")?.move;

  // Game screen
  console.log("[CoachPlay] RENDERING - gameMode IS:", gameMode, "gameStarted:", gameStarted);
  return (
    <Layout user={user} fullBleed>
      {/* Predict-coach-move ("Call My Move") — shown before the coach's move is revealed; a fixed
          overlay so it can't disrupt the board layout. Tapping an option (or the continue button)
          always resolves it, so it can't hang the game. See docs/predict_coach_move_scope.md. */}
      {!unifiedExperience && pendingPrediction && (
        <div className="fixed z-50 top-24 right-6 w-80 max-w-[90vw]">
          <PredictMovePanel
            options={pendingPrediction.options}
            prompt={pendingPrediction.prompt}
            sessionId={session?.session_id}
            onComplete={() => {
              setPendingPrediction(null);
              // The coach move was deferred — apply it now (this reveals it + the coaching).
              if (session?.session_id) triggerCoachMove(session.session_id);
            }}
          />
        </div>
      )}
      {/* Rate-your-move ("grade your move") — shown before the verdict; fixed overlay, always
          resolvable (can't hang). onComplete re-fetches coaching to reveal the verdict. */}
      {!unifiedExperience && pendingRating && (
        <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-50 w-[92%] max-w-sm">
          <RateMovePanel
            playedMove={pendingRating.playedMove}
            fenBefore={pendingRating.fenBefore}
            actualQuality={pendingRating.actualQuality}
            revealText={pendingRating.revealText}
            sessionId={session?.session_id}
            onComplete={() => {
              setPendingRating(null);
              if (session?.session_id) fetchInteractiveCoaching(session.session_id);
            }}
          />
        </div>
      )}
      {/* Premium upsell modal — fires when /coach/play/start returns 402.
          Replaces the generic error toast with a clear path forward. */}
      {!unifiedExperience && upgradeInfo && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-zinc-900 border border-amber-500/30 rounded-xl max-w-md w-full p-6 shadow-2xl">
            <div className="flex items-start gap-3 mb-4">
              <div className="w-10 h-10 rounded-full bg-amber-500/15 flex items-center justify-center flex-shrink-0">
                <Target className="w-5 h-5 text-amber-400" />
              </div>
              <div className="flex-1">
                <h3 className="text-lg font-semibold text-foreground">
                  You've used today's free session
                </h3>
                <p className="text-sm text-muted-foreground mt-1">
                  Free tier gets one Play with Coach session per day. Come back tomorrow, or upgrade for unlimited coaching.
                </p>
              </div>
            </div>
            <div className="bg-amber-500/5 border border-amber-500/15 rounded-lg p-4 mb-4">
              <p className="text-xs uppercase tracking-wider text-amber-400 font-medium mb-2">
                ChessGuru Premium
              </p>
              <ul className="space-y-1.5 text-sm text-foreground">
                <li className="flex items-start gap-2">
                  <span className="text-amber-400 mt-0.5">·</span>
                  <span>Unlimited Play with Coach sessions</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="text-amber-400 mt-0.5">·</span>
                  <span>Opening theory notes on every move</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="text-amber-400 mt-0.5">·</span>
                  <span>Engine 2 — visual pattern detection</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="text-amber-400 mt-0.5">·</span>
                  <span>Unlimited puzzles + opening repertoire</span>
                </li>
              </ul>
              <p className="text-2xl font-bold text-foreground mt-3">
                ₹{upgradeInfo.price_inr || 149}
                <span className="text-sm font-normal text-muted-foreground"> / month</span>
              </p>
            </div>
            <div className="flex gap-2">
              <button
                onClick={() => setUpgradeInfo(null)}
                className="flex-1 px-4 py-2 rounded-lg border border-border text-sm text-foreground hover:bg-muted/50 transition-colors"
              >
                Later
              </button>
              <button
                onClick={() => navigate(upgradeInfo.upgrade_url || "/upgrade")}
                className="flex-1 px-4 py-2 rounded-lg bg-amber-500 text-zinc-900 text-sm font-medium hover:bg-amber-400 transition-colors"
              >
                Upgrade
              </button>
            </div>
          </div>
        </div>
      )}

      {/* The pre-game focus banner used to sit here. Removed 2026-09-23: it
          rendered focusRule.rule, and the sidebar's "Today's goal" card
          renders session_goal.text -- which resolve to the SAME sentence,
          because session_goal is built from the same focus bundle ("the same
          reader the FocusCard + session_goal_service use, so the goal card
          and the coach voice speak with one anchor").

          So the player was told the same thing twice on one screen, and the
          duplicate took a full row of height above the board -- on a page
          whose whole argument is that the board is the hero.

          The sidebar card is the one that stays: it lives where the coach
          lives and is pinned for the whole game, whereas this was dismissible
          and pre-game only. focusRule is still loaded and still drives the
          coaching logic; only the second rendering of it is gone. */}
      {/* ─── PWC responsive redesign (docs/pwc_responsive_redesign_scope.md) ──
          `.pwc-root` re-skins this subtree to the new design tokens (warm/amber)
          by overriding the shadcn CSS vars — scoped to PWC only. The shell below
          is responsive: two-column on desktop, board + coach bottom-sheet on
          mobile/tablet. Teaching logic in the child components is unchanged. */}
      <div className={`experience-page experience-pwc-page pwc-root flex flex-col flex-1 min-h-0${unifiedExperience ? " pwc-unified" : ""}`}>
      {/* The "Play with Coach / 15+10 / you - white" strip used to sit here in
          its own 44px band inside a max-w-[1320px] centred container. The
          reference layout has no such band: who you are playing, the time
          control and your colour live in the two bars that already frame the
          board. Removing it returns a row of height and stops the page
          reading as a document with a game inside it. */}
      {/* Page entrance — fade+rise on the game container (transform/opacity
          only; content stays interactive while animating in). */}
      <motion.div
        variants={fadeInUp}
        initial="initial"
        animate="animate"
        className="pwc-shell"
        data-testid="coach-play-game"
      >
        {/* Left: Board + controls */}
        <div className="pwc-board-col">
        {/* boardOrientation: a lesson can put the player on the other colour
            from the game -- an avoidance lesson makes you the victim, not the
            trapper. Face the board the way the lesson needs, or the only legal
            move belongs to the side at the far end. */}
        <CoachPlayBoard
          ref={boardRef}
          user={user}
          session={session}
          clockRunningSince={
            practiceMode && practicePosition?.clock && !(session?.move_history?.length)
              ? moveStartTime
              : null
          }
          clockPractice={Boolean(practiceMode && practicePosition?.clock)}
          clockTheirs={practiceMode && practicePosition?.clock ? practicePosition.theirSeconds ?? null : null}
          clockDone={clockAnswered}
          currentFen={momentLine ? momentLine.fen : currentFen}
          boardOrientation={
            isInTeachingMode && activeLesson?.user_color
              ? activeLesson.user_color
              : boardOrientation
          }
          gameMode={gameMode}
          lastMove={gameMode === "play" ? null : lastMove}
          isPlayerTurn={isPlayerTurn}
          gameOver={gameOver}
          evaluation={evaluation}
          selectedColor={selectedColor}
          unifiedExperience={unifiedExperience}
          isInTeachingMode={unifiedExperience ? false : isInTeachingMode}
          activeLesson={unifiedExperience ? null : activeLesson}
          lessonInstruction={unifiedExperience ? null : lessonInstruction}
          lessonComplete={unifiedExperience ? false : lessonComplete}
          inlineOpening={unifiedExperience ? null : inlineOpening}
          inlineTrap={unifiedExperience ? null : inlineTrap}
          setInlineOpening={setInlineOpening}
          setInlineTrap={setInlineTrap}
          openingGuidance={unifiedExperience ? null : openingGuidance}
          openingCorrectionCount={openingCorrectionCount}
          setOpeningCorrectionCount={setOpeningCorrectionCount}
          coachingLocked={unifiedExperience ? false : coachingLocked}
          hideEvalBar={hideEvalBar}
          coachArrows={gameMode === "play" ? [] : unifiedExperience ? betterMoveArrow : coachArrows}
          coachThinking={coachThinking}
          undoLoading={undoLoading}
          hasCastled={hasCastled}
          developedPieces={developedPieces}
          playerWeaknesses={playerWeaknesses}
          showChecklist={unifiedExperience ? false : showChecklist}
          setShowChecklist={setShowChecklist}
          positionCoaching={unifiedExperience ? null : positionCoaching}
          setPositionCoaching={setPositionCoaching}
          setChatMessages={setChatMessages}
          makeMove={makeMove}
          flipBoard={flipBoard}
          resignGame={resignGame}
          newGame={newGame}
          canUndoLastMove={canUndoLastMove}
          handleUndoMove={handleUndoMove}
          handleExitLesson={handleExitLesson}
          triggerCoachMove={triggerCoachMove}
          handleStartLesson={handleStartLesson}
          moveClassification={(() => {
            // Play Mode: no move classification badges
            if (gameMode === "play") return null;
            // Show classification on the USER's move square (persists after coach moves)
            const cls = v5Coaching?.severity && userLastMoveSquare
              ? { square: userLastMoveSquare, type: v5Coaching.theory_applied ? "book" : v5Coaching.severity }
              : null;
            if (cls) console.log("[V2-BOARD] Move label:", cls.square, cls.type);
            return cls;
          })()}
        />

        </div>

        {/* Mobile: dim scrim behind the expanded coach sheet */}
        {coachSheetOpen && !unifiedHold && (
          <div
            className="pwc-sheet-scrim lg:hidden"
            onClick={() => {
              setChatOpen(false);
              setCoachSheetOpen(false);
            }}
          />
        )}

        {/* Right: Coach panel — bottom sheet on mobile, side column on desktop */}
        <div className={`pwc-coach-col${coachSheetOpen ? " pwc-sheet-open" : ""}${unifiedHold ? " pwc-sheet-hold" : ""}`}>
          <button
            type="button"
            className="pwc-sheet-handle lg:hidden"
            onClick={() => {
              if (coachSheetOpen) setChatOpen(false);
              setCoachSheetOpen((o) => !o);
            }}
            aria-label={coachSheetOpen ? "Collapse coach panel" : "Expand coach panel"}
          />
          {/* Outside the body: there the first child is the panel that scrolls. */}
          <OpeningPracticeCard
            sessionId={session?.session_id}
            currentFen={currentFen}
            gameOver={gameOver}
            silent={gameMode === "play" || chatOpen}
            onVoice={setOpeningVoice}
          />
          <div className={`pwc-coach-body${chatOpen ? " pwc-chat-open" : ""}`}>
        {unifiedExperience ? (
          <UnifiedCoachPanel
            key={session?.session_id}
            gameMode={gameMode}
            coachingContext={
              session?.coaching_context || experienceConfig?.coaching_context
            }
            activeMoment={coachFlow.activeCoachingMoment}
            stripMoment={coachFlow.activeStripCoaching}
            pendingMove={flowPendingMove}
            isPlayerTurn={isPlayerTurn}
            isCoachThinking={isCoachThinking || coachThinking}
            gameOver={gameOver}
            gameResult={gameResult}
            summary={summary}
            moveHistory={session?.move_history}
            userColor={selectedColor}
            coachHasAnswered={currentFen.split(" ")[1] === selectedColor[0]}
            practiceObjective={practiceMode ? practicePosition : null}
            practiceVerdict={practiceMode ? practiceVerdict : null}
            threat={threatNow}
            takeBack={takeBack}
            takeBackBusy={takeBackBusy}
            onTakeBack={takeBackMove}
            onPlayOn={playOnAfterLoss}
            goodMove={
              !isPlayerTurn ? null
                : tookBackTo === currentFen ? "Have another look before you move."
                : session?.good_move?.fen === currentFen ? session.good_move.text : null
            }
            helpAnswer={spokenHere || unifiedHelp}
            helpLoading={unifiedHelpLoading || Boolean(spokenHere?.loading)}
            onDismissHelp={() => { setUnifiedHelp(null); setSpokenAnswer(null); }}
            onTryAnother={tryAnotherUnifiedMove}
            onPlayAnyway={playUnifiedMoveAnyway}
            onNewGame={newGame}
            onPostgameAction={recordUnifiedPostgameAction}
            openingVoice={openingVoice}
            onClockNext={clockNext}
          />
        ) : (
        <CoachPlaySidebar
          user={user}
          session={session}
          practiceVerdict={practiceVerdict}
          practiceObjective={practiceMode ? practicePosition : null}
          onClockNext={clockNext}
          sessionObjective={sessionObjective}
          openingVoice={openingVoice}
          sessionMoment={sessionMoment}
          momentReplying={momentReplying}
          onAnswerSessionMoment={answerSessionMoment}
          onDismissSessionMoment={dismissSessionMoment}
          momentLine={momentLine}
          onUndoMomentLineMove={undoMomentLineMove}
          currentFen={currentFen}
          isPlayerTurn={isPlayerTurn}
          gameOver={gameOver}
          gameResult={gameResult}
          summary={summary}
          selectedColor={selectedColor}
          cleanUIMode={cleanUIMode}
          openingGuidance={openingGuidance}
          coachIntroMessage={coachIntroMessage}
          curriculumFeedback={curriculumFeedback}
          lastCoachMoveSan={lastCoachMoveSan}
          v5Coaching={v5Coaching}
          coachingLocked={coachingLocked}
          onCoachingAcknowledge={() => setCoachingLocked(false)}
          improvementProof={improvementProof}
          onShowArrow={setCoachArrows}
          preMoveTrap={preMoveTrap}
          interactiveCoaching={interactiveCoaching}
          geometryMoment={geometryMoment}
          onGeometryReveal={(moment) => {
            setCoachArrows((moment.arrows || []).map(([from, to]) => [from, to, "green"]));
          }}
          onGeometryDismiss={() => {
            setGeometryMoment(null);
            setCoachArrows([]);
          }}
          behavioralCoaching={behavioralCoaching}
          consequenceFeedback={consequenceFeedback}
          setConsequenceFeedback={setConsequenceFeedback}
          isCoachThinking={isCoachThinking}
          loadingFeedback={loadingFeedback}
          acknowledgedConcepts={acknowledgedConcepts}
          activeTrapAlert={activeTrapAlert}
          setActiveTrapAlert={setActiveTrapAlert}
          moveFeedback={moveFeedback}
          setMoveFeedback={setMoveFeedback}
          puzzleFeedback={puzzleFeedback}
          guardianIntervention={guardianIntervention}
          pendingMove={pendingMove}
          cancelRiskyMove={cancelRiskyMove}
          confirmRiskyMove={confirmRiskyMove}
          remainingInterventions={remainingInterventions}
          isInTeachingMode={isInTeachingMode}
          activeLesson={activeLesson}
          lessonInstruction={lessonInstruction}
          lessonComplete={lessonComplete}
          teachingOffer={teachingOffer}
          inlineOpening={inlineOpening}
          inlineTrap={inlineTrap}
          setInlineOpening={setInlineOpening}
          handleStartLesson={handleStartLesson}
          handleSkipTeachingOffer={handleSkipTeachingOffer}
          handleExitLesson={handleExitLesson}
          setOpeningGuidance={setOpeningGuidance}
          chatMessages={chatMessages}
          isSendingChat={isSendingChat}
          sendChatMessage={sendChatMessage}
          chatEndRef={chatEndRef}
          setFeedbackMessage={setFeedbackMessage}
          feedbackMessage={feedbackMessage}
          feedbackType={feedbackType}
          setFeedbackType={setFeedbackType}
          feedbackComment={feedbackComment}
          setFeedbackComment={setFeedbackComment}
          feedbackCorrectPattern={feedbackCorrectPattern}
          setFeedbackCorrectPattern={setFeedbackCorrectPattern}
          submitFeedback={submitFeedback}
          showAlternativeMove={showAlternativeMove}
          handleAcknowledgeConcept={handleAcknowledgeConcept}
          blundersThisGame={blundersThisGame}
          recentResults={recentResults}
          escapeSquaresQuiz={escapeSquaresQuiz}
          onEscapeQuizComplete={() => setEscapeSquaresQuiz(null)}
          newGame={newGame}
          coachTimeline={coachFlow.timeline}
          coachFlowState={coachFlow.interactionState}
          activeStripCoaching={coachFlow.activeStripCoaching}
          activeCoachingMoment={coachFlow.activeCoachingMoment}
          liveChecklist={coachFlow.liveChecklist}
          playerWeaknessList={coachFlow.playerWeaknessList}
          playerProfile={coachFlow.playerProfile}
          rootProblem={coachFlow.rootProblem}
          isInHold={coachFlow.isInHold}
          clockState={coachFlow.clockState}
          onClockTap={() => {
            const timeSpent = moveStartTime ? (Date.now() - moveStartTime) / 1000 : 0;
            coachFlow.handleClockTap(
              (san, ts) => executeMoveForSession(session?.session_id, san, ts),
              timeSpent
            ).then(success => {
              if (success) setIsPlayerTurn(false);
            });
          }}
          onAskCoach={gameMode === "play" ? undefined : openChat}
        />
        )}
          {/* Not in a plain game: he chose to play without the coach. */}
          {session?.session_id && gameMode !== "play" && (
            <CoachChat
              sessionId={session.session_id}
              open={chatOpen}
              onOpenChange={(next) => (next ? openChat() : setChatOpen(false))}
              gameOver={Boolean(gameOver)}
              won={Boolean(gameOver) && gameResult === "win"}
              fen={currentFen}
              docked={unifiedExperience}
              onSpeak={unifiedExperience ? setSpokenAnswer : undefined}
              quickAsks={unifiedExperience && !gameOver && lastCoachMoveInGame ? [{
                label: `Why did you play ${lastCoachMoveInGame}?`,
                onAsk: () => requestUnifiedHelp("explain_last_move"),
                disabled: unifiedHelpLoading,
              }] : []}
            />
          )}
          </div>
        </div>
      </motion.div>
      </div>

      {/* Level 3 Enforcement: Checkbox Modal */}
      {!unifiedExperience && guardianIntervention && pendingMove && guardianIntervention.enforcement?.requires_checkbox && (
        <EnforcementCheckboxModal
          isOpen={true}
          riskType={guardianIntervention.risk_type || guardianIntervention.enforcement?.risk_type}
          repeatCount={guardianIntervention.enforcement?.repeat_count || 3}
          onConfirm={() => confirmRiskyMove()}
        />
      )}

      {/* Post-Game Streak Result */}
      {!unifiedExperience && showPostGameStreakResult && postGameStreakResult && (
        <PostGameStreakResult
          result={postGameStreakResult}
          missionSummary={session?.mission_postgame_summary}
          onContinue={() => setShowPostGameStreakResult(false)}
          onGoToTraining={() => navigate("/plateau-breaker/training")}
        />
      )}

    </Layout>
  );
};

export default CoachPlay;
