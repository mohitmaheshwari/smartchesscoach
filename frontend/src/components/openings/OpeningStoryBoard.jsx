/**
 * OpeningStoryBoard — the teaching board for the openings page (T1 §10).
 *
 * One board, four jobs, all of them chess rather than decoration:
 *
 *   1. Piece development. Given the moves that lead to the position
 *      (`lineSan`), it plays them from the starting array, one move at a
 *      time, so the student watches the opening appear instead of being
 *      handed a diagram. Driven by LichessBoard's own `playVariation`
 *      handle, so the piece slide is the product's locked 200ms slide.
 *   2. The arrows arrive after the line, never during it. An arrow drawn
 *      over moving pieces reads as part of the line; drawn after the last
 *      move it reads as the decision. `played` first, then `better`.
 *   3. The pawn structure, on request: the skeleton both sides just built,
 *      ringed once the line has finished.
 *   4. Legal alternatives: after the line, the student can push any legal
 *      move and walk it back. The board never says whether it was good —
 *      only the lesson has the engine's answer, and `answerHidden` positions
 *      are exactly the ones where the page must not give it away.
 *
 * Reduced motion gets the finished position, the arrows and the structure
 * with no playback at all — the whole point still arrives, just at once.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Chess } from "chess.js";
import { RotateCcw } from "lucide-react";

import LichessBoard from "@/components/LichessBoard";
import { useInView } from "@/components/pricing/useReveal";

const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

/** One development move. Slow enough to follow, short enough to sit through. */
const STEP_MS = 620;
/** The gap between the move they played and the move that was there. */
const ARROW_GAP_MS = 260;

/* The API names what an arrow MEANS; LichessBoard names colours. A hex here
   would silently fall through to blue -- see chessgroundShapeFor. */
const ARROW_TOKEN = { played: "darkred", better: "green", reply: "palegrey" };

const SIZES = {
  lg: "max-w-[480px]",
  md: "max-w-[380px]",
  sm: "max-w-[168px]",
};

/* A pawn still on its own second rank says nothing. The pawns that have
   MOVED are the structure -- the squares both sides committed to. Ringing
   all sixteen was measles; ringing the moved ones is the demonstration. */
const HOME_RANK = { w: "2", b: "7" };

/** The pawns that have left home, by side, read off the FEN itself. */
function movedPawns(fen) {
  const rows = String(fen || "").split(" ")[0].split("/");
  if (rows.length !== 8) return { w: [], b: [] };
  const out = { w: [], b: [] };
  rows.forEach((row, r) => {
    let file = 0;
    for (const ch of row) {
      if (/\d/.test(ch)) { file += Number(ch); continue; }
      if (ch === "P" || ch === "p") {
        const side = ch === "P" ? "w" : "b";
        const rank = String(8 - r);
        const square = "abcdefgh"[file] + rank;
        if (rank !== HOME_RANK[side]) out[side].push(square);
      }
      file += 1;
    }
  });
  return out;
}

/** Does the line actually arrive at the position? If not, do not animate it. */
function lineReaches(lineSan, fen) {
  if (!Array.isArray(lineSan) || !lineSan.length || !fen) return false;
  try {
    const game = new Chess();
    for (const san of lineSan) game.move(san);
    return game.fen().split(" ").slice(0, 4).join(" ") === String(fen).split(" ").slice(0, 4).join(" ");
  } catch {
    return false;
  }
}

export default function OpeningStoryBoard({
  fen,
  orientation = "white",
  lineSan = [],
  arrows = [],
  size = "md",
  /** Ring the pawn skeleton once the line has played. */
  showPawns = false,
  /** Let the student push legal moves once the line has played. */
  explorable = false,
  /** Shown under the board while the line plays. */
  moveLabel = true,
  /** Told when the student starts, and stops, pushing their own moves. */
  onExploreChange,
  /** Shown with the arrows, never before them: [{kind, label}]. */
  legend = [],
  /** One line under the legend, e.g. that the answer is deliberately absent. */
  legendNote = null,
  stepMs = STEP_MS,
  className = "",
}) {
  const boardRef = useRef(null);
  const wrapRef = useRef(null);
  const seen = useInView(wrapRef);
  const reduce = useReducedMotion();

  const playable = useMemo(() => lineReaches(lineSan, fen), [lineSan, fen]);
  const animates = playable && !reduce;

  const [step, setStep] = useState(animates ? -1 : lineSan.length);
  const [settled, setSettled] = useState(!animates);
  const [shown, setShown] = useState([]);
  const [trail, setTrail] = useState([]);

  /* The line, move by move. Cancelled when the board scrolls away mid-play
     so a student who scrolls back does not meet a half-built opening. */
  useEffect(() => {
    if (!animates || !seen) return undefined;
    const board = boardRef.current;
    if (!board || typeof board.playVariation !== "function") {
      setSettled(true);
      return undefined;
    }
    board.playVariation(START_FEN, lineSan, {
      stepDelayMs: stepMs,
      onStep: (i) => setStep(i),
      onComplete: () => { setStep(lineSan.length); setSettled(true); },
    });
    return () => board.cancelVariation?.();
  }, [animates, seen, lineSan, stepMs]);

  /* Arrows, after the line and one at a time. */
  useEffect(() => {
    if (!settled) { setShown([]); return undefined; }
    if (reduce) { setShown(arrows); return undefined; }
    setShown([]);
    const timers = arrows.map((a, i) =>
      setTimeout(() => setShown((prev) => [...prev, a]), 140 + i * ARROW_GAP_MS));
    return () => timers.forEach(clearTimeout);
  }, [settled, arrows, reduce]);

  const exploring = trail.length > 0;

  /* The caller labels the coach's arrows. Once the student moves a piece the
     arrows come off the board, so the label has to come off with them. */
  useEffect(() => {
    onExploreChange?.(exploring);
  }, [exploring, onExploreChange]);

  const boardArrows = useMemo(
    () => (exploring ? [] : shown.map((a) => [a.from, a.to, ARROW_TOKEN[a.kind] || "blue"])),
    [shown, exploring]
  );

  const circles = useMemo(() => {
    if (!showPawns || !settled || exploring) return [];
    const pawns = movedPawns(fen);
    const mine = orientation === "black" ? pawns.b : pawns.w;
    const theirs = orientation === "black" ? pawns.w : pawns.b;
    return [
      ...mine.map((sq) => [sq, "green"]),
      ...theirs.map((sq) => [sq, "palegrey"]),
    ];
  }, [showPawns, settled, exploring, fen, orientation]);

  const interactive = explorable && settled;

  const reset = () => {
    setTrail([]);
    boardRef.current?.setPosition?.(fen);
  };

  const played = step >= 0 ? lineSan.slice(0, step + 1) : [];

  return (
    <div ref={wrapRef} className={`w-full ${SIZES[size] || SIZES.md} ${className}`}>
      <motion.div
        initial={reduce ? false : { opacity: 0, scale: 0.985 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
        className="overflow-hidden rounded-card shadow-e2"
      >
        <LichessBoard
          ref={boardRef}
          /* While the line plays, playVariation drives the board and the prop
             stays at the start. The moment it finishes the prop becomes the
             real position: that is what re-syncs LichessBoard's own chess
             instance, so the legal moves it then offers are this position's
             and not the starting array's. */
          fen={settled || !animates ? fen : START_FEN}
          orientation={orientation}
          arrows={boardArrows}
          circles={circles}
          vividArrows
          interactive={interactive}
          viewOnly={!interactive}
          showDests={interactive}
          showCoordinates={false}
          onMove={interactive ? (m) => setTrail((prev) => [...prev, m.san]) : undefined}
        />
      </motion.div>

      {(moveLabel || explorable) && (
        <div className="mt-2 flex min-h-[1.75rem] items-center justify-between gap-2">
          <AnimatePresence mode="wait" initial={false}>
            {exploring ? (
              <motion.p
                key="trail"
                initial={reduce ? false : { opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={reduce ? undefined : { opacity: 0, y: -4 }}
                className="truncate font-mono text-meta text-foreground"
              >
                {trail.join("  ")}
              </motion.p>
            ) : (
              <motion.p
                key={`line-${step}`}
                initial={reduce ? false : { opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={reduce ? undefined : { opacity: 0, y: -4 }}
                className="truncate font-mono text-meta text-muted-foreground"
              >
                {played.length ? played.join("  ") : "\u00a0"}
              </motion.p>
            )}
          </AnimatePresence>
          {exploring && (
            <button
              type="button"
              onClick={reset}
              className="inline-flex shrink-0 items-center gap-1 rounded-control border border-border px-2 py-1 text-meta text-muted-foreground transition-colors hover:text-foreground"
            >
              <RotateCcw className="h-3 w-3" aria-hidden />
              Back to the position
            </button>
          )}
        </div>
      )}
      <AnimatePresence initial={false}>
        {shown.length > 0 && !exploring && (legend.length > 0 || legendNote) && (
          <motion.div
            key="legend"
            initial={reduce ? false : { opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={reduce ? undefined : { opacity: 0 }}
            transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
            className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-meta text-muted-foreground"
          >
            {legend
              .filter((l) => arrows.some((a) => a.kind === l.kind))
              .map((l) => (
                <span key={l.kind} className="inline-flex items-center gap-1.5">
                  <span
                    aria-hidden
                    className={`h-0.5 w-5 rounded-full ${
                      l.kind === "better" ? "bg-emerald-600" : "bg-rose-700"
                    }`}
                  />
                  {l.label}
                </span>
              ))}
            {legendNote && <span className="normal-case">{legendNote}</span>}
          </motion.div>
        )}
        {exploring && (
          <motion.p
            key="exploring-note"
            initial={reduce ? false : { opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={reduce ? undefined : { opacity: 0 }}
            className="mt-1 text-meta text-muted-foreground"
          >
            Your own move. The board follows your hand; it does not mark it.
          </motion.p>
        )}
      </AnimatePresence>

    </div>
  );
}
