/**
 * DiagnosticPuzzles.jsx — Diagnostic V2: consequence-based grading.
 *
 * 25-puzzle diagnostic that measures chess understanding, not engine-move compliance.
 * Grading: consequence-based (UNDERSTOOD/PARTIAL/MISSING based on move outcome).
 * UI: concept progress chips + per-puzzle verdict + results breakdown per-concept.
 *
 * Spec: docs/diagnostic_v2_scope.md
 */

import { useState, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { Chess } from "chess.js";
import { API } from "@/App";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import LichessBoard from "@/components/LichessBoard";
import ChessLoader from "@/components/ChessLoader";
import Layout from "@/components/Layout";
import { Button } from "@/components/ui/button";
import { ArrowRight, CheckCircle2, AlertCircle, TrendingUp } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";

const DiagnosticPuzzles = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [puzzle, setPuzzle] = useState(null);
  // The answer used to appear and then the board swapped 2s later with no
  // way to move on sooner. The payload is parked here so the reveal can be
  // ended early by the player instead of only waited out.
  // What the board is actually showing: the player's move, once made,
  // until the next puzzle replaces it.
  const [floorStop, setFloorStop] = useState(false);
  const [playedFen, setPlayedFen] = useState(null);
  const [playedSquares, setPlayedSquares] = useState(null);
  const pendingNextRef = useRef(null);
  const advanceTimerRef = useRef(null);
  const [puzzleNumber, setPuzzleNumber] = useState(1);
  const [verdict, setVerdict] = useState(null); // {verdict, explanation, cp_loss, concept_progress}
  const [diagnosis, setDiagnosis] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [conceptProgress, setConceptProgress] = useState({}); // per-concept verdicts
  const [showExitConfirm, setShowExitConfirm] = useState(false);
  // The unmount cleanup below closes over its first render, so it needs a ref
  // rather than the state value to know whether a diagnosis already exists.
  const diagnosisRef = useRef(null);
  const boardRef = useRef(null);
  const navigateRef = useRef(navigate);
  // Analytics (2026-08-05 residency, revised event list -- "where does
  // commitment break," not every answer). Refs, not state: firing must
  // never trigger a re-render.
  const firstAnswerFiredRef = useRef(false);

  useEffect(() => {
    navigateRef.current = navigate;
  }, [navigate]);

  // ── Start the diagnostic on mount ──────────────────────────────
  useEffect(() => {
    (async () => {
      try {
        // /diagnostic?force=1 lets an owner account retake it from scratch.
        // The backend ignores the flag for everyone else.
        const forceRetake =
          new URLSearchParams(window.location.search).get("force");
        const startUrl = forceRetake
          ? `${API}/diagnostic/start?force=true`
          : `${API}/diagnostic/start`;
        const res = await fetch(startUrl, {
          method: "POST",
          credentials: "include",
        });
        if (res.status === 401) {
          // Not authenticated - redirect to login with redirect_to parameter
          navigateRef.current(`/login?redirect_to=${encodeURIComponent('/diagnostic')}`);
          return;
        }
        if (!res.ok) {
          setError(`Could not start diagnostic (${res.status}).`);
          setLoading(false);
          return;
        }
        const data = await res.json();
        if (data.status === "superseded") {
          // User has 10+ analyzed games — diagnostic isn't needed.
          navigateRef.current("/home");
          return;
        }
        if (data.status === "no_pool") {
          setError(data.message || "No puzzles available yet.");
          setLoading(false);
          return;
        }
        if (data.status === "in_progress" && data.puzzle) {
          // Fresh (puzzle 1) vs. a real return to an already-started
          // session are different user stories -- don't conflate them
          // into one "started" event.
          if ((data.current_index || 1) <= 1) {
            track(ANALYTICS_EVENTS.DIAGNOSTIC_STARTED);
          } else {
            track(ANALYTICS_EVENTS.DIAGNOSTIC_RESUMED, { puzzle_number: data.current_index });
          }
          setPuzzle(data.puzzle);
          setPuzzleNumber(data.current_index || 1);
          setLoading(false);
          return;
        }
        if (data.status === "complete") {
          // Edge case: server says already complete. Fetch the result.
          await loadResult();
          setLoading(false);
          return;
        }
        setError("Unexpected response from server.");
        setLoading(false);
      } catch (e) {
        console.error("Diagnostic error:", e);
        setError(`Network error: ${e.message}`);
        setLoading(false);
      }
    })();
  }, []);

  // Leaving without pressing "finish" used to throw the answers away. The
  // backend has always been willing to score a partial run -- /diagnostic/exit
  // says so in as many words -- but only the confirm-dialog button ever called
  // it, so navigating away, hitting back or closing the tab left the session
  // stuck in_progress forever. Measured on production: 34 of 40 sessions were
  // stranded that way, holding 104 answered puzzles between them, one of them
  // 19 answers deep.
  //
  // Report the partial run on the way out instead. keepalive lets the request
  // finish after the page is gone, and the backend no-ops when the session is
  // already finished, so a normal completion is unaffected.
  const answeredRef = useRef(0);
  const reportedRef = useRef(false);
  useEffect(() => {
    answeredRef.current = Math.max(0, puzzleNumber - 1) + (verdict ? 1 : 0);
  }, [puzzleNumber, verdict]);
  useEffect(() => {
    diagnosisRef.current = diagnosis;
  }, [diagnosis]);
  useEffect(() => {
    const reportPartialRun = () => {
      if (reportedRef.current) return;
      if (answeredRef.current < 1) return;   // nothing to score
      if (diagnosisRef.current) return;      // already scored
      reportedRef.current = true;
      try {
        // checkpoint=true: score what they answered, leave the run open so
        // they can still finish it later.
        fetch(`${API}/diagnostic/exit?checkpoint=true`, {
          method: "POST",
          credentials: "include",
          keepalive: true,
        }).catch(() => {});
      } catch { /* leaving anyway */ }
    };
    window.addEventListener("pagehide", reportPartialRun);
    return () => {
      window.removeEventListener("pagehide", reportPartialRun);
      reportPartialRun();
    };
  }, []);

  // A tab backgrounded mid-puzzle is a different user story from a
  // session resumed days later -- "interrupted" vs. "came back." Only
  // fires while an unanswered puzzle is actually on screen.
  useEffect(() => {
    const onVisibility = () => {
      if (document.hidden && puzzle && !verdict) {
        track(ANALYTICS_EVENTS.DIAGNOSTIC_PAUSE, { puzzle_number: puzzleNumber });
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [puzzle, verdict, puzzleNumber]);

  // The diagnosis screen is the current candidate for "a personal insight
  // was delivered" -- fire once when it first renders. source is fixed at
  // "diagnostic" on purpose; see the vocabulary note in analytics.js for
  // why Home/Review aren't wired in yet.
  const insightShownFiredRef = useRef(false);
  useEffect(() => {
    if (diagnosis && !insightShownFiredRef.current) {
      insightShownFiredRef.current = true;
      track(ANALYTICS_EVENTS.INSIGHT_SHOWN, {
        insight_id: "diagnostic_headline_gap",
        source: "diagnostic",
        version: 1,
      });
    }
  }, [diagnosis]);

  const loadResult = async () => {
    try {
      const res = await fetch(`${API}/diagnostic/result`, {
        credentials: "include",
      });
      if (res.ok) {
        const data = await res.json();
        setDiagnosis(data.diagnosis);
      }
    } catch { /* non-fatal */ }
  };

  // ── Convert chessground move to SAN ────────────────────────────
  // Returns the SAN *and* the position it produces. The FEN used to be
  // computed here and thrown away, which is why the board never moved: the
  // player dropped a rook on d2, the request went out, and the rook stayed
  // where it was until the whole puzzle was replaced.
  const playMove = (fen, from, to, promotion) => {
    try {
      const board = new Chess(fen);
      const result = board.move({ from, to, promotion: promotion || "q" });
      if (!result) return null;
      return { san: result.san, fenAfter: board.fen(), from, to };
    } catch {
      return null;
    }
  };

  // ── Submit an attempt ──────────────────────────────────────────
  const applyPending = () => {
    const pending = pendingNextRef.current;
    if (!pending) return;
    if (advanceTimerRef.current) clearTimeout(advanceTimerRef.current);
    advanceTimerRef.current = null;
    pendingNextRef.current = null;
    if (pending.type === "complete") {
      setFloorStop(!!pending.data.floor_stop);
      setDiagnosis(pending.data.diagnosis);
      setPuzzle(null);
    } else {
      setPuzzle(pending.data.puzzle);
      setPuzzleNumber((n) => pending.data.current_index || pending.data.puzzle_number || n);
    }
    setVerdict(null);
    setPlayedFen(null);
    setPlayedSquares(null);
    setSubmitting(false);
  };

  useEffect(() => () => {
    if (advanceTimerRef.current) clearTimeout(advanceTimerRef.current);
  }, []);

  const handleMove = async (moveData) => {
    if (!puzzle || submitting) return;
    const played = playMove(puzzle.fen, moveData.from, moveData.to, moveData.promotion);
    if (!played) return;
    const san = played.san;

    // Show it at once. Waiting for the verdict to come back would make the
    // board lag the player's own hand by a round trip.
    setPlayedFen(played.fenAfter);
    setPlayedSquares([played.from, played.to]);
    setSubmitting(true);
    try {
      const res = await fetch(`${API}/diagnostic/attempt`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          puzzle_id: puzzle.puzzle_id,
          user_move_san: san,
        }),
      });
      if (!res.ok) {
        setError(`Could not record your answer (${res.status}).`);
        setSubmitting(false);
        return;
      }
      const data = await res.json();

      if (!firstAnswerFiredRef.current) {
        firstAnswerFiredRef.current = true;
        track(ANALYTICS_EVENTS.DIAGNOSTIC_FIRST_ANSWER);
      }
      // Deliberately no verdict/correctness in the props -- per the
      // residency review, the funnel question is "where does commitment
      // break," not "grade every answer." puzzle_number is enough to
      // plot the drop-off curve.
      track(ANALYTICS_EVENTS.DIAGNOSTIC_PUZZLE_COMPLETED, { puzzle_number: puzzleNumber });

      // A multi-move line that is still going: the server sends
      // verdict:null (the puzzle is not finished) and puts the real result
      // in step_verdict. Rendering verdict:null hit the final else branch
      // and announced "Not this one" on a CORRECT first move of a mate in
      // two -- judging a puzzle that had not been answered yet.
      //
      // Mohit: "it should not say anything on move 1, if it is right." So
      // nothing is said. The board plays their move and the opponent's
      // reply, which is the only feedback a half-finished line has earned.
      //
      // Only a half-finished line: every other answer also comes back
      // "in_progress" with the next position, and those did earn a reply.
      const stillInLine = data.status === "in_progress" && data.multi_move && !data.verdict;
      if (stillInLine) {
        if (data.concept_progress) setConceptProgress(data.concept_progress);
        pendingNextRef.current = { type: "next", data };
        advanceTimerRef.current = setTimeout(applyPending, 1000);
        return;
      }

      // Show the verdict card so the user gets feedback.
      setVerdict({
        // The older question set answers with is_correct, not a verdict.
        verdict: data.verdict || (data.is_correct === true ? "UNDERSTOOD"
          : data.is_correct === false ? "MISSING" : "UNGRADED"),
        explanation: data.explanation
          || (data.is_correct === false && data.best_move_san
            ? `The move was ${data.best_move_san}.` : null),
      });

      // Update concept progress
      if (data.concept_progress) {
        setConceptProgress(data.concept_progress);
      }

      if (data.status === "complete") {
        track(ANALYTICS_EVENTS.DIAGNOSTIC_COMPLETED, { exited_early: false, puzzle_count: puzzleNumber });
        // Hold the verdict, then reveal the diagnosis.
        pendingNextRef.current = { type: "complete", data };
        advanceTimerRef.current = setTimeout(applyPending, 2400);
        return;
      }

      // Move to the next puzzle after the reveal, or as soon as they ask.
      pendingNextRef.current = { type: "next", data };
      advanceTimerRef.current = setTimeout(applyPending, 2400);
    } catch (e) {
      setError("Network error submitting your answer.");
      setSubmitting(false);
    }
  };

  // ── Finish early — score whatever's solved and STILL build the profile ──
  const handleExit = async () => {
    reportedRef.current = true;  // the explicit path owns the report now
    track(ANALYTICS_EVENTS.DIAGNOSTIC_ABANDONED, { puzzle_number: puzzleNumber });
    try {
      const res = await fetch(`${API}/diagnostic/exit`, {
        method: "POST",
        credentials: "include",
      });
      if (res.ok) {
        const data = await res.json();
        if (data.diagnosis) {
          track(ANALYTICS_EVENTS.DIAGNOSTIC_COMPLETED, { exited_early: true, puzzle_count: puzzleNumber - 1 });
          setDiagnosis(data.diagnosis);
          return;
        }
      }
    } catch { /* non-fatal */ }
    navigate("/home");
  };

  // ──────────────────────────────────────────────────────────────
  // Loading state
  // ──────────────────────────────────────────────────────────────
  if (loading) {
    return (
      <Layout>
        <div className="min-h-[60vh] flex flex-col items-center justify-center">
          <ChessLoader label="Choosing a few positions that will help me understand you." />
        </div>
      </Layout>
    );
  }

  // ──────────────────────────────────────────────────────────────
  // Error state
  // ──────────────────────────────────────────────────────────────
  if (error) {
    return (
      <Layout>
        <div className="min-h-[60vh] flex flex-col items-center justify-center px-6 max-w-md mx-auto text-center">
          <p className="text-sm text-foreground/85">{error}</p>
          <Button className="mt-6" onClick={() => navigate("/home")}>
            Continue to home
          </Button>
        </div>
      </Layout>
    );
  }

  // ──────────────────────────────────────────────────────────────
  // Diagnosis screen (after all puzzles)
  // ──────────────────────────────────────────────────────────────
  if (diagnosis) {
    const { per_concept, headline_gap, summary, rating_estimate, next } = diagnosis;
    const hasReadout = Object.keys(per_concept || {}).length > 0;

    // Sort by level: Solid > Developing > Missing
    const levelOrder = { solid: 0, developing: 1, question: 2, missing: 3 };
    const sortedConcepts = Object.entries(per_concept || {})
      .sort((a, b) => levelOrder[a[1].level] - levelOrder[b[1].level]);

    const levelLabel = {
      solid: "This already feels familiar",
      developing: "This is taking shape",
      question: "I’d like to ask this again",
      missing: "We’ll learn this together",
    };

    return (
      <Layout>
        <div className="experience-page experience-diagnostic-page cg-page max-w-3xl">
          <div className="cg-hero mb-8">
            <p className="cg-eyebrow">
              {hasReadout ? "I’ve seen enough to begin" : "Thanks for playing those through"}
            </p>
            <h1 className="cg-title">
              {hasReadout
                ? "Here’s what I understand about your chess."
                : "I need a little more before I can read your chess."}
            </h1>
            {/* A floor stop is a finished diagnostic, not a failed one. It
                says so plainly, because the alternative reading -- "it gave
                up on me" -- is the one a player arrives at unaided. */}
            {floorStop && (
              <p className="text-sm text-muted-foreground mb-3">
                I stopped early. I have what I need: we start from the
                fundamentals, and that is a normal place to start.
              </p>
            )}
            <p className="cg-lede">
              {summary ||
                (hasReadout
                  ? ""
                  : "Those positions were not enough for me to say something honest about how you play. Play a game with me and I will build it from your own moves.")}
            </p>
            {rating_estimate?.low && rating_estimate?.high && (
              <p className="text-sm text-muted-foreground mt-3">
                From what I saw, you are playing somewhere around{" "}
                <span className="text-foreground font-medium">
                  {rating_estimate.low}–{rating_estimate.high}
                </span>
                . It is a starting read, not a verdict.
              </p>
            )}
          </div>

          {/* Per-concept breakdown */}
          {hasReadout && (
          <div className="space-y-3 mb-8">
            <p className="cg-eyebrow mb-3">
              What we’ll build on
            </p>
            {sortedConcepts.map(([key, concept]) => (
              <div
                key={key}
                className="cg-panel !p-4"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex-1">
                    <div className="flex items-start justify-between gap-4">
                      <span className="text-sm font-medium text-foreground">
                        {concept.display_name || key.replace(/_/g, " ")}
                      </span>
                      <span className="text-xs text-muted-foreground text-right">
                        {levelLabel[concept.level]}
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
          )}

          {next && (
            <div className="cg-coach-card mb-8" data-testid="diagnostic-next">
              <div className="flex items-start gap-3">
                <TrendingUp className="w-5 h-5 text-amber-600 mt-0.5 flex-shrink-0" />
                <div>
                  <p className="text-[11px] uppercase tracking-[0.22em] font-semibold text-amber-700 mb-1">
                    {next.kind === "lesson" ? "Where we’ll start" : "What’s next"}
                  </p>
                  <p className="text-[13px] text-foreground leading-snug">
                    <span className="font-medium">{next.name}.</span> {next.say}
                  </p>
                </div>
              </div>
            </div>
          )}

          <div className="flex flex-col sm:flex-row gap-3">
            <Button
              variant="default"
              className="cg-primary-action sm:flex-1"
              onClick={() => {
                track(ANALYTICS_EVENTS.DIAGNOSTIC_TRAINING_STARTED, { headline_gap: headline_gap || null });
                if (next?.practice_href) navigate(next.practice_href);
                else if (!hasReadout) navigate("/play-with-coach");
                else navigate("/training");
              }}
              data-testid="diagnostic-start-training"
            >
              {hasReadout ? "Start with your coach" : "Play a game with me"}
              <ArrowRight className="w-4 h-4 ml-1.5" />
            </Button>
            <Button
              variant="outline"
              className="sm:flex-1"
              onClick={() => navigate("/home")}
              data-testid="diagnostic-continue-home"
            >
              Take me home
            </Button>
          </div>
        </div>
      </Layout>
    );
  }

  // ──────────────────────────────────────────────────────────────
  // Puzzle screen (during diagnostic)
  // ──────────────────────────────────────────────────────────────
  if (!puzzle) {
    return (
      <Layout>
        <div className="min-h-[60vh] flex items-center justify-center">
          <ChessLoader />
        </div>
      </Layout>
    );
  }

  // Whose move it is, taken from the position itself. The server states it,
  // but the board must never be able to contradict the board: a missing field
  // used to render "Black to move" over a White position, on every puzzle the
  // legacy path served.
  const sideToMove = (() => {
    try {
      return new Chess(puzzle.fen).turn() === "w" ? "white" : "black";
    } catch {
      return puzzle.side_to_move || null;
    }
  })();
  // Show the board from the side the player is being asked to move.
  const orientation =
    (puzzle.user_color || sideToMove || "white") === "black" ? "black" : "white";

  return (
    <Layout>
      <div className="experience-page experience-diagnostic-page cg-page cg-page--wide">
        {/* Header */}
        <div className="flex items-baseline justify-between mb-5">
          <div>
            <p className="cg-eyebrow !mb-1">
              {puzzle?.concept_label || "Let me watch how you think"}
            </p>
            <h1 className="text-xl font-serif font-medium text-foreground mt-0.5">
              {puzzle?.question || "What would you play here?"}
            </h1>
            {puzzle?.multi_move && puzzle?.total_steps > 1 && (
              <p className="text-[12px] text-muted-foreground mt-1">
                Move {puzzle.step} of {puzzle.total_steps}
              </p>
            )}
          </div>
          <button
            onClick={() => {
              track(ANALYTICS_EVENTS.DIAGNOSTIC_EXIT_INTENT_SHOWN, { puzzle_number: puzzleNumber });
              setShowExitConfirm(true);
            }}
            className="text-xs text-muted-foreground hover:text-foreground transition-colors"
            data-testid="diagnostic-skip-btn"
          >
            Finish early
          </button>
        </div>

        {/* Board + side info */}
        <div className="flex flex-col lg:flex-row gap-6">
          <div className="flex-1">
            {/* Keyed on the puzzle so a new position fades in rather than
                the pieces silently rearranging under the cursor. */}
            <motion.div
              key={puzzle.puzzle_id || puzzleNumber}
              initial={{ opacity: 0, scale: 0.985 }}
              animate={{ opacity: 1, scale: 1 }}
              transition={{ duration: 0.3, ease: "easeOut" }}
              className="w-full max-w-[560px] aspect-square mx-auto relative">
              <LichessBoard
                ref={boardRef}
                fen={playedFen || puzzle.fen}
                lastMove={playedSquares}
                orientation={orientation}
                interactive={!verdict && !submitting}
                viewOnly={!!verdict || submitting}
                onMove={handleMove}
              />

              {/* The answer lands where the eyes already are. The sidebar
                  card still carries the reasoning; this is only the yes/no,
                  so it reads before the sentence is read. */}
              <AnimatePresence>
                {verdict && (
                  <motion.div
                    key={`verdict-${puzzleNumber}`}
                    className="absolute inset-0 z-20 flex items-center justify-center pointer-events-none"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0, transition: { duration: 0.18 } }}
                  >
                    <motion.div
                      className={`flex items-center gap-2.5 rounded-full px-5 py-3 shadow-lg backdrop-blur-sm border ${
                        verdict.verdict === "UNDERSTOOD"
                          ? "bg-emerald-500/95 border-emerald-300 text-white"
                          : verdict.verdict !== "MISSING"
                            ? "bg-amber-500/95 border-amber-300 text-white"
                            : "bg-rose-500/95 border-rose-300 text-white"
                      }`}
                      initial={{ scale: 0.6, opacity: 0, y: 8 }}
                      animate={{ scale: 1, opacity: 1, y: 0 }}
                      transition={{ type: "spring", stiffness: 420, damping: 24 }}
                    >
                      {verdict.verdict === "UNDERSTOOD" ? (
                        <CheckCircle2 className="w-6 h-6" />
                      ) : (
                        <AlertCircle className="w-6 h-6" />
                      )}
                      <span className="text-[15px] font-semibold tracking-tight">
                        {verdict.verdict === "UNDERSTOOD"
                          ? "Correct"
                          : verdict.verdict === "PARTIAL"
                            ? "Partly"
                            : verdict.verdict === "UNGRADED"
                              ? "Let’s move on"
                              : "Not this one"}
                      </span>
                    </motion.div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          </div>

          <div className="lg:w-72">
            {verdict ? (
              <motion.div
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.25, delay: 0.12 }}
                className={`rounded-lg border p-4 ${
                  verdict.verdict === "UNDERSTOOD"
                    ? "border-emerald-500/40 bg-emerald-500/5"
                    : verdict.verdict !== "MISSING"
                      ? "border-amber-500/40 bg-amber-500/5"
                      : "border-rose-500/40 bg-rose-500/5"
                }`}
              >
                <div className="flex items-center gap-2 mb-2">
                  {verdict.verdict === "UNDERSTOOD" ? (
                    <CheckCircle2 className="w-5 h-5 text-emerald-500 flex-shrink-0" />
                  ) : verdict.verdict !== "MISSING" ? (
                    <AlertCircle className="w-5 h-5 text-amber-500 flex-shrink-0" />
                  ) : (
                    <AlertCircle className="w-5 h-5 text-rose-500 flex-shrink-0" />
                  )}
                  <span
                    className={`text-sm font-semibold ${
                      verdict.verdict === "UNDERSTOOD"
                        ? "text-emerald-600"
                        : verdict.verdict !== "MISSING"
                          ? "text-amber-600"
                          : "text-rose-600"
                    }`}
                  >
                    {verdict.verdict === "UNDERSTOOD"
                      ? "Yes—that idea works"
                      : verdict.verdict === "PARTIAL"
                        ? "You found part of it"
                        : verdict.verdict === "UNGRADED"
                          ? "I’m not sure about that one"
                          : "Let’s look once more"}
                  </span>
                </div>
                <p className="text-[13px] text-foreground leading-snug">
                  {verdict.explanation}
                </p>
                {/* The reveal is 2.4s. Reading speed is not uniform, so it
                    can be ended early rather than sat through. */}
                <button
                  type="button"
                  onClick={applyPending}
                  className="mt-3 inline-flex items-center gap-1.5 text-[12px] font-medium text-muted-foreground hover:text-foreground transition-colors"
                >
                  Next
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </motion.div>
            ) : (
              <div className="rounded-lg border border-border p-4 bg-card">
                <p className="text-[10.5px] uppercase tracking-[0.22em] font-semibold text-muted-foreground mb-2">
                  Take your time
                </p>
                <p className="text-sm text-foreground/85">
                  {sideToMove === "black" ? "Black" : "White"} to move.
                </p>
                <p className="text-xs text-muted-foreground mt-3 leading-relaxed">
                  Pick the move you would really play. There is no timer. I’m listening for how you understand the position, not how quickly you answer.
                </p>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Exit-intent confirmation — explains the cost of stopping early
          instead of silently discarding the rest of the read. No
          gamification/guilt language, just what actually happens. */}
      {showExitConfirm && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center px-4">
          <div className="w-full max-w-sm rounded-lg border border-border bg-card p-5 shadow-xl">
            <h2 className="text-[15px] font-serif font-medium text-foreground mb-2">
              Finish the diagnostic?
            </h2>
            <p className="text-[13px] text-muted-foreground leading-relaxed mb-4">
              I can already begin a plan from what you’ve shown me. A few more positions will help me distinguish an unfamiliar idea from a simple oversight.
            </p>
            <div className="flex gap-2">
              <Button
                variant="default"
                className="flex-1"
                onClick={() => setShowExitConfirm(false)}
                data-testid="diagnostic-exit-cancel"
              >
                Show me another position
              </Button>
              <Button
                variant="outline"
                className="flex-1"
                onClick={handleExit}
                data-testid="diagnostic-exit-confirm"
              >
                Exit anyway
              </Button>
            </div>
          </div>
        </div>
      )}
    </Layout>
  );
};

export default DiagnosticPuzzles;
