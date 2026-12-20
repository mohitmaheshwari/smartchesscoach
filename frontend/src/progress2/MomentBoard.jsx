/**
 * One moment out of a game, on a board. Progress 2 only.
 *
 * Two kinds, and nothing else:
 *   - a position and the move the student played in it (`played.uci`). The
 *     board rests on the position, plays that one move, and stops.
 *   - a position with the move that has just been made highlighted
 *     (`last_move`), which is how the practice example is written.
 *
 * Nothing here decides chess. The second position is the first one with the
 * server's own move pushed onto it, and a move chess.js refuses is left out
 * rather than drawn: a board that shows a move we could not make is worse
 * than a board that shows none.
 *
 * `saidAbove` is the paragraph the board sits under. A caption that repeats a
 * sentence from it is not printed: on the page the two sat about a line
 * apart, so the coach said "You played Nxe5." twice in a row (ad, 10 Dec).
 * In the sheet there is no paragraph, so nothing is dropped there.
 */
import { useEffect, useMemo, useState } from "react";
import newReviewHref from "../lib/newReviewLink";
import { Link } from "react-router-dom";
import { Chess } from "chess.js";
import { useReducedMotion } from "framer-motion";

import LichessBoard from "@/components/LichessBoard";

const PLAY_AFTER_MS = 850;

/** [{fen, lastMove, say}] — at least one, at most two. */
function framesFor(moment) {
  const rest = {
    fen: moment?.fen,
    lastMove: Array.isArray(moment?.last_move) ? moment.last_move : null,
    say: moment?.note || "",
  };
  if (!moment?.fen) return [];
  const uci = moment?.played?.uci;
  if (typeof uci !== "string" || uci.length < 4) return [rest];
  try {
    const game = new Chess(moment.fen);
    const from = uci.slice(0, 2);
    const to = uci.slice(2, 4);
    const made = game.move({ from, to, promotion: uci[4] || "q" });
    if (!made) return [rest];
    return [rest, { fen: game.fen(), lastMove: [from, to], say: `You played ${made.san}.` }];
  } catch {
    return [rest];
  }
}

/** Whether the words under the board have just been read above it. */
function alreadyRead(saidAbove, say) {
  const flat = (text) => String(text || "").replace(/\s+/g, " ").trim();
  const sentence = flat(say);
  return !!sentence && flat(saidAbove).includes(sentence);
}

export default function MomentBoard({ moment, autoPlay = true, className = "", saidAbove = "" }) {
  const reduce = useReducedMotion();
  const frames = useMemo(() => framesFor(moment), [moment]);
  const last = frames.length - 1;
  /* With reduced motion the board starts on the move, in its first paint. It
     used to paint the position first and step to the move from an effect: a
     visible jump for exactly the readers who asked for no motion, and the one
     thing Story.caption.test.jsx waited on (it failed now and then in full
     runs with the caption missing). */
  const [at, setAt] = useState(() => (reduce && autoPlay && last > 0 ? last : 0));

  useEffect(() => {
    if (frames.length < 2) { setAt(0); return undefined; }
    if (!autoPlay) { setAt(0); return undefined; }
    if (reduce) { setAt(last); return undefined; }
    setAt(0);
    const t = setTimeout(() => setAt(last), PLAY_AFTER_MS);
    return () => clearTimeout(t);
  }, [frames, autoPlay, reduce, last]);

  if (!frames.length) return null;
  const frame = frames[Math.min(at, last)];
  const caption = alreadyRead(saidAbove, frame.say) ? "" : frame.say;

  return (
    <figure className={`mt-5 ${className}`} data-testid="progress-two-board">
      <div className="cg-talk-board w-full">
        <LichessBoard
          fen={frame.fen}
          /* The student's own side, so the moment is seen the way they saw it. */
          orientation={moment.orientation === "black" ? "black" : "white"}
          lastMove={frame.lastMove || undefined}
          showCoordinates={false}
          edgeCoordinates
          interactive={false}
          viewOnly
          showDests={false}
          sound={false}
        />
      </div>
      <figcaption className="mt-3 max-w-[34rem]">
        {caption && (
          <p className="text-note text-muted-foreground" aria-live="polite">{caption}</p>
        )}
        <div className={`flex flex-wrap items-center gap-4 ${caption ? "mt-2" : ""}`}>
          {frames.length > 1 && (
            <button
              type="button"
              onClick={() => { setAt(0); setTimeout(() => setAt(last), reduce ? 0 : PLAY_AFTER_MS); }}
              className="text-meta font-medium text-primary underline underline-offset-4"
              data-testid="progress-two-replay"
            >
              Play it again
            </button>
          )}
          {moment.href && (
            <Link
              to={newReviewHref(moment.href)}
              className="text-meta font-medium text-primary underline underline-offset-4"
              data-testid="progress-two-open-game"
            >
              {moment.when ? `Open your game on ${moment.when}` : "Open the game"}
            </Link>
          )}
        </div>
      </figcaption>
    </figure>
  );
}
