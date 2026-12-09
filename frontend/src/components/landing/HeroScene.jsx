import React, { useEffect, useState } from "react";
import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";
import LiveBoard from "@/components/brand/LiveBoard";

/**
 * The opening scene.
 *
 * A board comes up out of the dark, every move the knight actually had is
 * drawn on it at once, they fade, the one that mattered plays itself, and the
 * coach says the first thing it would say to you.
 *
 * The headline and both buttons are painted on the first frame and never wait
 * for any of it -- the brief is explicit that the hero must work as a still
 * image and must not hold the call to action hostage to an intro.
 *
 * PROVED with chess.js: the position is legal with White to move, and the
 * seven ghost arrows are EXACTLY the seven legal knight moves from e4 --
 * Nc5, Nd6, Nf6+, Ng5, Ng3, Nd2, Nc3. The caption says "every move the knight
 * had", and that is literally the list. Nf6+ is legal and is check.
 */

const FEN = "6k1/3q1p1p/6p1/8/4N3/8/5PPP/6K1 w - - 0 1";

// the seven legal knight moves, enumerated not guessed
const CANDIDATES = ["c5", "d6", "f6", "g5", "g3", "d2", "c3"].map((to) => ({
  from: "e4",
  to,
  tone: "ghost",
}));

export default function HeroScene({ children }) {
  const reduce = useReducedMotion();
  const [beat, setBeat] = useState(reduce ? 3 : 0);
  const { scrollY } = useScroll();
  const lift = useTransform(scrollY, [0, 700], [0, -70]);
  const fade = useTransform(scrollY, [0, 620], [1, 0.25]);

  useEffect(() => {
    if (reduce) return undefined;
    const t = [
      setTimeout(() => setBeat(1), 900),   // every move it had
      setTimeout(() => setBeat(2), 2300),  // the one that mattered
      setTimeout(() => setBeat(3), 3200),  // the coach speaks
    ];
    return () => t.forEach(clearTimeout);
  }, [reduce]);

  return (
    <div className="relative">
      {/* the room: shafts of light, then motes in them */}
      <motion.div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 overflow-hidden"
        style={{ opacity: fade }}
      >
        <img
          src="/art/rays.svg"
          alt=""
          className="absolute -top-[22%] left-1/2 h-[150%] w-[130%] -translate-x-1/2 select-none"
          style={{ opacity: 0.34, mixBlendMode: "screen" }}
        />
        <img
          src="/art/dust.svg"
          alt=""
          className="absolute inset-0 h-full w-full select-none"
          style={{ opacity: 0.22, mixBlendMode: "screen" }}
        />
        <span
          className="absolute inset-0"
          style={{ background: "radial-gradient(70% 55% at 62% 42%, transparent, rgb(8 13 18 / 0.85) 78%)" }}
        />
      </motion.div>

      <div className="relative grid items-center gap-12 lg:grid-cols-[minmax(0,0.92fr)_minmax(0,1.08fr)] lg:gap-14">
        {/* the words, present from the first frame */}
        <div>{children}</div>

        {/* the scene */}
        <motion.div style={reduce ? undefined : { y: lift }}>
          <motion.div
            initial={reduce ? false : { opacity: 0, scale: 0.94, y: 26 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            transition={{ duration: 1.1, ease: [0.22, 1, 0.36, 1] }}
          >
            <LiveBoard
              fen={FEN}
              moves={["Nf6+"]}
              ply={beat >= 2 ? 1 : 0}
              arrows={beat === 1 ? CANDIDATES : beat >= 2 ? [] : []}
              glows={beat >= 2 ? [{ square: "f6", tone: "primary" }] : []}
              showLast={beat >= 2}
              tilt={12}
              light
            />
          </motion.div>

          {/* the coach, overlapping the board */}
          <motion.figure
            initial={reduce ? false : { opacity: 0, y: 18 }}
            animate={{ opacity: beat >= 3 ? 1 : 0, y: beat >= 3 ? 0 : 18 }}
            transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
            className="relative z-10 -mt-6 ml-4 mr-4 rounded-[16px] p-5 sm:ml-10 sm:mr-10"
            style={{
              background: "rgb(10 16 14 / 0.93)",
              backdropFilter: "blur(10px)",
              border: "1px solid rgb(244 245 240 / 0.1)",
              boxShadow: "0 26px 56px -20px rgb(0 0 0 / 0.85)",
            }}
          >
            <figcaption
              className="flex items-center gap-2 text-meta font-bold uppercase tracking-[0.18em]"
              style={{ color: "rgb(var(--cg-accent-rgb))" }}
            >
              <img src="/pieces/white-knight.svg" alt="" aria-hidden="true" className="h-4 w-4" />
              Your coach
            </figcaption>
            <p className="mt-2 text-body font-semibold leading-snug" style={{ color: "rgb(244 245 240)" }}>
              You had seven moves with that knight. I don't want to tell you which one.
            </p>
            <p className="mt-1 text-note leading-relaxed" style={{ color: "rgb(244 245 240 / 0.6)" }}>
              I want to know which one you were looking at.
            </p>
          </motion.figure>

          <p className="mt-4 text-center text-meta" style={{ color: "rgb(244 245 240 / 0.34)" }}>
            {beat >= 2
              ? "Nf6+ — the only one that forces the answer."
              : "Every move the knight had, drawn at once."}
          </p>
        </motion.div>
      </div>
    </div>
  );
}
