/**
 * coachFlow/useCoachFlow.js — Main hook for the coaching interaction system.
 *
 * Manages:
 *   - Pending move lifecycle
 *   - 400ms eval window (instant move → async eval → maybe interrupt)
 *   - Coaching hold states (thinking_hold, critical_hold, awaiting_clock_commit)
 *   - Clock commit gating
 *   - Move revision before commit
 *   - Session timeline (historical coaching moments)
 *   - Analytics logging
 */

import { useState, useRef, useCallback, useLayoutEffect } from "react";
import { API } from "@/App";
import {
  INTERACTION_STATES,
  CLOCK_STATES,
  createPendingMove,
  createTimelineItem,
} from "@/coachFlow/types";
import { getAdaptiveHoldMs, getCoachingPresentation } from "@/coachFlow/adaptiveTiming";

export default function useCoachFlow({
  session,
  userRating = 1200,
  gameMode = null,
  experienceVersion = "legacy",
}) {
  // ─── Core State ─────────────────────────────────────────────
  const [interactionState, setInteractionState] = useState(INTERACTION_STATES.IDLE);
  const [clockState, setClockState] = useState(CLOCK_STATES.NORMAL);
  const [pendingMove, setPendingMove] = useState(null);
  const [activeCoachingMoment, setActiveCoachingMoment] = useState(null);
  const [activeStripCoaching, setActiveStripCoaching] = useState(null); // ambient/advisory
  const [liveChecklist, setLiveChecklist] = useState(null); // {phase, fundamentals: [...]}
  const [playerWeaknessList, setPlayerWeaknessList] = useState([]); // from backend
  const [playerProfile, setPlayerProfile] = useState(null); // strengths/weaknesses/domains
  const [rootProblem, setRootProblem] = useState(null); // {primary, secondary, minor}
  const [commentary, setCommentary] = useState(null); // position-specific board reading
  const [openingGuidance, setOpeningGuidance] = useState(null); // move idea + arrow
  const [trapWarning, setTrapWarning] = useState(null); // approaching a known trap
  const [timeline, setTimeline] = useState([]);

  // ─── Internal Refs ──────────────────────────────────────────
  const holdTimerRef = useRef(null);
  const evalAbortRef = useRef(null);
  const flowGenerationRef = useRef(0);
  const currentSessionIdRef = useRef(session?.session_id || null);
  const sessionBehavior = useRef({
    repeatedConceptCounts: {},
    recentCriticalMoveIndices: [],
    fastCommitStreak: 0,
  });

  // ─── Cleanup ────────────────────────────────────────────────
  const _clearHoldTimer = useCallback(() => {
    if (holdTimerRef.current) {
      clearTimeout(holdTimerRef.current);
      holdTimerRef.current = null;
    }
  }, []);

  const _invalidatePendingWork = useCallback(() => {
    flowGenerationRef.current += 1;
    evalAbortRef.current?.abort();
    evalAbortRef.current = null;
    _clearHoldTimer();
  }, [_clearHoldTimer]);

  useLayoutEffect(() => {
    const sessionId = session?.session_id || null;
    currentSessionIdRef.current = sessionId;
    _invalidatePendingWork();
    return () => {
      if (currentSessionIdRef.current === sessionId) {
        currentSessionIdRef.current = null;
        _invalidatePendingWork();
      }
    };
  }, [session?.session_id, _invalidatePendingWork]);

  const _clearState = useCallback(() => {
    _clearHoldTimer();
    setPendingMove(null);
    setActiveCoachingMoment(null);
    setActiveStripCoaching(null);
    setClockState(CLOCK_STATES.NORMAL);
  }, [_clearHoldTimer]);

  // ─── MAIN: Handle User Move ─────────────────────────────────
  /**
   * Called when user drops a piece on the board.
   * Board updates INSTANTLY. Async eval runs in background.
   * If coaching exists within 400ms → hold. Otherwise → auto-commit.
   *
   * @param {Object} moveData - { san, uci, from, to, promotion, fenBefore, fenAfterPreview }
   * @param {Function} commitFn - async (moveSan, timeSpent) => boolean — commits move to backend
   * @param {number} timeSpent - seconds
   * @returns {{ autoCommitted: boolean }} — if true, caller should proceed normally
   */
  const handleUserMove = useCallback(async (moveData, commitFn, timeSpent) => {
    _invalidatePendingWork();
    const generation = flowGenerationRef.current;
    const sessionId = session?.session_id || null;
    const ownsPendingWork = () => (
      flowGenerationRef.current === generation &&
      currentSessionIdRef.current === sessionId
    );
    const pending = createPendingMove(moveData);
    setPendingMove(pending);
    setInteractionState(INTERACTION_STATES.PENDING_USER_MOVE);
    setActiveCoachingMoment(null);
    // Everything below describes the position we have just LEFT. Until this
    // was added, only resetFlow() cleared it -- and that runs on a new game,
    // not on a new move. So after each move the panel kept showing the
    // previous move's board reading against the new position, and then
    // rewrote itself when the evaluation came back.
    //
    // That is the "the caption says one thing and then redoes itself a few
    // seconds later" report, and the first half of it was not merely stale,
    // it was wrong: commentary about a position no longer on the board. The
    // evaluation is raced against a 3000ms timeout below and the coach's
    // reply takes several seconds more, so that window is easily long enough
    // to read.
    //
    // Cleared, not kept: showing nothing while we work it out is honest,
    // showing the last move's answer is not.
    setCommentary(null);
    setLiveChecklist(null);
    setRootProblem(null);
    setOpeningGuidance(null);
    setTrapWarning(null);
    if (experienceVersion === "unified_v1") {
      setActiveStripCoaching(null);
    }
    _clearHoldTimer();

    // Async eval — race with 400ms window
    // PLAY MODE: "pure chess, no coaching" — never enter a hold state here,
    // no matter which of this hook's callers invoked handleUserMove (there
    // are several: the main move path, the move-revision/isInHold path, the
    // opening-deviation-branch path...). Gating each caller individually is
    // exactly what already failed once (arrows leaked the same way) — this
    // is the one place a hold can be created, so this is the one place that
    // needs to refuse. Always auto-commit instantly, same as the no-session
    // fallback above.
    if (!sessionId || gameMode === "play") {
      await commitFn(pending.san, timeSpent);
      if (!ownsPendingWork()) return { autoCommitted: false, cancelled: true };
      setInteractionState(INTERACTION_STATES.COACH_TURN);
      setPendingMove(null);
      return { autoCommitted: true };
    }

    try {
      // Create abort controller for timeout
      const controller = new AbortController();
      evalAbortRef.current = controller;

      // Race: eval vs 400ms timeout
      const evalPromise = fetch(`${API}/coach/play/evaluate-pending`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        signal: controller.signal,
        body: JSON.stringify({
          sessionId,
          fenBefore: pending.fenBefore,
          uci: pending.uci,
          moveIndexPreview: moveData.moveIndexPreview || 0,
          userRating,
        }),
      }).then(r => r.ok ? r.json() : null);

      // 3000ms window — Stockfish needs time, especially on cold start.
      // Unified V1 waits longer: its pre-move guardian lives in this answer
      // (there is no separate /evaluate call), so giving up early is not just
      // a lost hint, it is the coach failing to stop a blunder. The server's
      // own ceiling is two 1.5s searches plus a caption.
      const EVAL_TIMEOUT_MS = 3000;
      const UNIFIED_EVAL_TIMEOUT_MS = 6000;
      const evalTimeoutMs = experienceVersion === "unified_v1"
        ? UNIFIED_EVAL_TIMEOUT_MS
        : EVAL_TIMEOUT_MS;
      const timeoutPromise = new Promise(resolve =>
        setTimeout(() => resolve("__timeout__"), evalTimeoutMs)
      );

      const raceResult = await Promise.race([evalPromise, timeoutPromise]);
      if (!ownsPendingWork()) return { autoCommitted: false, cancelled: true };
      const timedOut = raceResult === "__timeout__";
      const result = timedOut ? null : raceResult;
      console.log("[CoachFlow] evaluate-pending result:", timedOut ? "timeout" : "received", result);

      // If timeout won → auto-commit, but still grab guidance when eval finishes
      if (timedOut) {
        // Fire-and-forget: when eval eventually resolves, apply guidance/checklist
        evalPromise.then(lateResult => {
          if (lateResult && ownsPendingWork()) {
            console.log("[CoachFlow] Late eval arrived, applying guidance:", Object.keys(lateResult));
            if (lateResult.checklist) setLiveChecklist(lateResult.checklist);
            if (lateResult.weaknesses) setPlayerWeaknessList(lateResult.weaknesses);
            if (lateResult.playerProfile) setPlayerProfile(prev => prev || lateResult.playerProfile);
            if (lateResult.commentary) setCommentary(lateResult.commentary);
            if (lateResult.rootProblem) setRootProblem(lateResult.rootProblem);
            if (lateResult.openingGuidance) setOpeningGuidance(lateResult.openingGuidance);
            setTrapWarning(lateResult.trapWarning || null);
          }
        }).catch(() => {});

        if (!ownsPendingWork()) return { autoCommitted: false, cancelled: true };
        await commitFn(pending.san, timeSpent);
        if (!ownsPendingWork()) return { autoCommitted: false, cancelled: true };
        setInteractionState(INTERACTION_STATES.COACH_TURN);
        setPendingMove(null);
        setClockState(CLOCK_STATES.DISABLED);
        // The card's grade, when the evaluation lands after the commit: a
        // unified game paints its board badge from it.
        const lateMoveQuality = evalPromise
          .then((late) => late?.moveEvaluation?.moveQuality || null)
          .catch(() => null);
        return { autoCommitted: true, lateMoveQuality };
      }

      // Eval failed
      if (!result) {
        if (!ownsPendingWork()) return { autoCommitted: false, cancelled: true };
        await commitFn(pending.san, timeSpent);
        if (!ownsPendingWork()) return { autoCommitted: false, cancelled: true };
        setInteractionState(INTERACTION_STATES.COACH_TURN);
        setPendingMove(null);
        setClockState(CLOCK_STATES.DISABLED);
        return { autoCommitted: true };
      }

      const decision = result.coachingDecision || {};
      const layer = decision.layer || "silent";

      // Update checklist (always, even on silent)
      if (result.checklist) {
        console.log("[CoachFlow] fundamentals:", result.checklist);
        setLiveChecklist(result.checklist);
      }
      if (result.weaknesses) {
        setPlayerWeaknessList(result.weaknesses);
      }
      if (result.playerProfile) {
        setPlayerProfile(previous => previous || result.playerProfile);
      }
      if (result.commentary) {
        setCommentary(result.commentary);
      }
      if (result.rootProblem) {
        setRootProblem(result.rootProblem);
      }
      // Only update guidance from server if client-side ideas aren't driving it
      // (client-side guidance via openingIdeas is the primary source now)
      if (result.openingGuidance) {
        setOpeningGuidance(result.openingGuidance);
      }
      setTrapWarning(result.trapWarning || null);

      // ─── AUTO-COMMIT (silent, ambient, advisory, critical) ─────
      if (layer === "silent" || result.shouldAutoCommit) {
        // Show the strip for anything that has something to say. critical_
        // interrupt is in this list deliberately: the server's hold path is
        // disabled (requiresHold is hard-coded false, see coach_play.py), so a
        // critical decision arrives here with shouldAutoCommit true and never
        // reaches the hold branch below. Leaving it out of this condition made
        // the most severe class of move -- the hung queen -- the one that
        // showed nothing, while a 1.5-pawn drift got a full card.
        if ((layer === "ambient" || layer === "advisory"
             || layer === "critical_interrupt") && decision.text) {
          setActiveStripCoaching({
            layer,
            text: decision.text,
            question: decision.question,
            category: decision.category,
            conceptKey: decision.conceptKey,
            gamePhase: decision.gamePhase,
            betterMove: result.visual?.betterMove || null,
          });
          // Timeline: ONLY advisory and above. Never ambient.
          if (layer === "advisory" || layer === "critical_interrupt") {
            setTimeline(prev => [...prev, createTimelineItem({
              moveIndex: moveData.moveIndexPreview || 0,
              moveSan: pending.san,
              messageType: decision.category || layer,
              severity: decision.severity || "medium",
              text: decision.text,
              conceptKey: decision.conceptKey,
            })]);
          }
        }
        if (!ownsPendingWork()) return { autoCommitted: false, cancelled: true };
        await commitFn(pending.san, timeSpent);
        if (!ownsPendingWork()) return { autoCommitted: false, cancelled: true };
        setInteractionState(INTERACTION_STATES.COACH_TURN);
        setPendingMove(null);
        setClockState(CLOCK_STATES.DISABLED);
        const mq = result.moveEvaluation?.moveQuality || null;
        return { autoCommitted: true, moveQuality: mq };
      }

      // ─── CRITICAL: Enter hold ─────
      const moment = result.coachingMoment || decision;
      const holdMs = moment.minHoldMs || getAdaptiveHoldMs({
        messageType: "critical_interrupt",
        severity: decision.severity || "high",
        conceptRepeatCount: sessionBehavior.current.repeatedConceptCounts[decision.conceptKey] || 0,
        repeatedRecently: false,
      });

      const coachingMoment = {
        id: `cm_${Date.now()}`,
        messageType: decision.layer || "critical_interrupt",
        severity: decision.severity || "high",
        text: decision.text,
        question: decision.question || null,
        conceptKey: decision.conceptKey,
        moveIndex: moveData.moveIndexPreview || 0,
        requiresClockCommit: true,
        minHoldMs: holdMs,
        canReviseMove: true,
        shownAt: Date.now(),
        moveEvaluation: result.moveEvaluation,
      };

      setActiveCoachingMoment(coachingMoment);
      setActiveStripCoaching(null); // Clear strip during hold

      // Track concept repeat
      const counts = sessionBehavior.current.repeatedConceptCounts;
      counts[decision.conceptKey] = (counts[decision.conceptKey] || 0) + 1;

      setInteractionState(INTERACTION_STATES.CRITICAL_HOLD);
      if (experienceVersion === "unified_v1") {
        // Unified V1 has explicit visible choices in the coach panel. There is
        // no hidden timer and no clock gesture required to release the move.
        setClockState(CLOCK_STATES.NORMAL);
        return { autoCommitted: false, requiresChoice: true };
      }

      setClockState(CLOCK_STATES.HOLD_LOCKED);

      // Start hold timer
      holdTimerRef.current = setTimeout(() => {
        if (!ownsPendingWork()) return;
        setInteractionState(INTERACTION_STATES.AWAITING_CLOCK_COMMIT);
        setClockState(CLOCK_STATES.HOLD_READY);
      }, holdMs);

      return { autoCommitted: false };

    } catch (err) {
      if (err?.name === "AbortError" || !ownsPendingWork()) {
        return { autoCommitted: false, cancelled: true };
      }
      // Eval failed — auto-commit silently
      console.warn("Coach eval failed, auto-committing:", err);
      await commitFn(pending.san, timeSpent);
      if (!ownsPendingWork()) return { autoCommitted: false, cancelled: true };
      setInteractionState(INTERACTION_STATES.COACH_TURN);
      setPendingMove(null);
      return { autoCommitted: true };
    }
  }, [
    session?.session_id,
    userRating,
    gameMode,
    experienceVersion,
    _clearHoldTimer,
    _invalidatePendingWork,
  ]);

  // Unified V1's visible "Play it anyway" action. Unlike handleClockTap this
  // has no elapsed-time gate: the player's explicit choice is the release.
  const acceptPendingMove = useCallback(async (commitFn, timeSpent) => {
    if (experienceVersion !== "unified_v1") return false;
    if (interactionState !== INTERACTION_STATES.CRITICAL_HOLD) return false;
    if (!pendingMove) return false;

    setInteractionState(INTERACTION_STATES.COMMITTING_MOVE);
    const generation = flowGenerationRef.current;
    const sessionId = currentSessionIdRef.current;
    const interruptionDurationMs = activeCoachingMoment?.shownAt
      ? Math.max(0, Date.now() - activeCoachingMoment.shownAt)
      : 0;
    const success = await commitFn(
      pendingMove.san,
      timeSpent,
      interruptionDurationMs,
    );
    if (
      flowGenerationRef.current !== generation
      || currentSessionIdRef.current !== sessionId
    ) return false;

    if (success && activeCoachingMoment) {
      setTimeline(prev => [...prev, createTimelineItem({
        moveIndex: activeCoachingMoment.moveIndex,
        moveSan: pendingMove.san,
        messageType: activeCoachingMoment.messageType,
        severity: activeCoachingMoment.severity,
        text: activeCoachingMoment.text,
        conceptKey: activeCoachingMoment.conceptKey,
      })]);
    }
    _clearState();
    setInteractionState(
      success ? INTERACTION_STATES.COACH_TURN : INTERACTION_STATES.IDLE
    );
    return success;
  }, [
    experienceVersion,
    interactionState,
    pendingMove,
    activeCoachingMoment,
    _clearState,
  ]);

  // ─── Clock Tap (Commit) ─────────────────────────────────────
  const handleClockTap = useCallback(async (commitFn, timeSpent) => {
    if (interactionState !== INTERACTION_STATES.AWAITING_CLOCK_COMMIT) return false;
    if (!pendingMove) return false;

    setInteractionState(INTERACTION_STATES.COMMITTING_MOVE);
    setClockState(CLOCK_STATES.DISABLED);

    // Log analytics
    const latencyMs = activeCoachingMoment
      ? Date.now() - (activeCoachingMoment.shownAt + activeCoachingMoment.minHoldMs)
      : 0;

    if (latencyMs < 500) {
      sessionBehavior.current.fastCommitStreak += 1;
    } else {
      sessionBehavior.current.fastCommitStreak = 0;
    }

    // Append to timeline
    if (activeCoachingMoment) {
      setTimeline(prev => [...prev, createTimelineItem({
        moveIndex: activeCoachingMoment.moveIndex,
        moveSan: pendingMove.san,
        messageType: activeCoachingMoment.messageType,
        severity: activeCoachingMoment.severity,
        text: activeCoachingMoment.text,
        conceptKey: activeCoachingMoment.conceptKey,
      })]);
    }

    const generation = flowGenerationRef.current;
    const sessionId = currentSessionIdRef.current;

    // Commit the move
    const success = await commitFn(pendingMove.san, timeSpent);
    if (
      flowGenerationRef.current !== generation ||
      currentSessionIdRef.current !== sessionId
    ) return false;

    // Clear state
    _clearState();

    if (success) {
      setInteractionState(INTERACTION_STATES.COACH_TURN);
    } else {
      setInteractionState(INTERACTION_STATES.IDLE);
    }

    return success;
  }, [interactionState, pendingMove, activeCoachingMoment, _clearState]);

  // ─── Move Revision ──────────────────────────────────────────
  const handleMoveRevision = useCallback((newMoveData) => {
    if (
      interactionState !== INTERACTION_STATES.THINKING_HOLD &&
      interactionState !== INTERACTION_STATES.CRITICAL_HOLD &&
      interactionState !== INTERACTION_STATES.AWAITING_CLOCK_COMMIT
    ) return false;

    // Clear current hold
    _clearHoldTimer();
    setActiveCoachingMoment(null);
    setClockState(CLOCK_STATES.NORMAL);

    // Set new pending move — the caller (CoachPlay) will re-run handleUserMove
    setPendingMove(createPendingMove(newMoveData));
    return true;
  }, [interactionState, _clearHoldTimer]);

  // ─── Cancel Pending Move ────────────────────────────────────
  const cancelPendingMove = useCallback(() => {
    _invalidatePendingWork();
    _clearState();
    setInteractionState(INTERACTION_STATES.IDLE);
  }, [_clearState, _invalidatePendingWork]);

  // ─── Game State Transitions ─────────────────────────────────
  const setCoachTurn = useCallback(() => {
    setInteractionState(INTERACTION_STATES.COACH_TURN);
    setClockState(CLOCK_STATES.DISABLED);
  }, []);

  const setPlayerTurn = useCallback(() => {
    setInteractionState(INTERACTION_STATES.IDLE);
    setClockState(CLOCK_STATES.NORMAL);
  }, []);

  const setGameOver = useCallback(() => {
    _invalidatePendingWork();
    _clearState();
    setInteractionState(INTERACTION_STATES.GAME_OVER);
    setClockState(CLOCK_STATES.DISABLED);
  }, [_clearState, _invalidatePendingWork]);

  const resetFlow = useCallback(() => {
    _invalidatePendingWork();
    _clearState();
    setInteractionState(INTERACTION_STATES.IDLE);
    setLiveChecklist(null);
    setPlayerWeaknessList([]);
    setPlayerProfile(null);
    setRootProblem(null);
    setCommentary(null);
    setOpeningGuidance(null);
    setTrapWarning(null);
    setTimeline([]);
    sessionBehavior.current = {
      repeatedConceptCounts: {},
      recentCriticalMoveIndices: [],
      fastCommitStreak: 0,
    };
  }, [_clearState, _invalidatePendingWork]);

  // ─── Derived State ──────────────────────────────────────────
  const isInHold = [
    INTERACTION_STATES.THINKING_HOLD,
    INTERACTION_STATES.CRITICAL_HOLD,
    INTERACTION_STATES.AWAITING_CLOCK_COMMIT,
  ].includes(interactionState);

  const canCommit = interactionState === INTERACTION_STATES.AWAITING_CLOCK_COMMIT;
  const canRevise = isInHold && activeCoachingMoment?.canReviseMove;
  const hasPendingMove = !!pendingMove;

  return {
    // State
    interactionState,
    clockState,
    pendingMove,
    activeCoachingMoment,
    activeStripCoaching,
    liveChecklist,
    playerWeaknessList,
    playerProfile,
    rootProblem,
    commentary,
    openingGuidance,
    setOpeningGuidance,
    trapWarning,
    setTrapWarning,
    timeline,

    // Derived
    isInHold,
    canCommit,
    canRevise,
    hasPendingMove,

    // Actions
    handleUserMove,
    handleClockTap,
    acceptPendingMove,
    handleMoveRevision,
    cancelPendingMove,
    setCoachTurn,
    setPlayerTurn,
    setGameOver,
    resetFlow,
  };
}
