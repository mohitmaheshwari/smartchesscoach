/**
 * Showing your working.
 *
 * docs/calculation_test_scope.md.
 *
 * THE BOARD DOES NOT MOVE. That is the whole exercise. If the pieces follow
 * your clicks you are looking at the position, not calculating it, and the test
 * measures nothing it was built to measure. So the board stays on the starting
 * position and the line builds up as text beside it.
 *
 * Clicking rather than typing, because the audience is 600-1500 and asking
 * someone to write "Qxd3+" from memory tests their notation, not their chess.
 * Two clicks name a move; a hidden chess.js game validates it and produces the
 * notation.
 *
 * The line has no fixed length. Mohit, 2026-10-01: "calculation can be more
 * than one step too, right?" You stop when you are ready, and how deep the
 * position runs is shown, because stopping short and going wrong are different
 * failures.
 */

import { useState, useEffect, useMemo, useCallback } from "react";
import { Link } from "react-router-dom";
import { Chess } from "chess.js";
import { API } from "@/App";
import Layout from "@/components/Layout";
import LichessBoard from "@/components/LichessBoard";
import {
  Loader2, Undo2, RotateCcw, CheckCircle2, XCircle, AlertTriangle, HelpCircle, ArrowRight,
} from "lucide-react";

// Mohit, 22 Dec: "UX sucks ... has to look polished". The page was a small
// board in a wide empty screen, a red square for a picked piece (that mark
// means "a piece was lost"), tiny text, and a number in the student's text.
// Same exercise, same checks; the layout now follows the site's own cg-*
// surfaces and type scale.

const ENDINGS = [
  { key: "winning", label: "I am better" },
  { key: "level", label: "Equal" },
  { key: "losing", label: "I am worse" },
];

// How deep the position runs, in words. The number chooses the sentence and
// never reaches the student (no numbers in anything a student reads).
export function depthWords(halfMoves) {
  const n = Number(halfMoves);
  if (!Number.isFinite(n) || n <= 0) return "";
  if (n <= 2) return "This one is short.";
  if (n <= 5) return "This one goes a few moves deep.";
  return "This one goes deep. Take your time.";
}

// The student's read of the end, against the real one, in plain words.
const THOUGHT = { winning: "you were better", level: "it was about equal", losing: "you were worse" };
const ACTUAL = { winning: "you are better", level: "it is about equal", losing: "you are worse" };
export function endWords(j) {
  if (!j || j.right !== false) return "";
  const said = THOUGHT[j.said];
  const real = ACTUAL[j.actually];
  if (!said || !real) return "";
  return `You thought ${said} at the end. In fact ${real}.`;
}

const sideName = (c) => (c === "w" ? "White" : "Black");

function SidePill({ side }) {
  const you = side === "you";
  return (
    <span
      className={`inline-flex w-14 shrink-0 justify-center rounded-full px-2 py-0.5 text-meta font-semibold ${
        you
          ? "bg-emerald-500/15 text-emerald-800 dark:text-emerald-300"
          : "bg-muted text-muted-foreground"
      }`}
    >
      {you ? "You" : "Them"}
    </span>
  );
}

function Dots({ count, at }) {
  if (count < 2) return null;
  return (
    <div className="flex items-center gap-1.5" aria-label="Positions">
      {Array.from({ length: count }).map((_, i) => (
        <span
          key={i}
          className={`h-2 rounded-full transition-all ${
            i === at ? "w-6 bg-primary" : i < at ? "w-2 bg-primary/50" : "w-2 bg-border"
          }`}
        />
      ))}
    </div>
  );
}

export default function CalculationTest() {
  const [positions, setPositions] = useState([]);
  const [index, setIndex] = useState(0);
  const [loading, setLoading] = useState(true);
  const [moves, setMoves] = useState([]);          // SAN, alternating
  const [from, setFrom] = useState(null);
  const [ending, setEnding] = useState("");
  const [result, setResult] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const position = positions[index] || null;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch(`${API}/calculation-test/positions?count=3`, {
          credentials: "include",
        });
        const data = await res.json();
        if (cancelled) return;
        setPositions(data.positions || []);
      } catch (e) {
        if (!cancelled) setError("Could not load a position.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // The hidden game. It follows the entered line so moves can be validated and
  // named, and it is never what the board shows.
  const shadow = useMemo(() => {
    if (!position?.fen) return null;
    const game = new Chess(position.fen);
    for (const san of moves) {
      try { game.move(san, { sloppy: true }); } catch { break; }
    }
    return game;
  }, [position?.fen, moves]);

  const sideToMove = useMemo(() => {
    if (!position?.fen) return null;
    const start = new Chess(position.fen).turn();
    return moves.length % 2 === 0 ? start : (start === "w" ? "b" : "w");
  }, [position?.fen, moves]);

  const startSide = useMemo(
    () => (position?.fen ? new Chess(position.fen).turn() : "w"),
    [position?.fen]
  );

  const onSquareClick = useCallback((square) => {
    if (!shadow || result) return;
    setError("");
    if (!from) { setFrom(square); return; }
    if (from === square) { setFrom(null); return; }
    try {
      const probe = new Chess(shadow.fen());
      const made = probe.move({ from, to: square, promotion: "q" });
      if (made) {
        setMoves((prev) => [...prev, made.san]);
        setFrom(null);
        return;
      }
    } catch { /* fall through */ }
    // Not a legal move from there — treat the click as a new starting square.
    setFrom(square);
  }, [from, shadow, result]);

  const submit = async () => {
    if (!position || moves.length === 0) return;
    setSubmitting(true);
    setError("");
    try {
      const res = await fetch(`${API}/calculation-test/submit`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          position_id: position.position_id,
          moves,
          verdict: ending || null,
        }),
      });
      if (!res.ok) throw new Error(String(res.status));
      setResult(await res.json());
    } catch (e) {
      setError("Could not check that line. Try again.");
    } finally {
      setSubmitting(false);
    }
  };

  const nextPosition = () => {
    setIndex((i) => i + 1);
    setMoves([]); setFrom(null); setEnding(""); setResult(null); setError("");
  };

  if (loading) {
    return (
      <Layout>
        <div className="flex justify-center py-24">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      </Layout>
    );
  }

  if (!position) {
    return (
      <Layout>
        <div className="cg-page">
          <div className="cg-panel mx-auto max-w-xl p-8 text-center">
            <h1 className="font-heading text-title">Nothing to work out yet</h1>
            {/* The server's reason is a lowercase restatement of the heading
                ("no position from your games needs working out yet"); say what
                happens next instead. */}
            <p className="mt-3 text-body text-muted-foreground">
              Play a few more games. When one of them has a moment worth
              working out, it will be here.
            </p>
            <Link to="/home" className="cg-secondary-action mt-6">Back to Home</Link>
          </div>
        </div>
      </Layout>
    );
  }

  const yourTurn = sideToMove === startSide;
  const depth = depthWords(position.needs_half_moves);

  return (
    <Layout>
      <div className="cg-page cg-page--wide">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-0">
            <p className="cg-eyebrow">See the line</p>
            <h1 className="cg-title">Work it out in your head</h1>
            <p className="cg-lede">
              From one of your games. You played{" "}
              <strong className="font-semibold text-foreground">{position.you_played}</strong>,
              {" "}but there was a better move. Show the best line: your move, their
              best answer, your next move. The pieces stay still, so keep the line
              in your head.{depth ? ` ${depth}` : ""}
            </p>
          </div>
          <Dots count={positions.length} at={index} />
        </header>

        <div className="mt-6 grid items-start gap-5 lg:mt-8 lg:grid-cols-[minmax(0,1fr)_400px] lg:gap-8">
          {/* On a phone the card around the board only cost board width
              (a 301px board on a 390px screen), so it is dropped there. */}
          <section className="cg-panel p-5 max-sm:!border-0 max-sm:!bg-transparent max-sm:!p-0 max-sm:!shadow-none">
            {/* The step prompt sits above the board, not under it: under it,
                a 1440x900 screen pushed it below the fold. */}
            <div className="mb-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
              {!result ? (
                <div className="flex min-w-0 items-center gap-3" data-testid="line-hint">
                  <SidePill side={yourTurn ? "you" : "them"} />
                  <p className="text-body font-semibold">
                    {from
                      ? "Now tap the square it goes to."
                      : yourTurn
                        ? "Your move. Tap the piece you move."
                        : "Their best answer. Tap the piece they move."}
                  </p>
                </div>
              ) : <span />}
              <span className="inline-flex items-center gap-2 text-note text-muted-foreground">
                <span
                  className={`h-3 w-3 rounded-full ring-1 ring-border ${
                    startSide === "w" ? "bg-white" : "bg-neutral-900"
                  }`}
                />
                You play {sideName(startSide)}
              </span>
            </div>
            {/* The site's board frame (walnut in light). Chessground draws the
                board a few pixels short of its box, and the box's own dark
                fill showed as a black strip on two edges; clear it so the gap
                is the frame. */}
            <div className="experience-board-stage mx-auto w-full lg:max-w-[min(100%,calc(100vh-370px))] [&_.board-stage-board]:!bg-transparent">
              <LichessBoard
                fen={position.fen}
                orientation={startSide === "w" ? "white" : "black"}
                selectionOnly
                showCoordinates={false}
                edgeCoordinates
                onSquareClick={onSquareClick}
                highlights={from ? [{ square: from, kind: "picked" }] : []}
              />
            </div>
          </section>

          <aside className="space-y-5 lg:sticky lg:top-6">
            {!result && (
              <div className="cg-panel p-5 sm:p-6">
                <h2 className="font-heading text-lead font-semibold">Your line</h2>

                {moves.length === 0 ? (
                  <div className="mt-4 rounded-card border border-dashed border-border px-4 py-6 text-center">
                    <p className="text-body text-muted-foreground">Nothing yet.</p>
                    <p className="mt-1 text-note text-muted-foreground">
                      Tap a piece on the board to start.
                    </p>
                  </div>
                ) : (
                  <ol className="mt-4 divide-y divide-border/60 rounded-card border border-border" data-testid="line">
                    {moves.map((san, i) => (
                      <li key={`${san}-${i}`} className="flex items-center gap-3 px-4 py-2.5">
                        <SidePill side={i % 2 === 0 ? "you" : "them"} />
                        <span className="font-mono text-body font-semibold">{san}</span>
                      </li>
                    ))}
                  </ol>
                )}
                {moves.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1">
                      <button
                        type="button"
                        className="inline-flex min-h-[40px] items-center gap-1.5 rounded-control px-3 text-note font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
                        onClick={() => { setMoves((m) => m.slice(0, -1)); setFrom(null); }}
                      >
                        <Undo2 className="h-4 w-4" /> Take back
                      </button>
                      <button
                        type="button"
                        className="inline-flex min-h-[40px] items-center gap-1.5 rounded-control px-3 text-note font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
                        onClick={() => { setMoves([]); setFrom(null); }}
                      >
                        <RotateCcw className="h-4 w-4" /> Start again
                      </button>
                    </div>
                  )}

                <div className="mt-6 border-t border-border/60 pt-5">
                  <h3 className="text-note font-semibold">Where your line stops, who is better?</h3>
                  <div className="mt-3 grid grid-cols-3 gap-2">
                    {ENDINGS.map((e) => (
                      <button
                        key={e.key}
                        type="button"
                        aria-pressed={ending === e.key}
                        onClick={() => setEnding(ending === e.key ? "" : e.key)}
                        className={`min-h-[44px] rounded-control border px-2 text-note font-medium transition-colors ${
                          ending === e.key
                            ? "border-primary bg-primary text-primary-foreground"
                            : "border-border bg-card hover:bg-muted"
                        }`}
                      >
                        {e.label}
                      </button>
                    ))}
                  </div>
                </div>

                <button
                  type="button"
                  className="cg-primary-action mt-6 w-full disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:translate-y-0"
                  disabled={moves.length === 0 || submitting}
                  onClick={submit}
                >
                  {submitting ? (
                    <><Loader2 className="h-4 w-4 animate-spin" /> Checking</>
                  ) : "Check my line"}
                </button>
                {moves.length === 0 && (
                  <p className="mt-2 text-center text-note text-muted-foreground">
                    Add a move first.
                  </p>
                )}
                {error && <p className="mt-3 text-note text-destructive">{error}</p>}
              </div>
            )}

            {result && <Verdict result={result} onNext={nextPosition}
                                hasNext={index + 1 < positions.length} />}
          </aside>
        </div>
      </div>
    </Layout>
  );
}

/* The good moves of one half-move, in words: "Qxa2 works here" or "Qxa2 or
   Rf8 work here". Every move the engine scores inside the test's slack is
   listed, not only its first choice (Step 8A: G-S09-18 named Rf8 "the move"
   when Qxa2 was better). */
export function betterWords(p) {
  const good = (p.good_moves || []).filter((m) => m && m !== p.move);
  if (good.length === 0) return p.best && p.best !== p.move ? `${p.best} was better` : null;
  const list = good.length === 1 ? good[0] : `${good.slice(0, -1).join(", ")} or ${good[good.length - 1]}`;
  if (p.by === "opponent") return `they had ${list}, which is stronger`;
  if (p.already_lost) return `${list} ${good.length === 1 ? "holds on" : "hold on"} better`;
  return `${list} ${good.length === 1 ? "works" : "work"} here`;
}

export function summaryWords(result, broke) {
  const lost = result.lost_before_you_moved === true;
  if (result.not_checked) {
    return "I could not check every move of this line, so I am not giving a verdict on it.";
  }
  if (broke && broke.ply === 1) {
    // "Your line holds up until that move" is nonsense when the FIRST move is
    // the wrong one -- nothing held up.
    return lost
      ? "This position was already lost before you moved. That first move makes it harder to hold on."
      : "That first move does not work here.";
  }
  if (broke) return "Your line holds up to that point, then it goes wrong.";
  if (result.stopped_early) {
    return "Everything you gave was right. There was more to see past where you stopped.";
  }
  return lost
    ? "That is a good line. The position was already lost, and this holds on as well as anything."
    : "That is the line.";
}

function Verdict({ result, onNext, hasNext }) {
  const plies = result.plies || [];
  const broke = plies.find((p) => p.verdict && p.verdict !== "sound" && p.verdict !== "could_not_check");
  const works = result.sound_continuation || [];
  const tone = result.not_checked ? "unknown" : broke ? "wrong" : result.stopped_early ? "short" : "right";
  const Icon = { unknown: HelpCircle, wrong: XCircle, short: AlertTriangle, right: CheckCircle2 }[tone];
  const iconColour = {
    unknown: "text-muted-foreground",
    wrong: "text-rose-600 dark:text-rose-400",
    short: "text-amber-600 dark:text-amber-400",
    right: "text-emerald-600 dark:text-emerald-400",
  }[tone];
  return (
    <div className="cg-panel p-5 sm:p-6" data-testid="verdict">
      <div className="flex items-start gap-3">
        <Icon className={`mt-0.5 h-6 w-6 shrink-0 ${iconColour}`} />
        <div className="min-w-0">
          <p className="cg-eyebrow">How your line held up</p>
          <p className="mt-1.5 font-heading text-lead font-semibold">{summaryWords(result, broke)}</p>
        </div>
      </div>

      <ol className="mt-5 divide-y divide-border/60 rounded-card border border-border">
        {plies.map((p) => {
          const checked = p.verdict !== "could_not_check";
          const sound = p.verdict === "sound";
          const better = checked && !sound ? betterWords(p) : null;
          return (
            <li key={p.ply} className="flex items-start gap-3 px-4 py-2.5">
              <SidePill side={p.by === "you" ? "you" : "them"} />
              <div className="min-w-0 flex-1">
                <span className={`font-mono text-body font-semibold ${sound || !checked ? "" : "text-rose-700 dark:text-rose-400"}`}>
                  {p.move}
                </span>
                {!checked && (
                  <p className="text-note text-muted-foreground">I could not check this move</p>
                )}
                {/* Capital only for "they": a move name keeps its case, and
                    a pawn move "g5" must never read "G5". */}
                {better && <p className="text-note text-muted-foreground">
                  {better.replace(/^they /, "They ")}
                </p>}
              </div>
              {checked && (sound
                ? <CheckCircle2 className="mt-1 h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                : <XCircle className="mt-1 h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />)}
            </li>
          );
        })}
      </ol>

      {works.length > 0 && (
        <div className="mt-4 rounded-card bg-emerald-500/[0.07] px-4 py-3">
          <p className="cg-eyebrow">
            {plies.some((p) => (p.good_moves || []).length > 1) ? "One line that works" : "What works instead"}
          </p>
          <p className="mt-1.5 font-mono text-body font-semibold">{works.join("  ")}</p>
        </div>
      )}
      {result.judged_the_end && result.judged_the_end.right === false && (
        <p className="mt-4 text-note text-muted-foreground">
          {endWords(result.judged_the_end)}
        </p>
      )}
      {hasNext ? (
        <button type="button" className="cg-primary-action mt-6 w-full" onClick={onNext}>
          Next position <ArrowRight className="h-4 w-4" />
        </button>
      ) : (
        <Link to="/home" className="cg-secondary-action mt-6 w-full">
          Back to Home
        </Link>
      )}
    </div>
  );
}
