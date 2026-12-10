/**
 * PrescribedTraining - Puzzles prescribed based on user's weaknesses
 * 
 * This is the IMPROVEMENT engine:
 * - Shows puzzles targeted at user's specific weaknesses
 * - Includes puzzles from user's OWN games
 * - Provides coaching context for each puzzle
 * - Tracks progress over time
 */

import { useState, useEffect, useRef } from "react";
import { ANALYTICS_EVENTS, track, trackCurriculum } from "@/lib/analytics";
import { buildTrainingFeedbackView } from "@/lib/trainingFeedback";
import { Navigate, useNavigate, useSearchParams, useParams } from "react-router-dom";
import { motion } from "framer-motion";
import LichessBoard from "@/components/LichessBoard";
import ChessLoader from "@/components/ChessLoader";
import DifficultySelector from "@/components/training/DifficultySelector";
import CanonicalTrainingAssignment from "@/components/training/CanonicalTrainingAssignment";
import MicroAssessment from "@/components/assessment/MicroAssessment";
import PICPieceSafetyLesson from "@/components/training/PICPieceSafetyLesson";
import PersonalizedLessonWorkspace from "@/components/training/PersonalizedLessonWorkspace";
import TimeProfilePanel from "@/components/training/TimeProfilePanel";
import {
  WeekStrip, SessionPath, LandingCheck, CoachWatching, CoachSteppedIn, whatISaw,
} from "@/components/training/CoachEye";
import SimilarMoment from "@/components/training/SimilarMoment";
import useMoveCaption from "@/hooks/useMoveCaption";
import usePuzzleSubmissionIdentity from "@/hooks/usePuzzleSubmissionIdentity";
import { Chess } from "chess.js";
import {
  ArrowLeft,
  CheckCircle2,
  ChevronRight,
  Loader2,
  Trophy,
  AlertCircle,
  RotateCcw,
  Eye,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { API } from "@/App";

// Encouraging messages for puzzle completion
const PUZZLE_ENCOURAGEMENTS = {
  correct: [
    "Nice! You're building the habit.",
    "That's the pattern! Keep going.",
    "Excellent! Your eyes are getting sharper.",
    "Great recognition! This is how you improve.",
    "Perfect! You won't miss this in a real game.",
  ],
  incorrect: [
    "Almost! The pattern is tricky, but you'll get it.",
    "Not quite, but keep trying. This is exactly the training you need.",
    "Take another look. The solution involves the same weakness you're working on.",
  ],
  streak: [
    "You're on fire! 🔥",
    "Three in a row - your pattern recognition is improving!",
    "Streak! This weakness is becoming your strength.",
  ],
  complete: [
    "Training session complete! Every puzzle makes you stronger.",
    "Great work! You've done your training for today.",
    "Session done! Come back tomorrow to keep the momentum.",
  ]
};

// Focus keys that describe clock use rather than a board pattern. They are
// trained by a time budget, never by puzzles.
const CLOCK_FOCUSES = new Set(["time_collapse", "time_pressure", "time_management"]);

const getEncouragement = (type, streak = 0) => {
  if (streak >= 3 && type === "correct") {
    return PUZZLE_ENCOURAGEMENTS.streak[Math.floor(Math.random() * PUZZLE_ENCOURAGEMENTS.streak.length)];
  }
  const messages = PUZZLE_ENCOURAGEMENTS[type] || PUZZLE_ENCOURAGEMENTS.correct;
  return messages[Math.floor(Math.random() * messages.length)];
};

export default function PrescribedTraining({ user = null }) {
  // `user` is threaded to PersonalizedLessonWorkspace so it can wrap
  // itself in Layout. App.js already passes it; the prop was simply not
  // destructured here, which made `user={user}` below a ReferenceError
  // and blanked the whole /training?personalized=1 route.
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const personalizedLesson = searchParams.get("personalized") === "1";
  const personalizedKind = searchParams.get("kind") || "";
  const personalizedId = searchParams.get("lesson") || "";
  const personalizedReview = searchParams.get("review") === "1";
  const personalizedVariation = searchParams.get("variation") || "";
  const personalizedMode = searchParams.get("mode") || "";
  // Weakness can come from either:
  //   1. ?weakness=X query param (canonical: /training?weakness=X)
  //   2. :pattern URL segment (legacy: /training/pattern/:pattern)
  //   3. default to "current" — backend resolves to user's active focus
  const { pattern: patternFromUrl } = useParams();
  const weakness = searchParams.get("weakness") || patternFromUrl || "current";
  const picCandidate = !personalizedLesson && (
    weakness === "piece_safety" || weakness === "current"
  );
  const [picProjection, setPicProjection] = useState(null);
  const [picCheckPending, setPicCheckPending] = useState(picCandidate);
  const [canonicalContext, setCanonicalContext] = useState(null);
  // The focus the SERVER says is active. /training carries no pattern, so
  // `weakness` is the literal string "current" and the clock guard below never
  // matched it -- a time-management player landed on the puzzle surface, which
  // has no pool for a clock focus, and read "No puzzles for Tactical Training
  // yet" under "Let's Practise Tactical Training". Reported live 2026-09-28.
  const [resolvedFocusTopic, setResolvedFocusTopic] = useState(null);
  const [geometryCatalog, setGeometryCatalog] = useState(null);

  // Default-off discovery: reviewers and local dev receive the catalog; a
  // disabled public endpoint returns 404 and leaves Training unchanged.
  useEffect(() => {
    let cancelled = false;
    fetch(`${API}/training/geometry/catalog`, { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (!cancelled && data?.modules?.length) setGeometryCatalog(data);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);
  
  // [PART C] Module and prescription state
  const planId = searchParams.get("plan");

  // Teach first, puzzles later: "train my focus" opens the idea behind it
  // until the student has met it. Any failure leaves this page as it was.
  const [lessonWaiting, setLessonWaiting] = useState(false);
  const mayHaveLesson = weakness === "current" && !personalizedLesson && !planId;
  useEffect(() => {
    if (!mayHaveLesson) return undefined;
    let cancelled = false;
    fetch(`${API}/training/focus-lesson/status`, { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (!cancelled && data?.pending === true) setLessonWaiting(true);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [mayHaveLesson]);
  const [modules, setModules] = useState(null);
  const [selectedModule, setSelectedModule] = useState(null);
  const [modulesLoading, setModulesLoading] = useState(false);

  // Data state
  const [trainingData, setTrainingData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Difficulty state (2026-07-09)
  const [selectedDifficulty, setSelectedDifficulty] = useState(null); // Will be set to recommended on load
  const [solveRates, setSolveRates] = useState({}); // {easy: 0.67, medium: 0.45, hard: 0.0}

  // Puzzle state
  const [currentPuzzleIndex, setCurrentPuzzleIndex] = useState(0);
  const [puzzleState, setPuzzleState] = useState("thinking"); // thinking, correct, incorrect, revealed
  const [userMove, setUserMove] = useState(null);
  const [solvedCount, setSolvedCount] = useState(0);
  const [streak, setStreak] = useState(0);
  const [encouragement, setEncouragement] = useState("");
  // Server-owned, proof-backed teaching for the learner's latest action.
  // On a retry it contains a clue but no answer; reveal returns the full why.
  const [coachingFeedback, setCoachingFeedback] = useState(null);
  const [verifiedAnswer, setVerifiedAnswer] = useState(null);
  const [evaluationError, setEvaluationError] = useState("");

  // The coach's eye (docs/training_coach_presence_scope.md). After a drop on a
  // landing-square drill the move waits while the coach asks what can win the
  // piece there. Once the player checks right on their own twice in a row the
  // coach steps back and only watches; a slip brings it back.
  const [check, setCheck] = useState(null);
  const checkedRef = useRef(new Set());
  const [checksInARow, setChecksInARow] = useState(0);
  const [coachQuiet, setCoachQuiet] = useState(false);
  const [quietSinceIndex, setQuietSinceIndex] = useState(null);
  const [steppedIn, setSteppedIn] = useState(false);
  const [lastCheckRight, setLastCheckRight] = useState(false);
  // Today's think on this position, for the "what I saw" line and the attempt record.
  const shownAtRef = useRef(Date.now());
  const firstMoveMsRef = useRef(null);

  // Unified caption from game_decryption_v5 pipeline (for puzzles from user games)
  const { caption: unifiedCaption, loading: unifiedCaptionLoading, fetchCaption } = useMoveCaption();

  // Board state
  const [game, setGame] = useState(new Chess());
  const [boardOrientation, setBoardOrientation] = useState("white");
  const boardRef = useRef(null);
  const lessonStartedRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    if (!picCandidate) {
      setPicProjection(null);
      setCanonicalContext(null);
      setPicCheckPending(false);
      return () => {
        cancelled = true;
      };
    }
    setPicCheckPending(true);
    fetch(`${API}/coach/active-focus`, { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (cancelled) return;
        const projection = data?.personal_improvement_cycle;
        setPicProjection(projection?.eligible ? projection : null);
        setCanonicalContext(
          weakness === "current" ? data?.coaching_context || null : null
        );
        setResolvedFocusTopic(data?.topic_key || null);
      })
      .catch(() => {
        if (!cancelled) {
          setPicProjection(null);
          setCanonicalContext(null);
          setResolvedFocusTopic(null);
        }
      })
      .finally(() => {
        if (!cancelled) setPicCheckPending(false);
      });
    return () => {
      cancelled = true;
    };
  }, [picCandidate, weakness]);
  
  // Fetch prescribed training
  useEffect(() => {
    const fetchTraining = async () => {
      if (personalizedLesson) {
        setLoading(false);
        return;
      }
      setLoading(true);
      try {
        // Motifs use the new motif-drill endpoint; others use prescribed
        const MOTIFS = ["pin", "fork", "skewer"];
        let endpoint;
        let data;

        if (MOTIFS.includes(weakness)) {
          // Use motif-drill endpoint for pin/fork/skewer
          const response = await fetch(
            // mix=1: own games, then proven community, then Lichess; solved
            // puzzles never return and answers stay on the server.
            `${API}/motif-drill/${weakness}?mix=1`,
            { credentials: "include" }
          );
          if (response.ok) {
            const motifData = await response.json();
            // Server-side gate (2026-08-23): the motif drill is paused until
            // every served row is proven to avoid the named motif. Show the
            // reason rather than an empty board.
            if (motifData.gated) {
              setError(motifData.gated_reason || "This drill is paused.");
              return;
            }
            // Transform motif drills to match PrescribedTraining format.
            // 2026-08-13 contract fix: the endpoint now returns position_fen +
            // solution_san as a matched pair. Previously this mapped drill.solution
            // (the best move in the position BEFORE the blunder) onto drill.fen (the
            // position AFTER it) and graded the user against it — asking them to play
            // a move that was illegal in the displayed position 92% of the time.
            const puzzles = (motifData.drills || [])
              // The server grades by puzzle_id, so that is what a row needs;
              // the answer is no longer sent with the puzzle.
              .filter(drill => drill.position_fen && drill.puzzle_id)
              .map(drill => ({
                ...drill,
                fen: drill.position_fen,
                source: drill.source || "your_game"
              }));
            data = {
              puzzles,
              weakness: weakness,
              motif: weakness
            };
          } else {
            setError("Failed to load motif training");
            return;
          }
        } else {
          // Use prescribed endpoint for cognitive gaps
          // NEW (2026-07-09): Add difficulty filter if selected
          let url = `${API}/training/prescribed/${weakness}?num_puzzles=10`;
          if (selectedDifficulty) {
            url += `&difficulty=${selectedDifficulty}`;
          }
          const response = await fetch(url, { credentials: "include" });
          if (response.ok) {
            data = await response.json();
          } else {
            setError("Failed to load training");
            return;
          }
        }

        setTrainingData(data);

        // NEW (2026-07-09): Extract difficulty metadata for selector
        if (data.recommended_difficulty && !selectedDifficulty) {
          setSelectedDifficulty(data.recommended_difficulty);
        }
        if (data.filters) {
          setSolveRates({
            easy: data.filters.easy?.solve_rate || 0,
            medium: data.filters.medium?.solve_rate || 0,
            hard: data.filters.hard?.solve_rate || 0,
          });
        }

        // Set up first puzzle
        if (data.puzzles && data.puzzles.length > 0) {
          const firstPuzzle = data.puzzles[0];
          if (firstPuzzle.fen) {
            const newGame = new Chess(firstPuzzle.fen);
            setGame(newGame);
            // Set orientation based on whose turn it is
            const turn = firstPuzzle.fen.split(" ")[1];
            setBoardOrientation(turn === "w" ? "white" : "black");
          }
        }
      } catch (err) {
        console.error("Error fetching training:", err);
        setError("Failed to load training");
      } finally {
        setLoading(false);
      }
    };

    fetchTraining();
  }, [weakness, selectedDifficulty, personalizedLesson]);

  // [PART C] Fetch training modules if plan is specified
  useEffect(() => {
    if (!planId) return;

    const fetchModules = async () => {
      setModulesLoading(true);
      try {
        // Get active prescription for this plan
        const presRes = await fetch(`${API}/coaching/current-prescriptions`, {
          credentials: "include"
        });
        if (!presRes.ok) throw new Error("Failed to fetch prescriptions");

        const presData = await presRes.json();
        const pres = presData.prescriptions?.find(p => p.plan_id === planId && p.status === "active");

        if (!pres) throw new Error("No active prescription for this plan");

        // Fetch modules for this prescription
        const modRes = await fetch(
          `${API}/coaching/training-modules?prescription_id=${pres.prescription_id}`,
          { credentials: "include" }
        );
        if (!modRes.ok) throw new Error("Failed to fetch training modules");

        const modData = await modRes.json();
        setModules(modData);

        // Auto-select first module
        if (modData.modules && modData.modules.length > 0) {
          setSelectedModule(modData.modules[0]);
        }
      } catch (err) {
        console.error("Error fetching modules:", err);
        setError("Failed to load training modules");
      } finally {
        setModulesLoading(false);
      }
    };

    fetchModules();
  }, [planId]);

  // [PART C] Fetch puzzles when module is selected
  useEffect(() => {
    if (!selectedModule || !modules) return;

    const fetchModulePuzzles = async () => {
      setLoading(true);
      setCurrentPuzzleIndex(0); // Reset to first puzzle
      setPuzzleState("thinking");

      try {
        // Use the plan's cognitive_gap (modules don't have their own gap)
        // and the module's puzzle_count
        const cognitiveGap = modules.cognitive_gap || "piece_safety";
        const puzzleCount = selectedModule.puzzle_count || 15;

        const url = `${API}/training/prescribed/${cognitiveGap}?num_puzzles=${puzzleCount}`;
        const response = await fetch(url, { credentials: "include" });

        if (!response.ok) {
          throw new Error("Failed to fetch module puzzles");
        }

        const data = await response.json();
        setTrainingData(data);

        // Set up first puzzle
        if (data.puzzles && data.puzzles.length > 0) {
          const firstPuzzle = data.puzzles[0];
          if (firstPuzzle.fen) {
            const newGame = new Chess(firstPuzzle.fen);
            setGame(newGame);
            const turn = firstPuzzle.fen.split(" ")[1];
            setBoardOrientation(turn === "w" ? "white" : "black");
          }
        }

        setError(null);
      } catch (err) {
        console.error("Error fetching module puzzles:", err);
        setError("Failed to load module puzzles");
      } finally {
        setLoading(false);
      }
    };

    fetchModulePuzzles();
  }, [selectedModule, modules]);

  // Current puzzle
  const currentPuzzle = trainingData?.puzzles?.[currentPuzzleIndex];
  const currentPuzzleKey = currentPuzzle?.puzzle_id || currentPuzzle?.game_id;
  useEffect(() => {
    shownAtRef.current = Date.now();
    firstMoveMsRef.current = null;
    setLastCheckRight(false);
    setSteppedIn(false);
    setCheck(null);
  }, [currentPuzzleKey]);
  const [puzzleSubmissionId, rotatePuzzleSubmissionId] =
    usePuzzleSubmissionIdentity(currentPuzzle?.puzzle_id || currentPuzzle?.game_id);

  useEffect(() => {
    if (!currentPuzzle) return;
    const contentId = selectedModule?.module_id || selectedModule?.id || weakness;
    if (lessonStartedRef.current === contentId) return;
    lessonStartedRef.current = contentId;
    trackCurriculum(ANALYTICS_EVENTS.LESSON_STARTED, {
      surface: "legacy_prescribed_training",
      content_type: planId ? "prescribed_drill" : "pattern_drill",
      content_id: contentId,
      origin: planId ? "prescription" : "training",
      is_recommended: Boolean(planId),
    });
  }, [currentPuzzle, planId, selectedModule, weakness]);
  
  // Handle move attempt
  const onDrop = async (sourceSquare, targetSquare) => {
    if (puzzleState !== "thinking") return false;
    if (!currentPuzzle) return false;

    let move;
    try {
      move = game.move({
        from: sourceSquare,
        to: targetSquare,
        promotion: "q",
      });
    } catch (e) {
      return false;
    }
    if (move === null) return false;

    setUserMove(move.san);
    const userMoveUci = `${sourceSquare}${targetSquare}${move.promotion || ""}`;
    if (firstMoveMsRef.current == null) firstMoveMsRef.current = Date.now() - shownAtRef.current;

    // The coach's check: first try only, pieces the check is about, and only
    // while the coach has not stepped back. The move stays on the board.
    const PIECE_WORDS = { n: "knight", b: "bishop", r: "rook", q: "queen" };
    if (
      currentPuzzle?.coaching?.landing_check &&
      !coachQuiet &&
      !checkedRef.current.has(currentPuzzleKey) &&
      PIECE_WORDS[move.piece]
    ) {
      checkedRef.current.add(currentPuzzleKey);
      setCheck({
        uci: userMoveUci, san: move.san, piece: PIECE_WORDS[move.piece], square: targetSquare,
        loading: false, hint: null, result: null, usedHint: false,
      });
      setPuzzleState("checking");
      return true;
    }
    return submitMove(userMoveUci);
  };

  const callLandingCheck = async (body) => {
    const res = await fetch(`${API}/training/landing-check`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify({ puzzle_id: currentPuzzleKey, played_uci: check.uci, ...body }),
    });
    if (!res.ok) throw new Error("check unavailable");
    return res.json();
  };

  const answerCheck = async (answer) => {
    if (!check || check.result || check.loading) return;
    setCheck((c) => ({ ...c, loading: true }));
    try {
      const r = await callLandingCheck({ answer, used_hint: check.usedHint });
      if (!r.eligible) {
        const uci = check.uci;
        setCheck(null);
        submitMove(uci);
        return;
      }
      setCheck((c) => ({ ...c, loading: false, result: r }));
      setLastCheckRight(Boolean(r.correct));
      if (r.correct && !check.usedHint) {
        const n = checksInARow + 1;
        setChecksInARow(n);
        if (n >= 2) {
          setCoachQuiet(true);
          setQuietSinceIndex(currentPuzzleIndex);
        }
      } else {
        setChecksInARow(0);
      }
    } catch (_e) {
      setCheck((c) => ({ ...c, loading: false }));
      setEvaluationError("I couldn't check that just now. Please try again.");
    }
  };

  const hintCheck = async () => {
    if (!check || check.loading) return;
    setCheck((c) => ({ ...c, loading: true }));
    try {
      const r = await callLandingCheck({ hint: true });
      if (!r.eligible) {
        const uci = check.uci;
        setCheck(null);
        submitMove(uci);
        return;
      }
      setCheck((c) => ({ ...c, loading: false, hint: r, usedHint: true }));
    } catch (_e) {
      setCheck((c) => ({ ...c, loading: false }));
    }
  };

  const continueAfterCheck = () => {
    const uci = check?.uci;
    setCheck(null);
    if (uci) submitMove(uci);
  };

  const takeBackAfterCheck = () => {
    game.undo();
    setGame(new Chess(game.fen()));
    setCheck(null);
    setUserMove(null);
    setPuzzleState("thinking");
  };

  // Judge a move on the board against the frozen verified answer.
  const submitMove = async (userMoveUci) => {
    // Mark evaluating while the server resolves the frozen verified answer.
    setPuzzleState("evaluating");
    setEvaluationError("");

    let result = null;
    // Grading is a pure evaluation with no side effects, so a failure that is
    // clearly the server being briefly unreachable is worth one quiet retry.
    // A deploy restarts the backend for a couple of seconds, and without this
    // that window reaches whoever is mid-puzzle as "I couldn't verify that
    // move" -- which reads as though we doubt their move rather than that we
    // were not listening.
    const gradeOnce = async () => {
      const res = await fetch(`${API}/training/evaluate-puzzle-move`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          puzzle_id: currentPuzzle.puzzle_id || currentPuzzle.game_id,
          played_uci: userMoveUci,
        }),
      });
      if (res.ok) return { ok: true, data: await res.json() };
      // 502/503/504 mean nothing was listening. A 4xx is a real answer about
      // this puzzle and must never be retried into a different verdict.
      return { ok: false, retryable: res.status >= 500 };
    };

    try {
      let attempt = await gradeOnce();
      if (!attempt.ok && attempt.retryable) {
        await new Promise((resolve) => setTimeout(resolve, 1200));
        attempt = await gradeOnce();
      }
      if (attempt.ok) {
        result = attempt.data;
      }
    } catch (_e) {
      // A dropped connection is the same situation, so give it the one retry.
      try {
        await new Promise((resolve) => setTimeout(resolve, 1200));
        const attempt = await gradeOnce();
        result = attempt.ok ? attempt.data : null;
      } catch (_again) {
        result = null;
      }
    }

    // If the evaluator returned something usable, route by quality.
    if (result && result.quality && result.quality !== "invalid") {
      const bestSan = result.best_move_san || "";
      const feedback = result.feedback || "";
      if (result.correct && bestSan) {
        setVerifiedAnswer({ san: bestSan, uci: result.best_move_uci || "" });
      } else {
        setVerifiedAnswer(null);
      }

      try {
        await recordAttempt(currentPuzzle, result.quality, userMoveUci);
      } catch (_e) {
        game.undo();
        setGame(new Chess(game.fen()));
        setPuzzleState("thinking");
        setEvaluationError("I couldn't save and verify that move. Please try it again.");
        return false;
      }

      setCoachingFeedback(
        result.coaching_feedback || result.miss_coaching || null
      );
      // The coach stepped back and the piece landed where it can be won:
      // it steps back in.
      if (coachQuiet && result.concept_result === "fail") {
        setCoachQuiet(false);
        setChecksInARow(0);
        setSteppedIn(true);
      }

      if (result.is_best) {
        setPuzzleState("correct");
        setSolvedCount((prev) => prev + 1);
        setStreak((prev) => prev + 1);
        setEncouragement(feedback || getEncouragement("correct", streak + 1));
      } else if (result.is_acceptable) {
        // Good enough to advance, but name the sharper move. No streak credit —
        // strict lesson: the specific tactic mattered.
        setPuzzleState("acceptable");
        setSolvedCount((prev) => prev + 1);
        setEncouragement(feedback || `Solid. ${bestSan} was sharper.`);
      } else {
        setPuzzleState(
          result.concept_result === "pass" ? "concept_pass" : "incorrect"
        );
        setStreak(0);
        setEncouragement(feedback || getEncouragement("incorrect"));
        game.undo();
        setGame(new Chess(game.fen()));
      }
      return true;
    }

    // Verification is required. A network or server failure never becomes a
    // guessed success in the browser.
    game.undo();
    setGame(new Chess(game.fen()));
    setPuzzleState("thinking");
    setEvaluationError("I couldn't verify that move just now. Please try again.");
    return false;
  };
  
  // Record puzzle attempt. `quality` is optional — set when the graduated
  // evaluator ran; omitted on binary-match fallback.
  const recordAttempt = async (puzzle, quality, playedUci) => {
    const solved = quality === "best" || quality === "excellent";
    try {
      track(ANALYTICS_EVENTS.FUNNEL_TRAINING_SOLVE);
      trackCurriculum(ANALYTICS_EVENTS.INDEPENDENT_ATTEMPT, {
        surface: "legacy_prescribed_training",
        content_type: planId ? "prescribed_drill" : "pattern_drill",
        content_id: selectedModule?.module_id || selectedModule?.id || weakness,
        origin: planId ? "prescription" : "training",
        support_level: "none",
        outcome: solved ? "correct" : "incorrect",
        position_index: currentPuzzleIndex,
        is_recommended: Boolean(planId),
      });
      const response = await fetch(`${API}/training/puzzle-attempt`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          puzzle_id: puzzle.puzzle_id || puzzle.game_id,
          time_taken_ms: Date.now() - shownAtRef.current,
          played_uci: playedUci,
          submission_id: puzzleSubmissionId,
        }),
      });
      if (!response.ok) throw new Error("attempt was not accepted");
      const result = await response.json();
      rotatePuzzleSubmissionId();
      return result;
    } catch (e) {
      console.error("Error recording attempt:", e);
      throw e;
    }
  };
  
  // Next puzzle
  const nextPuzzle = () => {
    const nextIdx = currentPuzzleIndex + 1;
    if (nextIdx < trainingData.puzzles.length) {
      setCurrentPuzzleIndex(nextIdx);
      setPuzzleState("thinking");
      setUserMove(null);
      setCoachingFeedback(null);
      setVerifiedAnswer(null);
      setEvaluationError("");

      const nextPuzzle = trainingData.puzzles[nextIdx];
      if (nextPuzzle.fen) {
        const newGame = new Chess(nextPuzzle.fen);
        setGame(newGame);
        const turn = nextPuzzle.fen.split(" ")[1];
        setBoardOrientation(turn === "w" ? "white" : "black");
      }
    }
  };

  // Retry puzzle
  const retryPuzzle = () => {
    if (currentPuzzle?.fen) {
      const newGame = new Chess(currentPuzzle.fen);
      setGame(newGame);
      setPuzzleState("thinking");
      setUserMove(null);
      setCoachingFeedback(null);
      setVerifiedAnswer(null);
      setEvaluationError("");
    }
  };

  // Fetch unified caption for puzzles from user games
  useEffect(() => {
    if (
      currentPuzzle?.source === "your_game" &&
      currentPuzzle?.game_id &&
      currentPuzzle?.move_number &&
      (puzzleState === "correct" || puzzleState === "incorrect" || puzzleState === "acceptable")
    ) {
      // Fetch the unified caption from the real game analysis
      fetchCaption(currentPuzzle.game_id, currentPuzzle.move_number);
    }
  }, [currentPuzzle?.game_id, currentPuzzle?.move_number, currentPuzzle?.source, puzzleState, fetchCaption]);
  
  // Show solution
  const revealSolution = async () => {
    setEvaluationError("");
    try {
      const response = await fetch(`${API}/training/reveal-puzzle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          puzzle_id: currentPuzzle?.puzzle_id || currentPuzzle?.game_id,
        }),
      });
      if (!response.ok) throw new Error("reveal unavailable");
      const answer = await response.json();
      setVerifiedAnswer({
        san: answer.best_move_san,
        uci: answer.best_move_uci,
        sourceUci: answer.source_move_uci || "",
        replyUci: answer.reply_move_uci || "",
      });
      setCoachingFeedback(answer.coaching_feedback || null);
      setPuzzleState("revealed");
    } catch (_e) {
      setEvaluationError("I couldn't load the answer just now. Please try again.");
    }
  };
  
  // A clock focus has no puzzle pool. This route used to render an empty board
  // ("No puzzle available") under a coach heading while Progress called time
  // discipline the player's top focus. Show their own clock instead --
  // docs/time_management_practice_scope.md.
  // Check the focus the player actually HAS, not the word in the URL. On
  // /training that word is "current", which is in no set of focus keys, so the
  // guard silently passed and the puzzle surface rendered for a clock focus
  // that can never have puzzles.
  const effectiveFocus = weakness === "current" ? resolvedFocusTopic : weakness;
  if (effectiveFocus && CLOCK_FOCUSES.has(effectiveFocus)) {
    return <TimeProfilePanel />;
  }

  if (personalizedLesson) {
    return (
      <PersonalizedLessonWorkspace
        user={user}
        contentKind={personalizedKind}
        contentId={personalizedId}
        reviewMode={personalizedReview}
        variation={personalizedVariation}
        mode={personalizedMode}
      />
    );
  }

  if (picCheckPending) {
    return (
      <ChessLoader fullPage />
    );
  }

  if (mayHaveLesson && lessonWaiting) {
    return <Navigate to="/training/lesson" replace />;
  }

  if (picProjection) {
    return <PICPieceSafetyLesson projection={picProjection} />;
  }

  if (loading) {
    return (
      <ChessLoader fullPage label="Loading your training..." />
    );
  }
  
  if (error || !trainingData) {
    return (
      <div className="min-h-screen bg-background flex items-center justify-center">
        <div className="text-center">
          <AlertCircle className="w-8 h-8 text-red-500 mx-auto mb-4" />
          <p className="text-red-500">{error || "No training data available"}</p>
          <Button onClick={() => navigate("/home")} className="mt-4">
            Go Home
          </Button>
        </div>
      </div>
    );
  }
  
  // The lesson taught one idea and we have no puzzle on it. Say so and offer a
  // game: puzzles about something else would not be practice of the lesson.
  if (trainingData.idea && trainingData.puzzles.length === 0) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background px-6" data-testid="no-idea-puzzles">
        <div className="max-w-sm text-center">
          <p className="text-lg font-semibold text-foreground">No puzzles on this idea yet</p>
          <p className="mt-2 text-muted-foreground">
            Try it in a game instead. {trainingData.coaching_intro?.what_to_look_for}
          </p>
          <Button onClick={() => navigate("/play-with-coach")} className="mt-5 min-h-[44px]">
            Play a game
          </Button>
        </div>
      </div>
    );
  }

  // "acceptable" counts as solved for session-complete purposes — it was
  // good enough to advance, just not the sharpest.
  const isSolvedState = puzzleState === "correct" || puzzleState === "acceptable";
  const isComplete = currentPuzzleIndex >= trainingData.puzzles.length - 1 && isSolvedState;
  const totalPuzzles = trainingData.puzzles.length;
  const focusName =
    trainingData.coaching_intro?.lesson ||
    (weakness === "current" ? "Your focus" : weakness.replace(/_/g, " "));
  const solvedMoves = verifiedAnswer?.san;
  const verifiedSolution = solvedMoves;
  const fallbackPrinciple =
    currentPuzzle?.source === "your_game" && unifiedCaption?.caption_text
      ? unifiedCaption.caption_text
      : isSolvedState
        ? encouragement ||
          "You saw the pattern. That's exactly the instinct we're building."
        : currentPuzzle?.coaching?.what_you_missed ||
          trainingData?.coaching_intro?.what_to_look_for ||
          "Before moving, always check what your opponent just threatened.";
  // The game move that caused the problem, and the capture it allowed. Shown
  // before the solve so the player knows which move the drill is about; the
  // backend only sends them when the game move is not the answer.
  const isUci = (u) => typeof u === "string" && /^[a-h][1-8][a-h][1-8][qrbn]?$/.test(u);
  const problemArrows = [];
  if (puzzleState === "thinking" && isUci(currentPuzzle?.coaching?.problem_move_uci)) {
    const p = currentPuzzle.coaching.problem_move_uci;
    problemArrows.push([p.slice(0, 2), p.slice(2, 4), "red"]);
    const r = currentPuzzle.coaching.problem_reply_uci;
    if (isUci(r)) problemArrows.push([r.slice(0, 2), r.slice(2, 4), "blue"]);
  }
  // The check stage on the board: the landing square ringed; the hint draws
  // a line from every piece the three looks find; after the answer, the piece
  // that wins it (red) or nothing (safe).
  const checkArrows = [];
  const checkCircles = [];
  if (puzzleState === "checking" && check) {
    checkCircles.push([check.square, "green"]);
    if (check.result && !check.result.safe && check.result.answer_square) {
      checkArrows.push([check.result.answer_square, check.square, "red"]);
    } else if (check.hint && !check.result) {
      check.hint.looks.forEach((look) =>
        look.found.forEach((f) => checkArrows.push([f.sq, check.square, "blue"])));
    }
  }
  const doneStates = ["correct", "acceptable", "revealed"];
  const seenLine =
    doneStates.includes(puzzleState) && currentPuzzle?.source === "your_game"
      ? whatISaw({
          gameSeconds: currentPuzzle?.your_move_seconds,
          todayMs: firstMoveMsRef.current,
          solved: puzzleState !== "revealed",
          checkedRight: lastCheckRight,
        })
      : null;
  const watching = Boolean(currentPuzzle?.coaching?.landing_check && coachQuiet);
  const feedbackView = buildTrainingFeedbackView({
    puzzleState,
    userMove,
    sourceMove: currentPuzzle?.your_move,
    verifiedSolution,
    patternType: currentPuzzle?.pattern_type || weakness,
    coaching: coachingFeedback,
    fallback: fallbackPrinciple,
  });

  // Socratic question — use coaching.question if backend provides one, else
  // the spec the backend serves for this category, else a safe default.
  //
  // The templates below used to ask a diagnostic question ("Which of your
  // pieces has no defender?") on a card that grades a single move. The player
  // answers the question truthfully, plays a move that fits it, and is marked
  // wrong. The question has to describe what is actually accepted, so the
  // backend owns it now — services/lesson_question_spec.py — and this is the
  // fallback for payloads served before it existed.
  const socraticQuestion =
    currentPuzzle?.coaching?.question ||
    currentPuzzle?.question ||
    (currentPuzzle?.source === "your_game"
      ? "Before you moved — what did you miss?"
      : {
          piece_safety: "Play a move that leaves nothing of yours hanging.",
          poor_piece_safety: "Play a move that leaves nothing of yours hanging.",
          tactical_oversight:
            "There is a tactic here that is easy to walk straight past. Find it.",
          missed_tactic: "There is a tactic in this position. Find it.",
          missed_threat:
            "Your king is the problem in this position. Find the move that fixes it.",
          opponent_threats:
            "Your king is the problem in this position. Find the move that fixes it.",
          calculation_depth:
            "One line here runs further than it looks. Find the move that still holds up two moves deep.",
          king_safety:
            "Your king is the problem in this position. Find the move that fixes it.",
        }[weakness] ||
        "Find the move this position asks for.");

  // Color / side to move — parse from FEN
  const toMoveLabel = (() => {
    try {
      const turn = currentPuzzle?.fen?.split(" ")[1];
      return turn === "b" ? "Black to move" : "White to move";
    } catch {
      return "";
    }
  })();

  return (
    <div className="experience-page experience-training-page min-h-screen bg-background text-foreground" data-testid="prescribed-training">
      <div className="cg-page cg-page--wide">

        {/* Back nav — subtle. navigate(-1) is a no-op when this page was
            reached with no prior in-app history (direct link, refresh, or
            the first page loaded in the tab) — several pages link here, so
            that's a common landing state. Fall back to /home when there's
            nothing to pop. */}
        <button
          onClick={() => {
            if (window.history.state?.idx > 0) {
              navigate(-1);
            } else {
              navigate("/home");
            }
          }}
          className="text-[11.5px] text-muted-foreground hover:text-foreground transition-colors inline-flex min-h-[44px] items-center gap-1.5 mb-6"
        >
          <ArrowLeft className="w-3 h-3" strokeWidth={1.75} />
          Back
        </button>

        <CanonicalTrainingAssignment context={canonicalContext} />

        {/* The quick check. Renders nothing unless this player is
            enrolled AND a valid item exists, so an unenrolled player
            sees no empty shell -- and /assessment/rendered is only
            acknowledged when an item is actually painted, which is the
            one funnel stage a server cannot witness. */}
        <MicroAssessment entryPoint="training" />

        {geometryCatalog?.modules?.length > 0 && (
          <button
            type="button"
            onClick={() => navigate("/training/geometry")}
            className="w-full text-left mb-8 rounded-xl border border-emerald-500/25 bg-emerald-500/[0.05] px-5 py-4 hover:bg-emerald-500/[0.09] transition-colors"
            data-testid="board-geometry-entry"
          >
            <p className="text-[10px] uppercase tracking-[0.22em] text-emerald-700 dark:text-emerald-300 font-semibold mb-1.5">
              Board Geometry
            </p>
            <div className="flex items-center justify-between gap-4">
              <div>
                <p className="font-serif text-xl">See the shape before the tactic</p>
                <p className="text-sm text-muted-foreground mt-1">
                  Diagonal, straight line, knight L, and pawn V.
                </p>
              </div>
              <ChevronRight className="w-5 h-5 text-emerald-700 flex-none" />
            </div>
          </button>
        )}

        {/* [PART C] Module selector — shown when viewing a training plan */}
        {modules && modules.modules && modules.modules.length > 0 && (
          <div className="cg-panel mb-10 p-5">
            <div className="mb-4">
              <p className="cg-eyebrow mb-2">Choose where we begin</p>
              <h2 className="text-lg font-semibold text-foreground">{modules.plan_name}</h2>
              <p className="text-sm text-muted-foreground mt-1">{modules.description}</p>
            </div>

            <div className="mb-4">
              <p className="text-xs font-semibold text-muted-foreground mb-3">Pick the part you want to work through now.</p>
              <div className="flex flex-wrap gap-2">
                {modules.modules.map((mod, i) => (
                  <button
                    key={i}
                    onClick={() => setSelectedModule(mod)}
                    className={`px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                      selectedModule?.module_id === mod.module_id
                        ? "bg-[#7FB069] text-[#071411]"
                        : "bg-card border border-border text-foreground hover:bg-muted/50"
                    }`}
                  >
                    {mod.title}
                  </button>
                ))}
              </div>
            </div>

            {selectedModule && (
              <div className="text-sm text-foreground bg-card/70 p-4 rounded-2xl border border-border">
                <p className="font-medium mb-1">{selectedModule.title}</p>
                <p>{selectedModule.description}</p>
              </div>
            )}
          </div>
        )}

        {/* ─── Page head: focus + progress pips ─── */}
        <div className="cg-hero mb-10 md:mb-14">
          <p className="cg-eyebrow">Today with your coach</p>
          <h1 className="mt-3 font-heading text-[clamp(2rem,5vw,3.6rem)] font-semibold leading-[1.04] tracking-[-0.04em] capitalize">
            Let’s practise {focusName}.
          </h1>
          <p className="cg-lede">Take one position at a time. I’m more interested in what you check than how quickly you move.</p>
          <div className="mt-6 flex items-center gap-5">
            <SessionPath
              total={totalPuzzles}
              index={currentPuzzleIndex}
              doneNow={doneStates.includes(puzzleState)}
            />
          </div>
        </div>

        <WeekStrip week={trainingData.week_step} />

        {/* Pool-thin note: we returned fewer puzzles than the session target.
            Explains WHY so the user doesn't think the app is broken. Once
            solved, puzzles don't reappear — the pool grows as games get
            imported or other users contribute. */}
        {trainingData.pool_thin && (
          <div
            className="mb-8 md:mb-10 px-4 py-3 rounded-lg border border-amber-500/25 bg-amber-500/[0.04]"
            data-testid="pool-thin-notice"
          >
            <p className="text-[12px] text-amber-700 dark:text-amber-300/80 leading-relaxed">
              {totalPuzzles === 0 ? (
                <>
                  No puzzles for <span className="font-medium">{focusName}</span> yet.
                  Import more games or practice another pattern while the pool grows.
                </>
              ) : (
                <>
                  You've seen most of what we have for <span className="font-medium">{focusName}</span>.
                  Solved puzzles don't repeat — more will arrive as you (or the community)
                  add more games.
                </>
              )}
            </p>
          </div>
        )}

        {/* ─── Difficulty Selector (2026-07-09) ─── */}
        {selectedDifficulty && trainingData?.recommended_difficulty && (
          <DifficultySelector
            selectedDifficulty={selectedDifficulty}
            recommendedDifficulty={trainingData.recommended_difficulty}
            userRating={trainingData.user_rating}
            solveRates={solveRates}
            onSelectDifficulty={setSelectedDifficulty}
            showRecommendation={true}
          />
        )}

        {/* ─── Stage: board + coaching panel ─── */}
        <div className="grid grid-cols-1 lg:grid-cols-[minmax(320px,520px)_1fr] gap-8 lg:gap-14 items-start">

          {/* Board column */}
          <div className="w-full">
            {currentPuzzle?.fen ? (
              <>
                <div className="experience-board-stage rounded-xl overflow-hidden ring-1 ring-border">
                  <LichessBoard
                  ref={boardRef}
                  fen={game.fen()}
                  result={puzzleState === "correct" || puzzleState === "acceptable" ? "correct"
                    : puzzleState === "incorrect" ? "wrong" : null}
                  orientation={boardOrientation}
                  onMove={(moveData) => {
                    if (puzzleState === "thinking" && moveData) {
                      onDrop(moveData.from, moveData.to);
                    }
                  }}
                  interactive={puzzleState === "thinking"}
                  viewOnly={puzzleState !== "thinking" && puzzleState !== "checking"}
                  selectionOnly={puzzleState === "checking" && !check?.result}
                  showDests={puzzleState !== "checking"}
                  onSquareClick={(sq) => {
                    // Only a tap on one of the opponent's pieces is an answer;
                    // a stray tap on an empty square is not held against you.
                    if (puzzleState !== "checking" || check?.result) return;
                    const target = game.get(sq);
                    if (target && target.color === game.turn()) answerCheck(sq);
                  }}
                  circles={checkCircles}
                  arrows={
                    feedbackView.showSolution
                      ? (() => {
                          const arrows = [];
                          if (verifiedAnswer?.uci) {
                            arrows.push([
                              verifiedAnswer.uci.slice(0, 2),
                              verifiedAnswer.uci.slice(2, 4),
                              "green",
                            ]);
                          }
                          if (verifiedAnswer?.sourceUci) {
                            arrows.push([
                              verifiedAnswer.sourceUci.slice(0, 2),
                              verifiedAnswer.sourceUci.slice(2, 4),
                              "red",
                            ]);
                          }
                          if (verifiedAnswer?.replyUci) {
                            arrows.push([
                              verifiedAnswer.replyUci.slice(0, 2),
                              verifiedAnswer.replyUci.slice(2, 4),
                              "blue",
                            ]);
                          }
                          if (currentPuzzle.threat) {
                            const threat = currentPuzzle.threat;
                            if (threat.length === 4 && /^[a-h][1-8][a-h][1-8]$/.test(threat)) {
                              arrows.push([threat.slice(0, 2), threat.slice(2, 4), "orange"]);
                            }
                          }
                          return arrows;
                        })()
                      : puzzleState === "checking"
                        ? checkArrows
                        : problemArrows
                  }
                  highlights={
                    feedbackView.showSolution
                      ? (() => {
                          const highlights = [];
                          if (currentPuzzle.your_move_uci) {
                            highlights.push(currentPuzzle.your_move_uci.slice(0, 2));
                            highlights.push(currentPuzzle.your_move_uci.slice(2, 4));
                          }
                          if (currentPuzzle.threat) {
                            const threat = currentPuzzle.threat;
                            if (/^[a-h][1-8]$/.test(threat)) {
                              highlights.push(threat);
                            } else if (threat.includes("x")) {
                              const match = threat.match(/x([a-h][1-8])/);
                              if (match) highlights.push(match[1]);
                            }
                          }
                          return highlights;
                        })()
                      : []
                  }
                  />
                </div>
                {!feedbackView.showSolution && problemArrows.length > 0 && (
                  <div
                    data-testid="training-problem-legend"
                    className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-[11.5px] text-muted-foreground"
                  >
                    <span className="inline-flex items-center gap-2">
                      <span className="h-2 w-2 rounded-full bg-rose-500" />
                      Your move in the game
                    </span>
                    {problemArrows.length > 1 && (
                      <span className="inline-flex items-center gap-2">
                        <span className="h-2 w-2 rounded-full bg-blue-500" />
                        How the opponent takes it
                      </span>
                    )}
                  </div>
                )}
                {feedbackView.showSolution && verifiedAnswer?.sourceUci && (
                  <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-[11.5px] text-muted-foreground">
                    <span className="inline-flex items-center gap-2">
                      <span className="h-2 w-2 rounded-full bg-rose-500" />
                      Original move
                    </span>
                    {verifiedAnswer?.replyUci && (
                      <span className="inline-flex items-center gap-2">
                        <span className="h-2 w-2 rounded-full bg-blue-500" />
                        Opponent's reply
                      </span>
                    )}
                    <span className="inline-flex items-center gap-2">
                      <span className="h-2 w-2 rounded-full bg-emerald-500" />
                      Coach's move
                    </span>
                  </div>
                )}
              </>
            ) : currentPuzzle?.game_url ? (
              <div className="aspect-square bg-muted/40 rounded-lg flex items-center justify-center">
                <div className="text-center p-6">
                  <p className="text-muted-foreground mb-4">
                    This puzzle is from Lichess
                  </p>
                  <Button onClick={() => window.open(currentPuzzle.game_url, "_blank")}>
                    Solve on Lichess
                  </Button>
                </div>
              </div>
            ) : (
              <div className="aspect-square bg-muted/40 rounded-lg flex items-center justify-center">
                <p className="text-muted-foreground">No puzzle available</p>
              </div>
            )}
          </div>

          {/* Coaching panel */}
          <div className="pt-2 flex flex-col min-h-[480px]">
            {!currentPuzzle ? (
              // The framing text and Socratic question below both fall back to
              // static per-weakness copy ("Which of your pieces has no
              // defender?") when there's no real puzzle to draw from — that
              // fallback exists for a puzzle whose fields are sparse, not for
              // an EMPTY pool. Rendered unconditionally, it asked a confident,
              // specific-sounding question next to a board that said "No
              // puzzle available" — coaching content with nothing behind it.
              // The banner above already explains why the pool is empty.
              <div className="flex items-center justify-center h-full text-muted-foreground text-[13.5px]">
                Nothing to solve here right now.
              </div>
            ) : puzzleState === "checking" && check ? (
              <LandingCheck
                check={check}
                onSafe={() => answerCheck("safe")}
                onHint={hintCheck}
                onContinue={continueAfterCheck}
                onTakeBack={takeBackAfterCheck}
              />
            ) : (puzzleState === "thinking" || puzzleState === "evaluating") ? (
              <PuzzlePrompt
                framing={
                  [
                    currentPuzzle?.coaching?.personal_note,
                    currentPuzzle?.coaching?.why_this_matters,
                  ].filter(Boolean).join(" ") ||
                  currentPuzzle?.framing_text ||
                  currentPuzzle?.context ||
                  (currentPuzzle?.source === "your_game"
                    ? `From your own game — you had this position and the coach thought you could do better.`
                    : `This puzzle trains ${weakness.replace(/_/g, " ")}. Keep solving similar patterns and the recognition sticks.`)
                }
                question={
                  puzzleState === "evaluating"
                    ? "Checking your move…"
                    : evaluationError || socraticQuestion
                }
                toMoveLabel={toMoveLabel}
                missRateText={null}
                rating={null}
                onReveal={revealSolution}
                onSkip={nextPuzzle}
                isFromOwnGame={currentPuzzle?.source === "your_game"}
                watching={watching}
                justStepped={watching && quietSinceIndex === currentPuzzleIndex - 1}
              />
            ) : (
              <FeedbackPanel
                outcome={feedbackView.outcome}
                principle={feedbackView.headline}
                takeaway={feedbackView.takeaway}
                nextStep={feedbackView.nextStep}
                unifiedCaptionLoading={
                  !coachingFeedback &&
                  unifiedCaptionLoading &&
                  currentPuzzle?.source === "your_game"
                }
                san={feedbackView.san}
                threat={currentPuzzle?.threat}
                seenLine={seenLine}
                steppedIn={steppedIn}
                isComplete={isComplete}
                onNext={nextPuzzle}
                onRetry={retryPuzzle}
                onReveal={revealSolution}
                canReveal={feedbackView.canReveal}
                onComplete={() => navigate("/home")}
              />
            )}
          </div>
        </div>

        {/* Similar moments (docs/similar_moments_scope.md): after a
            landing-square drill is done, a stronger player's same kind of
            moment, the coach's three looks, and the other side. */}
        {currentPuzzle?.coaching?.landing_check && doneStates.includes(puzzleState) && (
          <SimilarMoment puzzleId={currentPuzzleKey} />
        )}
      </div>
    </div>
  );
}

/* ────────────────────────────────────────────────────────────────────────── */
/*  Design-system components (from redesign/03_Training.html)                 */
/* ────────────────────────────────────────────────────────────────────────── */

// Session progress lives in components/training/CoachEye.jsx (SessionPath):
// done / now / to come, with no red and no score.

// Pre-solve: provenance + Socratic question + community signal
function PuzzlePrompt({
  framing,
  question,
  toMoveLabel,
  onReveal,
  onSkip,
  isFromOwnGame,
  watching = false,
  justStepped = false,
}) {
  return (
    <>
      {/* Provenance — the differentiator */}
      <div className="mb-8">
        <div className="cg-eyebrow mb-3 flex items-center gap-2">
          <Eye className="h-3.5 w-3.5" strokeWidth={1.75} />
          {isFromOwnGame ? "Coach's eye · from your game" : "Coach's eye"}
        </div>
        <p className="text-[13.5px] text-muted-foreground leading-relaxed max-w-[420px]">
          {framing}
        </p>
      </div>

      {/* Socratic question — heart of the page */}
      <motion.div
        key={question}
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.35, ease: "easeOut" }}
        className="mb-auto"
      >
        <p className="font-serif italic text-[22px] md:text-[26px] leading-[1.25] tracking-[-0.01em] text-foreground max-w-[440px]">
          {question}
        </p>
        {toMoveLabel && (
          <p className="mt-4 text-[12.5px] text-muted-foreground">
            {toMoveLabel}. Play the move on the board.
          </p>
        )}
        {watching && <CoachWatching justStepped={justStepped} />}
      </motion.div>

      {/* Footer: community signal + escape hatches */}
      <div className="pt-8 mt-8 border-t border-border/60 space-y-5">
        <div className="flex items-center gap-5 text-[12.5px] flex-wrap">
          <button
            onClick={onReveal}
            className="text-muted-foreground hover:text-foreground transition-colors inline-flex min-h-[44px] items-center gap-1.5"
          >
            <Eye className="h-3.5 w-3.5" strokeWidth={1.75} />
            Show the move
          </button>
          <span className="text-border">·</span>
          <button
            onClick={onSkip}
            className="text-muted-foreground hover:text-foreground transition-colors inline-flex min-h-[44px] items-center"
          >
            Skip this one
          </button>
        </div>
      </div>
    </>
  );
}

// Post-solve: correct / missed / revealed
function FeedbackPanel({
  outcome,
  principle,
  san,
  takeaway,
  nextStep,
  threat,
  seenLine,
  steppedIn,
  isComplete,
  onNext,
  onRetry,
  onReveal,
  canReveal,
  onComplete,
  unifiedCaptionLoading,
}) {
  const isCorrect = outcome === "correct";
  const isRevealed = outcome === "revealed";
  const isSafe = outcome === "safe";
  const toneBorder = isCorrect
    ? "border-emerald-400/30 bg-emerald-500/[0.04]"
    : isRevealed
      ? "border-blue-400/30 bg-blue-500/[0.04]"
      : isSafe
        ? "border-amber-400/35 bg-amber-500/[0.05]"
      : "border-rose-400/30 bg-rose-500/[0.04]";
  const label = isCorrect
    ? "Correct"
    : isRevealed
      ? "Explanation"
      : isSafe
        ? "Safe idea"
        : "Try again";
  const toneAccent = isCorrect
    ? "text-emerald-600 dark:text-emerald-300"
    : isRevealed
      ? "text-blue-600 dark:text-blue-300"
      : isSafe
        ? "text-amber-700 dark:text-amber-300"
      : "text-rose-600 dark:text-rose-300";

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: "easeOut" }}
      className={`rounded-2xl border p-6 md:p-7 ${toneBorder}`}
    >
      <div className="grid grid-cols-[auto_1fr] md:grid-cols-[auto_1fr_auto] gap-5 md:gap-6 items-start">
        {/* Glyph */}
        <div
          className={`h-10 w-10 rounded-full flex items-center justify-center border ${
            isCorrect
              ? "border-emerald-400/40 bg-emerald-500/10"
              : isRevealed
                ? "border-blue-400/40 bg-blue-500/10"
                : isSafe
                  ? "border-amber-400/40 bg-amber-500/10"
                : "border-rose-400/40 bg-rose-500/10"
          }`}
        >
          {isCorrect ? (
            <CheckCircle2 className="h-4 w-4 text-emerald-500" strokeWidth={2} />
          ) : isRevealed ? (
            <Eye className="h-4 w-4 text-blue-500" strokeWidth={2} />
          ) : isSafe ? (
            <CheckCircle2 className="h-4 w-4 text-amber-600" strokeWidth={2} />
          ) : (
            <RotateCcw className="h-4 w-4 text-rose-500" strokeWidth={2} />
          )}
        </div>

        {/* Copy */}
        <div>
          <div className="flex items-baseline gap-3 mb-3 flex-wrap">
            <span
              className={`text-[10.5px] uppercase tracking-[0.2em] font-semibold ${toneAccent}`}
            >
              {label}
            </span>
            {san && (
              <span className="font-mono text-[12px] text-muted-foreground">{san}</span>
            )}
          </div>
          {steppedIn && <CoachSteppedIn />}
          <p className="font-serif text-[17px] md:text-[19px] leading-snug text-foreground max-w-[540px] mb-3">
            {unifiedCaptionLoading ? (
              <span className="inline-flex items-center gap-2">
                <Loader2 className="h-4 w-4 animate-spin" />
                Loading teaching...
              </span>
            ) : (
              principle
            )}
          </p>
          {threat && !isCorrect && (
            <p className="text-[13px] text-muted-foreground leading-relaxed max-w-[560px] mb-3">
              <span className="font-medium text-foreground/80">Threat: </span>
              {threat}
            </p>
          )}

          {takeaway && (
            <p className="mt-3 text-[12px] italic text-muted-foreground leading-relaxed pl-1 max-w-[560px]">
              {takeaway}
            </p>
          )}
          {seenLine && (
            <div data-testid="training-what-i-saw" className="mt-4 border-t border-border/60 pt-3 max-w-[560px]">
              <p className="cg-eyebrow flex items-center gap-1.5 mb-1">
                <Eye className="h-3 w-3" strokeWidth={1.75} />
                What I saw
              </p>
              <p className="text-note text-foreground/85">{seenLine}</p>
            </div>
          )}
          {nextStep && (
            <p className="mt-3 text-[12px] text-muted-foreground leading-relaxed max-w-[560px]">
              <span className="font-medium text-foreground/80">Next: </span>
              {nextStep}
            </p>
          )}
        </div>

        {/* Next */}
        <div className="col-span-2 md:col-span-1 md:text-right mt-2 md:mt-0">
          {isComplete ? (
            <Button onClick={onComplete} className="h-10 px-5 rounded-lg font-medium">
              <Trophy className="mr-2 h-3.5 w-3.5" />
              Training complete
            </Button>
          ) : isCorrect || isRevealed ? (
            <Button onClick={onNext} className="h-10 px-5 rounded-lg font-medium">
              Next puzzle
              <ChevronRight className="ml-2 h-3.5 w-3.5" />
            </Button>
          ) : (
            <div className="flex md:flex-col items-center md:items-end gap-2">
              <Button onClick={onRetry} className="h-10 px-5 rounded-lg font-medium">
                <RotateCcw className="mr-2 h-3.5 w-3.5" />
                Try again
              </Button>
              {canReveal && (
                <button
                  onClick={onReveal}
                  className="text-[11.5px] text-muted-foreground hover:text-foreground transition-colors"
                >
                  Explain and show answer
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </motion.div>
  );
}
