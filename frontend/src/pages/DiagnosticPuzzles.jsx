/**
 * DiagnosticPuzzles.jsx — Diagnostic V2: consequence-based grading.
 *
 * 25-puzzle diagnostic that measures chess understanding, not engine-move compliance.
 * Grading: consequence-based (UNDERSTOOD/PARTIAL/MISSING based on move outcome).
 * UI: the first lesson's look (/welcome, components/firstLesson/Stage): the
 * question, the board, the coach's one-line reply after every answer, and the
 * student moves on when ready. After a miss the board shows their move in grey
 * and the right move in green; both the move and the line come from the
 * server (frozen engine grades and board facts), never from an LLM.
 *
 * Spec: docs/diagnostic_v2_scope.md
 */

import { useState, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { Chess } from "chess.js";
import { API } from "@/App";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import LichessBoard from "@/components/LichessBoard";
import Stage from "@/components/firstLesson/Stage";

const pair = (uci) => (uci && uci.length >= 4 ? [uci.slice(0, 2), uci.slice(2, 4)] : null);

/** The right move's squares: the server's UCI, or its SAN read on the board. */
function rightSquares(fen, uci, san) {
  if (pair(uci)) return pair(uci);
  if (!san) return null;
  try {
    const m = new Chess(fen).move(san);
    return m ? [m.from, m.to] : null;
  } catch {
    return null;
  }
}

const HEAD = {
  UNDERSTOOD: "That’s it.",
  PARTIAL: "You found part of it.",
  UNGRADED: "I’m not sure about that one.",
  MISSING: "Not quite. Here’s the move.",
};

const DiagnosticPuzzles = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  // Nothing went wrong: there are just no positions at this level yet.
  const [notice, setNotice] = useState(null);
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
  const [verdict, setVerdict] = useState(null); // {verdict, why, mine, right}
  const [diagnosis, setDiagnosis] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [conceptProgress, setConceptProgress] = useState({}); // per-concept verdicts
  // Which idea of how many (v2 only); null when the server does not say.
  const [ideas, setIdeas] = useState(null);
  // When this position appeared, so the answer is saved with how long it took.
  const shownAtRef = useRef(Date.now());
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
          setNotice(data.message || "There are no positions at your level yet.");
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
          if (data.concepts_total) setIdeas({ number: data.concept_number || 1, total: data.concepts_total });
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
      if (pending.data.concepts_total) {
        setIdeas({ number: pending.data.concept_number || 1, total: pending.data.concepts_total });
      }
    }
    setVerdict(null);
    setPlayedFen(null);
    setPlayedSquares(null);
    setSubmitting(false);
  };

  useEffect(() => () => {
    if (advanceTimerRef.current) clearTimeout(advanceTimerRef.current);
  }, []);
  useEffect(() => { shownAtRef.current = Date.now(); }, [puzzle]);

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
          elapsed_s: Math.round((Date.now() - shownAtRef.current) / 100) / 10,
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
        // The line under the move: only what a check proved on this board
        // (server: proved_reason). Nothing proved, nothing said.
        why: data.why_right || null,
        // Drawn on the board when they differ: theirs in grey, the engine's
        // in green. A different good move is welcomed and shown the same way.
        mine: [played.from, played.to],
        right: rightSquares(puzzle.fen, data.best_move_uci, data.best_move_san),
      });

      // Update concept progress
      if (data.concept_progress) {
        setConceptProgress(data.concept_progress);
      }

      if (data.status === "complete") {
        track(ANALYTICS_EVENTS.DIAGNOSTIC_COMPLETED, { exited_early: false, puzzle_count: puzzleNumber });
        // Hold the verdict until they have read it, then the diagnosis.
        pendingNextRef.current = { type: "complete", data };
        setSubmitting(false);
        return;
      }

      // The next position comes when they ask for it: reading speed is not
      // uniform, and a reply that disappears on a timer is not a reply.
      pendingNextRef.current = { type: "next", data };
      setSubmitting(false);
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

  const finishEarly = () => {
    track(ANALYTICS_EVENTS.DIAGNOSTIC_EXIT_INTENT_SHOWN, { puzzle_number: puzzleNumber });
    setShowExitConfirm(true);
  };

  // ──────────────────────────────────────────────────────────────
  // Loading, error and "between positions" states
  // ──────────────────────────────────────────────────────────────
  if (notice) {
    return (
      <Stage key="diag-notice" title="Let’s start from your games instead." lead={notice} testId="diagnostic-notice">
        <div className="fl-actions">
          <button type="button" className="fl-btn" onClick={() => navigate("/home")}>
            Continue to home
          </button>
        </div>
      </Stage>
    );
  }

  if (loading || (!error && !diagnosis && !puzzle)) {
    return (
      <Stage key="diag-loading" title="Choosing a few positions for you." testId="diagnostic-loading">
        <p className="fl-note">This takes a moment.</p>
      </Stage>
    );
  }

  if (error) {
    return (
      <Stage key="diag-error" title="Something went wrong on my side." lead={error} testId="diagnostic-error">
        <div className="fl-actions">
          <button type="button" className="fl-btn" onClick={() => navigate("/home")}>
            Continue to home
          </button>
        </div>
      </Stage>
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
      <Stage
        key="diag-result"
        eyebrow={hasReadout ? "I’ve seen enough to begin" : "Thanks for playing those through"}
        title={hasReadout
          ? "Here’s what I understand about your chess."
          : "I need a little more before I can read your chess."}
        testId="diagnostic-result"
      >
        {/* A floor stop is a finished diagnostic, not a failed one. It says
            so plainly, because the alternative reading -- "it gave up on
            me" -- is the one a player arrives at unaided. */}
        {floorStop && (
          <p className="fl-note">
            I stopped early. I have what I need: we start from the
            fundamentals, and that is a normal place to start.
          </p>
        )}
        <p className="fl-lead">
          {summary ||
            (hasReadout
              ? ""
              : "Those positions were not enough for me to say something honest about how you play. Play a game with me and I will build it from your own moves.")}
        </p>
        {rating_estimate?.low && rating_estimate?.high && (
          <p className="fl-note">
            From what I saw, you are playing somewhere around{" "}
            {rating_estimate.low}–{rating_estimate.high}. It is a starting read, not a verdict.
          </p>
        )}

        {hasReadout && (
          <ul className="fl-ideas" aria-label="What we’ll build on">
            {sortedConcepts.map(([key, concept]) => (
              <li key={key}>
                <span>{concept.display_name || key.replace(/_/g, " ")}</span>
                <span className="fl-ideas-level">{levelLabel[concept.level]}</span>
              </li>
            ))}
          </ul>
        )}

        {next && (
          <div className="fl-goal" data-testid="diagnostic-next">
            <p className="fl-note fl-eyebrow">
              {next.kind === "lesson" ? "Where we’ll start" : "What’s next"}
            </p>
            <p><strong>{next.name}.</strong> {next.say}</p>
          </div>
        )}

        <div className="fl-actions">
          <button
            type="button"
            className="fl-btn"
            onClick={() => {
              track(ANALYTICS_EVENTS.DIAGNOSTIC_TRAINING_STARTED, { headline_gap: headline_gap || null });
              if (next?.practice_href) navigate(next.practice_href);
              else if (!hasReadout) navigate("/play-with-coach");
              else navigate("/training");
            }}
            data-testid="diagnostic-start-training"
          >
            {hasReadout ? "Start with your coach" : "Play a game with me"}
          </button>
          <button
            type="button"
            className="fl-btn fl-btn-ghost"
            onClick={() => navigate("/home")}
            data-testid="diagnostic-continue-home"
          >
            Take me home
          </button>
        </div>
      </Stage>
    );
  }

  // ──────────────────────────────────────────────────────────────
  // Puzzle screen (during diagnostic)
  // ──────────────────────────────────────────────────────────────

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

  // After an answer the board goes back to the position asked, with their
  // move in grey and the right one in green, so the two can be compared.
  const arrows = [];
  if (verdict) {
    const same = verdict.right && verdict.mine
      && verdict.right[0] === verdict.mine[0] && verdict.right[1] === verdict.mine[1];
    if (verdict.right && !same) {
      if (verdict.mine) arrows.push([verdict.mine[0], verdict.mine[1], "palegrey"]);
      arrows.push([verdict.right[0], verdict.right[1], "green"]);
    }
  }
  let head = null;
  if (verdict) {
    head = HEAD[verdict.verdict] || HEAD.UNGRADED;
    if (verdict.verdict === "UNDERSTOOD" && arrows.length) head = "That works too.";
    // Never promise a move the board does not show.
    if (verdict.verdict === "MISSING" && !arrows.length) head = "Not quite.";
  }

  const board = (
    <div className="fl-board">
      <LichessBoard
        key={`${puzzle.puzzle_id || puzzleNumber}-${verdict ? "after" : "before"}`}
        ref={boardRef}
        fen={verdict && arrows.length ? puzzle.fen : (playedFen || puzzle.fen)}
        lastMove={verdict && arrows.length ? null : playedSquares}
        orientation={orientation}
        interactive={!verdict && !submitting}
        viewOnly={!!verdict || submitting}
        onMove={handleMove}
        arrows={arrows}
        vividArrows
        disableArrows={arrows.length === 0}
        showCoordinates={false}
        edgeCoordinates
      />
    </div>
  );

  const youPlay = `You’re playing ${orientation === "black" ? "Black" : "White"}.`;

  return (
    <>
      <Stage
        key={`diag-${puzzle.puzzle_id || puzzleNumber}`}
        eyebrow={puzzle.concept_label || "Let me watch how you think"}
        title={puzzle.question || "What would you play here?"}
        lead={`${youPlay} Make your move on the board.`}
        aside={board}
        testId="diagnostic-position"
        onSkip={finishEarly}
        skipLabel="Finish for now"
        skipTestId="diagnostic-skip-btn"
      >
        {puzzle.multi_move && puzzle.total_steps > 1 && !verdict && (
          <p className="fl-note">Move {puzzle.step} of {puzzle.total_steps}</p>
        )}
        <div aria-live="polite">
          {verdict && (
            <div className="fl-said" data-testid="diagnostic-reply" key={`said-${puzzleNumber}`}>
              <p className="fl-said-head">{head}</p>
              {verdict.why && <p data-testid="diagnostic-why">{verdict.why}</p>}
            </div>
          )}
        </div>
        {verdict && (
          <div className="fl-actions">
            <button type="button" className="fl-btn" onClick={applyPending} data-testid="diagnostic-next-btn">
              {pendingNextRef.current?.type === "complete" ? "See what I found" : "Next position"}
            </button>
          </div>
        )}
        <p className="fl-count">
          {ideas && <span data-testid="diagnostic-progress">Idea {ideas.number} of {ideas.total}</span>}
          {!verdict && <span>No timer. Play the move you would really play.</span>}
        </p>
      </Stage>

      {/* Exit-intent confirmation: what actually happens, no guilt. */}
      {showExitConfirm && (
        <div className="fl fl-dialog-back" role="dialog" aria-modal="true" aria-labelledby="diag-exit-h">
          <div className="fl-dialog">
            <h2 className="fl-h" id="diag-exit-h"><span>Finish for now?</span></h2>
            <p className="fl-note">
              I can already begin a plan from what you’ve shown me. A few more positions will help me tell an unfamiliar idea from a simple oversight.
            </p>
            <div className="fl-actions">
              <button
                type="button"
                className="fl-btn"
                onClick={() => setShowExitConfirm(false)}
                data-testid="diagnostic-exit-cancel"
              >
                Show me another position
              </button>
              <button
                type="button"
                className="fl-btn fl-btn-ghost"
                onClick={handleExit}
                data-testid="diagnostic-exit-confirm"
              >
                Finish now
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
};

export default DiagnosticPuzzles;
