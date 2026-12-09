import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Pause, Play, RotateCcw, SkipBack, SkipForward } from "lucide-react";
import LiveBoard from "@/components/brand/LiveBoard";

/**
 * "Don't just watch great chess. Understand it." -- Watch With Coach, as a
 * cinema.
 *
 * This mirrors the real shape of a watch session rather than inventing one.
 * backend/services/watch_session/view.py:25 returns, for a game: the move list,
 * and a set of STOPS. Each stop carries the ply it happens at, the position,
 * named LINES, and BEATS -- a sentence plus how far to play one of those lines
 * -- finishing with a REMEMBER. So that is what this plays: the game runs, it
 * parks on a stop, the beats speak, then it moves on.
 *
 * Watch With Coach is gated per user by feature_flags.watch_with_coach.enabled
 * (backend/routes/coach_watch.py:44). The section says so on the page.
 *
 * THE GAME is Morphy–Duke of Brunswick & Count Isouard, Paris 1858 ("the Opera
 * Game"), which is historical and out of copyright. No endorsement, partnership
 * or modern player is implied anywhere.
 *
 * PROVED with chess.js before the copy was written:
 *   all 33 moves legal, and the final position IS checkmate;
 *   Nxb5 gives a knight (3) for a pawn (1);
 *   Bxb5+, the follow-up, is check;
 *   Rxd7 gives a rook (5) for a knight (3);
 *   Qb8+ gives a queen for nothing, and Black has EXACTLY ONE legal reply
 *     (Nxb8), after which Rd8# is mate.
 * No evaluation score is shown, because we have none for these positions.
 */

const GAME = ["e4","e5","Nf3","d6","d4","Bg4","dxe5","Bxf3","Qxf3","dxe5","Bc4","Nf6","Qb3","Qe7",
              "Nc3","c6","Bg5","b5","Nxb5","cxb5","Bxb5+","Nbd7","O-O-O","Rd8","Rxd7","Rxd7","Rd1",
              "Qe6","Bxd7+","Nxd7","Qb8+","Nxb8","Rd8#"];

// ply = number of half-moves played when the coach speaks
const STOPS = [
  {
    ply: 19,
    move: "10. Nxb5",
    say: "He has just handed over a knight for a pawn. Nobody is counting material here — he is counting roads. The very next move arrives with check.",
    remember: "A piece is worth what it does, not what it weighs.",
    arrows: [{ from: "c3", to: "b5", tone: "primary" }],
  },
  {
    ply: 25,
    move: "13. Rxd7",
    say: "A rook, for a knight. Everything he owns is being spent on one thing: never letting the black king get organised.",
    remember: "Before you attack, work out what is holding them up — then buy it.",
    arrows: [{ from: "d1", to: "d7", tone: "primary" }],
  },
  {
    ply: 31,
    move: "16. Qb8+",
    say: "The queen, for nothing at all. It is not a gift — the knight has only one legal answer, and the moment it takes, the rook mates.",
    remember: "A sacrifice is just a move that forces the answer you wanted.",
    arrows: [{ from: "b3", to: "b8", tone: "gold" }],
  },
];

const STOP_PLIES = STOPS.map((s) => s.ply);

export default function WatchCinema() {
  const reduce = useReducedMotion();
  const [ply, setPly] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [dismissed, setDismissed] = useState([]);
  const host = useRef(null);
  const started = useRef(false);

  const stop = useMemo(
    () => STOPS.find((s) => s.ply === ply && !dismissed.includes(s.ply)) || null,
    [ply, dismissed],
  );

  // Start when it comes into view, once, and never on reduced motion.
  useEffect(() => {
    if (reduce || !host.current || typeof IntersectionObserver === "undefined") return undefined;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting) && !started.current) {
          started.current = true;
          setPlaying(true);
        }
      },
      { threshold: 0.4 },
    );
    io.observe(host.current);
    return () => io.disconnect();
  }, [reduce]);

  useEffect(() => {
    if (!playing || stop || ply >= GAME.length) return undefined;
    const t = setTimeout(() => setPly((p) => Math.min(GAME.length, p + 1)), 820);
    return () => clearTimeout(t);
  }, [playing, ply, stop]);

  const resume = useCallback(() => {
    if (stop) setDismissed((d) => [...d, stop.ply]);
    setPlaying(true);
  }, [stop]);

  const restart = useCallback(() => {
    setDismissed([]);
    setPly(0);
    setPlaying(true);
  }, []);

  const step = useCallback((d) => {
    setPlaying(false);
    setPly((p) => Math.max(0, Math.min(GAME.length, p + d)));
  }, []);

  const onKey = (e) => {
    if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
    if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
    if (e.key === " ") { e.preventDefault(); setPlaying((v) => !v); }
  };

  const done = ply >= GAME.length;
  const moveNo = Math.ceil(ply / 2);

  return (
    <div ref={host} className="grid gap-10 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] lg:items-center lg:gap-16">
      <div
        className="relative"
        role="group"
        aria-label="Watch with coach demonstration"
        tabIndex={0}
        onKeyDown={onKey}
        style={{ outlineOffset: 6 }}
      >
        <LiveBoard
          fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
          moves={GAME}
          ply={ply}
          arrows={stop ? stop.arrows : []}
          light
        />

        {/* transport */}
        <div className="mt-5 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => (stop ? resume() : setPlaying((v) => !v))}
            aria-label={playing && !stop ? "Pause" : "Play"}
            data-testid="watch-play"
            className="inline-flex h-11 min-w-[44px] items-center justify-center gap-2 rounded-[12px] px-4 text-note font-bold focus:outline-none focus-visible:ring-2"
            style={{
              background: "rgb(var(--cg-accent-rgb))",
              color: "rgb(12 20 10)",
              ["--tw-ring-color"]: "rgb(var(--cg-accent-rgb))",
            }}
          >
            {playing && !stop ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
            {stop ? "Carry on" : playing ? "Pause" : "Play"}
          </button>
          <button type="button" onClick={() => step(-1)} aria-label="Previous move" data-testid="watch-back"
            className="inline-flex h-11 w-11 items-center justify-center rounded-[12px] border focus:outline-none focus-visible:ring-2"
            style={{ borderColor: "rgb(244 245 240 / 0.16)", color: "rgb(244 245 240 / 0.8)" }}>
            <SkipBack className="h-4 w-4" />
          </button>
          <button type="button" onClick={() => step(1)} aria-label="Next move" data-testid="watch-forward"
            className="inline-flex h-11 w-11 items-center justify-center rounded-[12px] border focus:outline-none focus-visible:ring-2"
            style={{ borderColor: "rgb(244 245 240 / 0.16)", color: "rgb(244 245 240 / 0.8)" }}>
            <SkipForward className="h-4 w-4" />
          </button>
          <button type="button" onClick={restart} aria-label="Start again" data-testid="watch-restart"
            className="inline-flex h-11 w-11 items-center justify-center rounded-[12px] border focus:outline-none focus-visible:ring-2"
            style={{ borderColor: "rgb(244 245 240 / 0.16)", color: "rgb(244 245 240 / 0.8)" }}>
            <RotateCcw className="h-4 w-4" />
          </button>
          <span className="ml-1 font-mono text-meta tabular-nums" style={{ color: "rgb(244 245 240 / 0.42)" }}>
            {done ? "checkmate" : `move ${moveNo || 1}`}
          </span>
        </div>

        {/* The moves, as a strip. The marks are always drawn; they are only
            clickable from sm upward. A 33-segment scrubber on a 390px phone
            would be an 11px tap target, so on a phone this is an indicator
            and the transport buttons above do the stepping -- those are
            44px and they are the accessible path on every width anyway. */}
        <div className="relative mt-3">
          <div className="flex gap-[3px]" aria-hidden="true">
            {GAME.map((m, i) => (
              <span
                key={`${m}${i}`}
                className="h-[6px] flex-1 rounded-full transition-colors"
                style={{
                  background: STOP_PLIES.includes(i + 1)
                    ? (i < ply ? "rgb(217 182 116)" : "rgb(217 182 116 / 0.4)")
                    : (i < ply ? "rgb(var(--cg-accent-rgb))" : "rgb(244 245 240 / 0.14)"),
                }}
              />
            ))}
          </div>
          <div
            role="group"
            aria-label="Jump to a move"
            className="absolute -top-[19px] left-0 hidden h-[44px] w-full gap-[3px] sm:flex"
          >
            {GAME.map((m, i) => (
              <button
                key={`hit${m}${i}`}
                type="button"
                tabIndex={-1}
                aria-label={`Move ${Math.floor(i / 2) + 1}, ${m}`}
                onClick={() => { setPlaying(false); setPly(i + 1); }}
                className="h-full flex-1 cursor-pointer bg-transparent"
              />
            ))}
          </div>
        </div>
      </div>

      <div>
        <p className="text-meta font-bold uppercase tracking-[0.24em]" style={{ color: "rgb(217 182 116)" }}>
          Watch with the coach
        </p>
        <h2 className="mt-5 font-heading text-[clamp(2.2rem,5vw,4rem)] font-semibold leading-[0.98] tracking-[-0.045em]">
          Don't just watch great chess.
          <span className="block" style={{ color: "rgb(var(--cg-accent-rgb))" }}>Understand it.</span>
        </h2>
        <p className="mt-6 max-w-xl text-lead leading-relaxed" style={{ color: "rgb(244 245 240 / 0.62)" }}>
          A game plays. At the moments that decide it, the coach stops the board
          and tells you what is actually going on — then lets it run.
        </p>

        <div className="mt-8 min-h-[216px]">
          <AnimatePresence mode="wait">
            {stop ? (
              <motion.div
                key={stop.ply}
                initial={reduce ? false : { opacity: 0, x: 16 }}
                animate={{ opacity: 1, x: 0 }}
                exit={reduce ? undefined : { opacity: 0, x: -12 }}
                transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}
                className="border-l-2 pl-6"
                style={{ borderColor: "rgb(var(--cg-accent-rgb))" }}
              >
                <p className="font-mono text-meta" style={{ color: "rgb(217 182 116)" }}>{stop.move}</p>
                <p className="mt-3 text-[clamp(1.05rem,1.8vw,1.35rem)] font-semibold leading-snug" style={{ color: "rgb(244 245 240)" }}>
                  {stop.say}
                </p>
                <p className="mt-4 text-note font-semibold leading-relaxed" style={{ color: "rgb(var(--cg-accent-rgb))" }}>
                  Remember: {stop.remember}
                </p>
              </motion.div>
            ) : (
              <motion.div
                key={done ? "done" : "running"}
                initial={reduce ? false : { opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={reduce ? undefined : { opacity: 0 }}
                className="border-l-2 pl-6"
                style={{ borderColor: "rgb(244 245 240 / 0.14)" }}
              >
                <p className="text-body leading-relaxed" style={{ color: "rgb(244 245 240 / 0.5)" }}>
                  {done
                    ? "Checkmate. Two rooks and a queen given away in thirteen moves, and not one of them was a gamble."
                    : "Watching. The coach is quiet until the board reaches a moment worth stopping for."}
                </p>
                {/* Rather than leave this column empty between stops, name the
                    three moments the coach will stop at and mark the ones
                    already passed. The moves are the stops themselves, so this
                    costs no new claim -- it is the same data, shown early. */}
                <ol className="mt-5 space-y-2.5">
                  {STOPS.map((st, i) => {
                    const passed = ply >= st.ply;
                    return (
                      <li key={st.ply} className="flex items-baseline gap-3">
                        <span
                          aria-hidden="true"
                          className="h-[7px] w-[7px] shrink-0 translate-y-[-2px] rounded-full"
                          style={{ background: passed ? "rgb(217 182 116)" : "rgb(244 245 240 / 0.18)" }}
                        />
                        <span className="font-mono text-meta tabular-nums" style={{ color: passed ? "rgb(217 182 116)" : "rgb(244 245 240 / 0.3)" }}>
                          {st.move}
                        </span>
                        <span className="text-meta" style={{ color: passed ? "rgb(244 245 240 / 0.5)" : "rgb(244 245 240 / 0.26)" }}>
                          {passed ? "seen" : ["the first offer", "the second offer", "the finish"][i]}
                        </span>
                      </li>
                    );
                  })}
                </ol>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        <p className="mt-8 text-meta leading-relaxed" style={{ color: "rgb(244 245 240 / 0.42)" }}>
          The game is Morphy against the Duke of Brunswick and Count Isouard,
          Paris 1858 — historical, and every move here was machine-checked.
          Watch With Coach is switched on per account while we finish it, and it
          reads <em>your</em> games, not this one.
        </p>
      </div>
    </div>
  );
}
