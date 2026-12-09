import React, { useEffect, useRef, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import LiveBoard from "@/components/brand/LiveBoard";

/**
 * "Every move has a story." -- Game Review as a scroll-driven scene.
 *
 * The board sticks; the chapters move past it. Each chapter owns a board
 * state, so scrolling plays the position forward: the move that was played,
 * the move that was there, the line actually running out, the reason, the
 * lesson. No scroll hijacking -- the page scrolls normally and the board
 * reacts, which means a keyboard, a trackpad and a screen reader all work.
 *
 * CHESS, PROVED (chess.js, before the copy was written):
 *   FEN legal, White to move.
 *   Nf6+ legal and is check.
 *   Black's only legal replies are Kh8, Kg7, Kf8 -- nothing captures or blocks
 *     on f6 -- and every one of the three loses the queen next move.
 *   The animated line Nf6+ Kg7 Nxd7 is legal end to end.
 *   Ng5 is legal, and after it Black keeps the queen in many ways.
 * No evaluation number appears. We have no engine reading for this position,
 * so printing one would be an invention.
 */

const FEN = "6k1/3q1p1p/6p1/8/4N3/8/5PPP/6K1 w - - 0 1";
const LINE = ["Nf6+", "Kg7", "Nxd7"];

const CHAPTERS = [
  {
    kicker: "The move",
    title: "You played Ng5.",
    body: "A knight going at f7 and h7. In a game where you are a queen down for a knight, going at something is the right instinct — this is not a lazy move.",
    ply: 0,
    arrows: [{ from: "e4", to: "g5", tone: "ghost" }],
    glows: [],
  },
  {
    kicker: "What an engine returns",
    title: "best move Nf6+",
    body: "That is the whole of it. True, complete, and silent about you. The three players who reach this position and play Ng5 get the identical line.",
    ply: 0,
    arrows: [{ from: "e4", to: "f6", tone: "primary" }],
    glows: [{ square: "f6", tone: "primary" }],
  },
  {
    kicker: "What it does",
    title: "Nothing can take on f6.",
    body: "Not the king, not the queen, and not the pawn you were probably picturing on g7 — in this position it is on g6. Black is left with king moves and nothing else.",
    ply: 1,
    arrows: [],
    glows: [{ square: "f6", tone: "primary" }, { square: "g6", tone: "gold" }],
  },
  {
    kicker: "Played out",
    title: "Every king move loses the queen.",
    body: "Kg7, Kh8 or Kf8 — it does not matter which. The knight takes the queen next move and a lost game is a won one.",
    ply: 3,
    arrows: [],
    glows: [],
  },
  {
    kicker: "The part an engine cannot do",
    title: "So why didn't you play it?",
    body: "Because you did not look. Because you looked and thought a pawn covered it. Because you had already decided to attack. Those are three different players, and they need three different lessons — which is the next thing the coach asks you.",
    ply: 3,
    arrows: [{ from: "e4", to: "f6", tone: "primary" }],
    glows: [],
  },
];

/** Which chapter is nearest the middle of the screen. */
function useActiveChapter(count) {
  const refs = useRef([]);
  const [active, setActive] = useState(0);

  useEffect(() => {
    const nodes = refs.current.filter(Boolean);
    if (!nodes.length || typeof IntersectionObserver === "undefined") return undefined;
    const io = new IntersectionObserver(
      (entries) => {
        const seen = entries.filter((e) => e.isIntersecting);
        if (!seen.length) return;
        const best = seen.reduce((a, b) => (a.intersectionRatio >= b.intersectionRatio ? a : b));
        const i = nodes.indexOf(best.target);
        if (i >= 0) setActive(i);
      },
      { rootMargin: "-42% 0px -42% 0px", threshold: [0, 0.4, 1] },
    );
    nodes.forEach((n) => io.observe(n));
    return () => io.disconnect();
  }, [count]);

  return { refs, active };
}

export default function ReviewStory() {
  const reduce = useReducedMotion();
  const { refs, active } = useActiveChapter(CHAPTERS.length);
  const ch = CHAPTERS[active] || CHAPTERS[0];

  return (
    <div>
      <div className="max-w-3xl">
        <p className="text-meta font-bold uppercase tracking-[0.24em]" style={{ color: "rgb(217 182 116)" }}>
          Game review
        </p>
        <h2 className="mt-5 font-heading text-[clamp(2.2rem,5vw,4rem)] font-semibold leading-[0.98] tracking-[-0.045em]">
          Every move has a story.
        </h2>
        <p className="mt-6 text-lead leading-relaxed" style={{ color: "rgb(244 245 240 / 0.62)" }}>
          One position from one game, taken apart the way a coach would take it
          apart. Scroll, and the board keeps up.
        </p>
      </div>

      <div className="mt-16 lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:gap-20">
        {/* NOT a grid below lg on purpose: in a one-column grid the board
            is its own row, so position:sticky has no travel and it scrolls
            away. As a plain block the section itself is the containing
            block and the board pins while the chapters pass under it. */}
        {/* the board that stays */}
        <div
          className="sticky top-[70px] z-20 mx-auto h-fit w-[56%] self-start pb-4 pt-4 sm:w-[46%] lg:top-24 lg:mx-0 lg:w-full lg:pb-0 lg:pt-0"
          style={{
            // On a phone the chapters scroll underneath this, so it needs its
            // own ground. The review band is flat midnight where the pin
            // engages, so a solid fill is seamless there.
            background: "linear-gradient(180deg, rgb(8 13 18) 0%, rgb(8 13 18) 88%, rgb(8 13 18 / 0) 100%)",
          }}
          data-sticky-board="true"
        >
          <LiveBoard
            fen={FEN}
            moves={LINE}
            ply={ch.ply}
            arrows={ch.arrows}
            glows={ch.glows}
            showLast={ch.ply > 0}
            light
          />
          <div className="mt-4 hidden items-center gap-2 lg:flex" aria-hidden="true">
            {CHAPTERS.map((c, i) => (
              <span
                key={c.title}
                className="h-[3px] flex-1 rounded-full transition-colors duration-300"
                style={{ background: i <= active ? "rgb(var(--cg-accent-rgb))" : "rgb(244 245 240 / 0.14)" }}
              />
            ))}
          </div>
          <p className="mt-3 hidden text-meta lg:block" style={{ color: "rgb(244 245 240 / 0.38)" }}>
            White to move, a queen down for a knight.
          </p>
        </div>

        {/* the chapters that move */}
        <ol className="lg:-mt-24">
          {CHAPTERS.map((c, i) => (
            <li
              key={c.title}
              ref={(el) => { refs.current[i] = el; }}
              className="flex min-h-[54vh] flex-col justify-center py-8 lg:min-h-[86vh] lg:py-10"
            >
              <motion.div
                animate={reduce ? undefined : { opacity: i === active ? 1 : 0.32 }}
                transition={{ duration: 0.4 }}
              >
                <p className="text-meta font-bold uppercase tracking-[0.2em]" style={{ color: "rgb(var(--cg-accent-rgb))" }}>
                  {c.kicker}
                </p>
                <h3 className="mt-3 font-heading text-[clamp(1.6rem,3.4vw,2.6rem)] font-semibold leading-[1.05] tracking-[-0.035em]">
                  {c.title}
                </h3>
                <p className="mt-5 max-w-lg text-body leading-relaxed" style={{ color: "rgb(244 245 240 / 0.66)" }}>
                  {c.body}
                </p>
              </motion.div>
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}
