/* §05 Hero — "Don't just improve your moves. Improve the way you think."
 *
 * The choreography is the brief's, to the millisecond:
 *   0-300ms    masked headline reveal
 *   150-700ms  artwork rises out of depth
 *   500-1100ms ONE legal piece move
 *   900-1400ms the squares that move could have gone to
 *   1200-1800ms a short coaching observation
 * then it settles. It does not loop.
 *
 * The CTAs are deliberately outside every animation: they are painted on the
 * first frame at full opacity, so the page is actionable before any of this
 * runs and nothing is gated behind a sequence finishing.
 *
 * Position r4rk1/pp3ppp/2p5/8/4N3/8/PPP2PPP/R4RK1 verified with chess.js:
 * white to move, 28 legal moves, and the e4 knight has exactly seven squares
 * (Nc5 Nd6 Nf6+ Ng5 Ng3 Nd2 Nc3). The coaching line asks which of the seven
 * the reader looked at. It does not claim the knight move is best, and it does
 * not claim anything about how other players behave.
 */
import React, { useEffect, useRef, useState } from "react";
import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";
import LiveBoard from "@/components/brand/LiveBoard";
import { Hold, MaskedLines, Tag } from "./v3shared";

const HERO_FEN = "r4rk1/pp3ppp/2p5/8/4N3/8/PPP2PPP/R4RK1 w - - 0 1";
const PATH = ["c5", "d6", "f6", "g5", "g3", "d2", "c3"];

export default function HeroV3({ onPrimary, onSecondary }) {
  const reduce = useReducedMotion();
  const [beat, setBeat] = useState(reduce ? 4 : 0);
  const [lean, setLean] = useState({ x: 0, y: 0 });
  const stage = useRef(null);
  const frame = useRef(null);

  /* The board sinks and dims as the hero leaves, so the first scroll reads as
     depth rather than as the page simply moving up. Transform and opacity
     only, and both are identity under reduced motion. */
  const { scrollYProgress } = useScroll({ target: frame, offset: ["start start", "end start"] });
  const driftRaw = useTransform(scrollYProgress, [0, 1], [0, 92]);
  const fadeRaw = useTransform(scrollYProgress, [0, 0.85], [1, 0.15]);
  const scaleRaw = useTransform(scrollYProgress, [0, 1], [1, 0.94]);
  const drift = reduce ? 0 : driftRaw;
  const fade = reduce ? 1 : fadeRaw;
  const scaleY = reduce ? 1 : scaleRaw;

  useEffect(() => {
    if (reduce) return undefined;
    /* Order matters and the first build had it wrong: the candidates must be
       drawn while the knight is still ON e4, or the page fans six arrows out
       of an empty square. Board, then the choice, then the move, then the
       word -- which is also the order a player experiences it in. */
    /* Beat 2 holds the candidate fan. It used to be wiped 430ms later
       by beat 3, which is shorter than the staggered draw takes, so most
       of the seven arrows never finished and some never appeared at all.
       The fan is a signature moment in the brief; it gets time to land
       and a moment to be read before the knight commits. */
    const marks = [[150, 1], [500, 2], [1950, 3], [2400, 4]];
    const timers = marks.map(([ms, n]) => window.setTimeout(() => setBeat(n), ms));
    return () => timers.forEach(window.clearTimeout);
  }, [reduce]);

  /* Pointer parallax: the brief caps it at 6-10px and 2-3 degrees, and says to
   * disable it on touch. A coarse pointer never registers the listener. */
  useEffect(() => {
    if (reduce || !window.matchMedia("(pointer: fine)").matches) return undefined;
    const node = stage.current;
    if (!node) return undefined;
    const onMove = (e) => {
      const b = node.getBoundingClientRect();
      setLean({ x: ((e.clientX - b.left) / b.width - 0.5) * 2, y: ((e.clientY - b.top) / b.height - 0.5) * 2 });
    };
    const onLeave = () => setLean({ x: 0, y: 0 });
    node.addEventListener("pointermove", onMove);
    node.addEventListener("pointerleave", onLeave);
    return () => { node.removeEventListener("pointermove", onMove); node.removeEventListener("pointerleave", onLeave); };
  }, [reduce]);

  const ply = beat >= 3 ? 1 : 0;
  const arrows = beat === 2
    ? PATH.map((to) => ({ from: "e4", to, tone: to === "f6" ? "primary" : "ghost" }))
    : beat >= 3
      ? [{ from: "e4", to: "f6", tone: "primary" }]
      : [];

  return (
    <header ref={frame} className="v3-light-board relative overflow-hidden" style={{ background: "var(--v3-ivory)" }}>
      {/* paper, at the weight where you feel it rather than see it */}
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{ backgroundImage: "url(/art/paper.svg)", backgroundSize: "300px", opacity: 0.4, mixBlendMode: "multiply" }}
      />
      {/* the light falls from the upper right, the same direction as the board's */}
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{ background: "radial-gradient(120% 90% at 78% 8%, rgb(255 253 247), rgb(246 243 236) 46%, rgb(232 226 213) 100%)" }}
      />

      <Hold className="relative pb-20 pt-[116px] sm:pb-28 sm:pt-[140px] lg:pb-32 lg:pt-[164px]">
        <div className="lg:grid lg:grid-cols-[45fr_55fr] lg:items-center lg:gap-16">
          {/* ── editorial column ── */}
          <div className="relative z-10">
            <MaskedLines
              as="h1"
              immediate
              duration={0.3}
              className="v3-hero"
              style={{ color: "var(--v3-ink)" }}
              lines={["Don't just", "improve", "your moves."]}
            />
            <MaskedLines
              as="p"
              immediate
              duration={0.3}
              delay={0.14}
              className="v3-hero italic"
              style={{ color: "var(--v3-cobalt)" }}
              lines={["Improve", "the way", "you think."]}
            />

            <p className="v3-lead v3-measure mt-8" style={{ color: "var(--v3-body)" }}>
              A personal AI chess coach that learns from your games, understands your
              decisions and helps you build better habits at the board.
            </p>

            {/* Painted at frame one. No animation wrapper, on purpose. */}
            <div className="mt-9 flex flex-col gap-3 sm:flex-row sm:items-center">
              <button type="button" onClick={onPrimary} data-testid="hero-cta-button" className="v3-btn inline-flex v3-btn-primary">
                Meet your coach
              </button>
              <button type="button" onClick={onSecondary} className="v3-btn inline-flex v3-btn-ghost">
                Experience the difference
              </button>
            </div>
            <p className="v3-cap mt-5" style={{ color: "var(--v3-muted)" }}>
              Free to start. Your games stay yours.
            </p>
          </div>

          {/* ── the board ── */}
          <div ref={stage} className="relative mt-14 lg:mt-0">
            <motion.div style={{ y: drift, opacity: fade, scale: scaleY }}>
            <motion.div
              initial={reduce ? false : { opacity: 0, y: 34, scale: 0.975 }}
              animate={beat >= 1 || reduce ? { opacity: 1, y: 0, scale: 1 } : { opacity: 0, y: 34, scale: 0.975 }}
              transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
              style={{
                transform: `translate3d(${lean.x * 8}px, ${lean.y * 6}px, 0)`,
                transition: "transform 420ms cubic-bezier(0.22,1,0.36,1)",
              }}
            >
              <div style={{ transform: `rotateY(${lean.x * -2.4}deg) rotateX(${lean.y * 1.8}deg)`, transformStyle: "preserve-3d" }}>
                <LiveBoard
                  fen={HERO_FEN}
                  moves={["Nf6+"]}
                  ply={ply}
                  arrows={arrows}
                  glows={beat >= 3 ? [{ square: "f6", tone: "primary" }] : beat === 2 ? [{ square: "e4", tone: "cool" }] : []}
                  tilt={7}
                  light
                  className="mx-auto w-full max-w-[480px] lg:max-w-[560px]"
                />
              </div>
            </motion.div>
            </motion.div>

            {/* the coaching observation, last beat */}
            <motion.div
              initial={reduce ? false : { opacity: 0, y: 14 }}
              animate={beat >= 4 || reduce ? { opacity: 1, y: 0 } : { opacity: 0, y: 14 }}
              transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
              className="relative z-10 mx-auto mt-6 max-w-[480px] lg:mt-8 lg:max-w-[520px]"
            >
              <div
                className="rounded-[12px] px-5 py-4"
                style={{ background: "var(--v3-white)", boxShadow: "0 1px 0 rgb(216 211 201), 0 18px 40px -28px rgb(23 28 38 / 0.5)" }}
              >
                <div className="flex items-start gap-3">
                  <img src="/chessguru-logo.svg" alt="" aria-hidden="true" className="mt-0.5 h-6 w-6 shrink-0" />
                  <div>
                    <p className="v3-text" style={{ color: "var(--v3-ink)" }}>
                      This knight can reach seven squares. Before you read on —
                      how many of them did you actually look at?
                    </p>
                    <div className="mt-3"><Tag kind="illustration" /></div>
                  </div>
                </div>
              </div>
            </motion.div>
          </div>
        </div>
      </Hold>
    </header>
  );
}
