import React from "react";
import { motion, useReducedMotion } from "framer-motion";
import LiveBoard from "@/components/brand/LiveBoard";

/**
 * "It doesn't start again every time you open it."
 *
 * The coaching loop, drawn as one thread rather than five product tiles. This
 * sits on a warm ivory surface on purpose: the page has been dark for four
 * sections by this point and the story needs to change temperature here.
 *
 * HONESTY: this is how the loop is built to run, shown as one student's week.
 * It is labelled illustrative on the page. It is not a transcript of a real
 * student, and no claim is made about how much any particular habit improved.
 * The two boards are both legal positions (checked with chess.js); the
 * back-rank one is the same position the Play With Coach section uses, which
 * is the point -- it is the same habit coming back round.
 */

const BACK_RANK = "4r1k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1";
const DRILL = "6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1";

const BEATS = [
  {
    when: "Your game on Tuesday",
    what: "Review finds the thing",
    body: "Not the worst move you played — the one that keeps coming back. Your rook left the first rank with their rook aiming at it.",
    board: BACK_RANK,
    caption: "The shape it found",
    glows: [{ square: "e1", tone: "warn" }, { square: "d1", tone: "warn" }],
  },
  {
    when: "Wednesday",
    what: "Practice is built out of it",
    body: "Positions where the same question gets asked, from your own games and from positions that test the same idea.",
    board: DRILL,
    caption: "The position you get asked",
    glows: [{ square: "h2", tone: "primary" }, { square: "g8", tone: "primary" }],
  },
  {
    when: "Friday, mid-game",
    what: "It speaks before you move",
    body: "You reach for an active rook move while a rook is aiming at your first rank, and the coach is already there.",
    board: null,
    aside: "Before you move, not after you lose.",
  },
  {
    when: "Your next game",
    what: "You give the king air first",
    body: "Same shape, different decision. Nobody has to point it out this time.",
    board: null,
    aside: "The coach says nothing. That is the result.",
  },
  {
    when: "Progress",
    what: "It stops bringing it up",
    body: "The habit is measured in real games. When it goes away, the coach says so and moves on to whatever is costing you the most now.",
    board: null,
    aside: "One habit closed. The next one opens.",
  },
];

export default function MemoryThread() {
  const reduce = useReducedMotion();
  return (
    <div>
      <div className="max-w-3xl">
        <p className="text-meta font-bold uppercase tracking-[0.24em]" style={{ color: "rgb(40 116 93)" }}>
          The coach remembers
        </p>
        <h2 className="mt-5 font-heading text-[clamp(2.2rem,5vw,4rem)] font-semibold leading-[0.98] tracking-[-0.045em]">
          It doesn't start again
          <span className="block" style={{ color: "rgb(40 116 93)" }}>every time you open it.</span>
        </h2>
        <p className="mt-6 text-lead leading-relaxed" style={{ color: "rgb(7 20 17 / 0.7)" }}>
          One habit, followed across a week. Review, practice, a game, the next
          game, and the moment it is no longer worth mentioning. The same
          relationship the whole way through.
        </p>
      </div>

      <ol className="relative mt-16 max-w-[1000px]">
        {/* the thread */}
        <span
          aria-hidden="true"
          className="absolute left-[7px] top-2 h-[calc(100%-2rem)] w-px sm:left-[9px]"
          style={{ background: "linear-gradient(180deg, rgb(40 116 93 / 0.6), rgb(40 116 93 / 0.1))" }}
        />
        {BEATS.map((b, i) => (
          <motion.li
            key={b.when}
            initial={reduce ? false : { opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.4 }}
            transition={{ duration: 0.55, delay: i * 0.05, ease: [0.22, 1, 0.36, 1] }}
            className="relative grid gap-5 pb-14 pl-9 last:pb-0 sm:pl-12 lg:grid-cols-[minmax(0,1fr)_200px] lg:items-start lg:gap-10"
            style={{
              // a controlled stagger, so it reads as a path rather than a list
              marginLeft: i % 2 === 1 ? "0" : "0",
            }}
          >
            <span
              aria-hidden="true"
              className="absolute left-0 top-1.5 h-[15px] w-[15px] rounded-full sm:h-[19px] sm:w-[19px]"
              style={{ background: "rgb(221 233 223)", border: "3px solid rgb(40 116 93)" }}
            />
            <div>
              <p className="font-mono text-meta uppercase tracking-[0.14em]" style={{ color: "rgb(7 20 17 / 0.45)" }}>
                {b.when}
              </p>
              <h3 className="mt-2 font-heading text-[clamp(1.2rem,2.4vw,1.75rem)] font-semibold leading-tight tracking-[-0.03em]">
                {b.what}
              </h3>
              <p className="mt-3 max-w-xl text-body leading-relaxed" style={{ color: "rgb(7 20 17 / 0.68)" }}>
                {b.body}
              </p>
            </div>
            {b.board ? (
              <figure className="w-[180px] lg:w-full">
                <LiveBoard fen={b.board} glows={b.glows} light={false} />
                <figcaption
                  className="mt-2.5 font-mono text-meta uppercase tracking-[0.12em]"
                  style={{ color: "rgb(7 20 17 / 0.42)" }}
                >
                  {b.caption}
                </figcaption>
              </figure>
            ) : (
              <p
                className="border-l-2 pl-4 text-note font-semibold italic leading-snug lg:pt-7"
                style={{ color: "rgb(40 116 93)", borderColor: "rgb(40 116 93 / 0.3)" }}
              >
                {b.aside}
              </p>
            )}
          </motion.li>
        ))}
      </ol>

      <p className="mt-12 max-w-2xl text-note leading-relaxed" style={{ color: "rgb(7 20 17 / 0.5)" }}>
        Illustrative — this is how the loop is built to run, shown as one week.
        It is not a transcript of a real student, and it promises no particular
        improvement by any particular date.
      </p>
    </div>
  );
}
