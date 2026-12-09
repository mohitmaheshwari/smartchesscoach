/**
 * The large teaching board on /openings.
 *
 * It plays the story once when it scrolls into view: the student's own game up
 * to the position, the move they chose, the stronger move. Each stage can be
 * replayed on its own, and "Pawn shape" lifts the pieces off the board so only
 * the pawns and kings are left. With reduced motion nothing plays by itself:
 * the board rests on the teaching position and the stages step instead.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Pause, RotateCcw } from "lucide-react";
import LichessBoard from "@/components/LichessBoard";
import { pawnShape } from "@/components/openings/pawnShape";

const NONE = [];
const STEP_MS = { line: 800, played: 2100, better: 2100, middlegame: 2400 };
const READ_MS = 2400; // a line frame that carries its own sentence

export default function SessionBoard({ story, orientation, reduce }) {
  const { frames, stages } = story;
  const rootRef = useRef(null);
  const startedRef = useRef(false);
  const [index, setIndex] = useState(0);
  // Where the running playback stops; null when nothing is playing.
  const [until, setUntil] = useState(null);
  const [pawns, setPawns] = useState(false);

  const restIndex = useMemo(() => {
    const better = stages.find((s) => s.id === "better" || s.id === "find");
    return better ? better.from : Math.max(0, frames.length - 1);
  }, [frames.length, stages]);

  useEffect(() => {
    startedRef.current = false;
    setPawns(false);
    setUntil(null);
    setIndex(reduce ? restIndex : 0);
  }, [story, reduce, restIndex]);

  // Play once, when the student can actually see it.
  useEffect(() => {
    if (reduce || frames.length < 2) return undefined;
    const start = () => {
      if (startedRef.current) return;
      startedRef.current = true;
      setUntil(frames.length - 1);
    };
    if (typeof IntersectionObserver === "undefined" || !rootRef.current) {
      start();
      return undefined;
    }
    const seen = new IntersectionObserver(
      (entries) => entries.some((e) => e.isIntersecting) && start(),
      { threshold: 0.45 }
    );
    seen.observe(rootRef.current);
    return () => seen.disconnect();
  }, [frames.length, reduce, story]);

  useEffect(() => {
    if (until === null) return undefined;
    if (index >= until) {
      setUntil(null);
      return undefined;
    }
    const frame = frames[index];
    const ownSentence =
      frame?.stage === "line" && frame.caption && frames[index + 1]?.caption !== frame.caption;
    const wait = ownSentence ? READ_MS : STEP_MS[frame?.stage] || 900;
    const timer = setTimeout(() => setIndex((i) => Math.min(i + 1, until)), wait);
    return () => clearTimeout(timer);
  }, [until, index, frames]);

  const playStage = useCallback(
    (s) => {
      startedRef.current = true;
      setPawns(false);
      if (reduce) {
        // One press, one picture: the arrows first, then the move itself.
        const onStage = index >= s.from && index <= s.to;
        setUntil(null);
        setIndex(s.id === "line" ? s.to : onStage && index < s.to ? index + 1 : s.from);
        return;
      }
      setIndex(s.from);
      setUntil(s.to);
    },
    [index, reduce]
  );

  const frame = frames[index] || frames[frames.length - 1];
  const shape = useMemo(
    () => (frame ? pawnShape(frame.fen, orientation) : null),
    [frame, orientation]
  );
  if (!frame) return null;

  const showPawns = Boolean(pawns && shape);
  const playing = until !== null;
  const atEnd = index >= frames.length - 1;
  const caption = showPawns ? shape.lines.join(" ") : frame.caption;

  const chip = (active) =>
    `min-h-11 rounded-full border px-3.5 text-note font-semibold transition-colors ${
      active
        ? "border-primary bg-primary/15 text-foreground"
        : "border-border text-muted-foreground hover:border-primary/60 hover:text-foreground"
    }`;

  return (
    <div
      ref={rootRef}
      data-testid="opening-session-board"
      data-stage={showPawns ? "pawns" : frame.stage}
    >
      {/* Squares are whole pixels, so a fluid board can leave a few spare ones
          at its edge. They take the frame's colour instead of a dark strip. */}
      <div className="experience-board-stage [&_.board-stage-board]:!bg-transparent">
        <LichessBoard
          fen={showPawns ? shape.fen : frame.fen}
          orientation={orientation === "black" ? "black" : "white"}
          lastMove={showPawns ? NONE : frame.lastMove}
          arrows={showPawns ? NONE : frame.arrows}
          highlights={showPawns ? shape.marks : NONE}
          vividArrows
          viewOnly
          interactive={false}
          showDests={false}
          showCoordinates={false}
        />
      </div>

      <div className="mt-3 flex min-h-[3.5rem] items-center gap-3" aria-live="polite">
        <AnimatePresence mode="wait" initial={false}>
          <motion.p
            key={caption || "quiet"}
            initial={reduce ? false : { opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={reduce ? undefined : { opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="min-w-0 flex-1 text-body text-foreground"
            data-testid="opening-session-caption"
          >
            {caption}
          </motion.p>
        </AnimatePresence>
        {!reduce && frames.length > 1 && (
          <button
            type="button"
            className="grid h-11 w-11 shrink-0 place-items-center rounded-full border border-border text-muted-foreground transition-colors hover:text-foreground"
            aria-label={playing ? "Pause" : "Play it again"}
            onClick={() => {
              startedRef.current = true;
              setPawns(false);
              if (playing) {
                setUntil(null);
                return;
              }
              if (atEnd) setIndex(0);
              setUntil(frames.length - 1);
            }}
          >
            {playing ? <Pause className="h-4 w-4" /> : <RotateCcw className="h-4 w-4" />}
          </button>
        )}
      </div>

      <div className="mt-1 flex flex-wrap gap-2">
        {stages.map((s) => {
          const active = !showPawns && frame.stage === s.id;
          return (
            <button
              key={s.id}
              type="button"
              className={chip(active)}
              aria-pressed={active}
              onClick={() => playStage(s)}
              data-testid={`opening-stage-${s.id}`}
            >
              {s.label}
            </button>
          );
        })}
        {shape && (
          <button
            type="button"
            className={chip(showPawns)}
            aria-pressed={showPawns}
            onClick={() => {
              startedRef.current = true;
              setUntil(null);
              setPawns((v) => !v);
            }}
            data-testid="opening-stage-pawns"
          >
            Pawn shape
          </button>
        )}
      </div>
    </div>
  );
}
