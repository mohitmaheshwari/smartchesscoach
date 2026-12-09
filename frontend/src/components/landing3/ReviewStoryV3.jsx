/* §09 Game Review — "Every decision tells a story."
 *
 * DESKTOP: the board pins and five chapters pass under it.
 * MOBILE:  the brief asks for "compact sequential scenes with manual
 *          controls" instead of a long sticky run, so below lg the board is
 *          static and a stepper moves between scenes. Same five scenes, same
 *          board, different mechanism -- a phone is not a short desktop.
 *
 * TWO STICKY TRAPS, both of which silently broke this on the previous build:
 *  1. Any ancestor with overflow:hidden (and overflow-x-hidden COMPUTES to
 *     `hidden auto`) becomes the scroll container, so a sticky descendant
 *     pins to a box that never scrolls. The page root uses overflow-x-clip.
 *  2. In a ONE-column grid a sticky item is its own row and has no travel.
 *     Below lg this is a plain block, and the grid only starts at lg.
 *
 * Position 6k1/3q1p1p/6p1/8/4N3/8/5PPP/6K1, White to move, verified with
 * chess.js: Nf6+ forks the king on g8 and the queen on d7; g7 is empty so
 * nothing captures the knight; Kg7 Nxd7 takes the queen and nothing recaptures.
 *
 * NO EVALUATION NUMBERS APPEAR HERE. The product does show real Stockfish
 * output; this page shows only what the position itself proves, because a
 * centipawn figure invented for a marketing page is a fabricated measurement.
 */
import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import LiveBoard from "@/components/brand/LiveBoard";
import { Band, Hold, MaskedLines, Mark, Tag } from "./v3shared";

const FEN = "6k1/3q1p1p/6p1/8/4N3/8/5PPP/6K1 w - - 0 1";
const LINE = ["Nf6+", "Kg7", "Nxd7"];

const CHAPTERS = [
  {
    key: "played",
    label: "What you played",
    ply: 0,
    arrows: [{ from: "e4", to: "c3", tone: "warn" }],
    glows: [],
    title: "You brought the knight home to c3.",
    body: "A safe square, a reasonable instinct, and the game went on for another twenty moves. Nothing about it felt like a mistake at the time — which is exactly why it is worth looking at.",
  },
  {
    key: "legal",
    label: "What else was there",
    ply: 0,
    arrows: ["c5", "d6", "f6", "g5", "g3", "d2"].map((to) => ({ from: "e4", to, tone: "ghost" })),
    glows: [{ square: "f6", tone: "primary" }],
    title: "The same knight could reach six other squares.",
    body: "One of them was f6. From f6 the knight attacks the king on g8 and the queen on d7 at the same moment, and g7 is empty, so nothing can take it.",
  },
  {
    key: "question",
    label: "The question",
    ply: 0,
    arrows: [],
    glows: [{ square: "d7", tone: "cool" }, { square: "g8", tone: "cool" }],
    title: "So the coach asks you something, and waits.",
    body: "“When you chose c3 — had you looked at the queen on d7?” There is no wrong answer. The answer is the thing worth knowing, because it decides what we work on next.",
  },
  {
    key: "credit",
    label: "What was already right",
    ply: 1,
    arrows: [{ from: "f6", to: "d7", tone: "primary" }],
    glows: [{ square: "f6", tone: "primary" }],
    title: "And the chance existed because of you.",
    body: "The knight was on e4 because you put it there, eight moves earlier, when the centre was still contested. That judgement was good. A review that only lists errors teaches you to play smaller.",
  },
  {
    key: "next",
    label: "What happens next",
    ply: 3,
    arrows: [],
    glows: [{ square: "d7", tone: "primary" }],
    title: "Then it becomes something you practise.",
    body: "Not a generic fork puzzle. This shape, from your game, served again when you have had time to forget it — and the coach watches whether you find it unprompted the second time.",
  },
];

function useActiveChapter(count) {
  const [active, setActive] = useState(0);
  const refs = useRef([]);
  useEffect(() => {
    const nodes = refs.current.filter(Boolean);
    if (!nodes.length) return undefined;
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((e) => {
          if (e.isIntersecting) {
            const i = Number(e.target.getAttribute("data-chapter"));
            if (!Number.isNaN(i)) setActive(i);
          }
        });
      },
      /* a chapter owns the board while it occupies the middle band of the
         viewport; -42% top and bottom leaves a 16% strip in the centre */
      { rootMargin: "-42% 0px -42% 0px", threshold: 0 }
    );
    nodes.forEach((n) => io.observe(n));
    return () => io.disconnect();
  }, [count]);
  return [active, refs];
}

export default function ReviewStoryV3() {
  const reduce = useReducedMotion();
  const [scrollActive, refs] = useActiveChapter(CHAPTERS.length);
  const [stepActive, setStepActive] = useState(0);
  const [isDesktop, setIsDesktop] = useState(false);

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1024px)");
    const sync = () => setIsDesktop(mq.matches);
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  const active = isDesktop ? scrollActive : stepActive;
  const c = CHAPTERS[active];

  return (
    <Band tone="parchment" id="review" className="relative py-20 sm:py-28 lg:py-32">
      <Hold className="relative">
        <div className="lg:grid lg:grid-cols-[1fr_minmax(0,38%)] lg:items-end lg:gap-16">
          <div>
            <Mark tone="copper">Game Review</Mark>
            <MaskedLines className="v3-major mt-6" style={{ color: "var(--v3-ink)" }} lines={["Every decision", "tells a story."]} />
          </div>
          <p className="v3-lead mt-6 lg:mb-2 lg:mt-0" style={{ color: "var(--v3-body)" }}>
            One position from one game, read the way a coach reads it rather
            than the way an engine lists it.
          </p>
        </div>

        {/* NOT a grid below lg: a sticky item in a one-column grid is its own
            row and has nowhere to travel. */}
        <div className="mt-14 lg:mt-20 lg:grid lg:grid-cols-[minmax(0,44%)_minmax(0,1fr)] lg:gap-16">
          {/* ── the board ── */}
          <div className="lg:sticky lg:top-24 lg:h-fit lg:self-start">
            <div className="mx-auto w-full max-w-[430px] lg:max-w-none">
              <LiveBoard fen={FEN} moves={LINE} ply={c.ply} arrows={c.arrows} glows={c.glows} light />
            </div>

            {/* the move timeline — present on both widths, controllable */}
            <div className="mx-auto mt-5 flex max-w-[430px] items-center gap-3 lg:max-w-none">
              <span className="v3-cap shrink-0 font-semibold" style={{ color: "var(--v3-muted)" }}>Scene</span>
              <ol className="flex flex-1 items-center gap-1.5">
                {CHAPTERS.map((ch, i) => (
                  <li key={ch.key} className="flex-1">
                    <span
                      aria-hidden="true"
                      className="block h-[3px] rounded-full transition-colors"
                      style={{ background: i <= active ? "var(--v3-cobalt)" : "rgb(23 28 38 / 0.14)", transitionDuration: "var(--motion-normal)" }}
                    />
                  </li>
                ))}
              </ol>
              <span className="v3-cap v3-tnum shrink-0" style={{ color: "var(--v3-muted)" }}>{active + 1}/{CHAPTERS.length}</span>
            </div>

            {/* mobile stepper: the manual control the brief asks for */}
            <div className="mx-auto mt-5 flex max-w-[430px] items-center justify-between gap-3 lg:hidden">
              <button
                type="button"
                className="v3-btn inline-flex v3-btn-ghost flex-1"
                data-testid="review-prev"
                onClick={() => setStepActive((n) => Math.max(0, n - 1))}
                disabled={stepActive === 0}
                style={{ opacity: stepActive === 0 ? 0.45 : 1 }}
              >
                Back
              </button>
              <button
                type="button"
                className="v3-btn inline-flex v3-btn-primary flex-1"
                data-testid="review-next"
                onClick={() => setStepActive((n) => Math.min(CHAPTERS.length - 1, n + 1))}
                disabled={stepActive === CHAPTERS.length - 1}
                style={{ opacity: stepActive === CHAPTERS.length - 1 ? 0.45 : 1 }}
              >
                Next scene
              </button>
            </div>

            {/* caption changes with the scene, desktop only (the phone reads
                the chapter itself, directly beneath) */}
            <div className="mt-5 hidden lg:block">
              <AnimatePresence mode="wait">
                <motion.p
                  key={c.key}
                  initial={reduce ? false : { opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={reduce ? {} : { opacity: 0 }}
                  transition={{ duration: 0.3 }}
                  className="v3-cap v3-measure-tight"
                  style={{ color: "var(--v3-muted)" }}
                >
                  {c.label}
                </motion.p>
              </AnimatePresence>
            </div>
          </div>

          {/* ── the chapters ── */}
          <div className="mt-10 lg:mt-0">
            {/* On a phone only the active chapter is shown, so the stepper has
                something to step. On desktop all five are stacked and scrolled. */}
            {CHAPTERS.map((ch, i) => (
              <article
                key={ch.key}
                data-chapter={i}
                ref={(n) => { refs.current[i] = n; }}
                className={`${i === stepActive ? "block" : "hidden"} lg:block lg:min-h-[84vh] lg:py-[18vh]`}
              >
                <p className="v3-mark" style={{ color: i === active ? "var(--v3-cobalt)" : "var(--v3-muted)" }}>
                  {String(i + 1).padStart(2, "0")} — {ch.label}
                </p>
                <h3 className="v3-feature-h v3-measure mt-4" style={{ color: "var(--v3-ink)" }}>{ch.title}</h3>
                <p className="v3-lead v3-measure mt-4" style={{ color: "var(--v3-body)" }}>{ch.body}</p>
              </article>
            ))}
          </div>
        </div>

        <div className="v3-rule mt-16 pt-10">
          <p className="v3-section-h v3-measure" style={{ color: "var(--v3-ink)" }}>
            Don't just review the move.{" "}
            <em className="italic" style={{ color: "var(--v3-cobalt)" }}>Understand the decision.</em>
          </p>
          <div className="mt-6 flex flex-wrap items-center gap-3">
            <Tag kind="live" />
            <p className="v3-cap v3-measure" style={{ color: "var(--v3-muted)" }}>
              Game Review is in the product now, under two tabs — <strong>The game</strong> and{" "}
              <strong>Carry forward</strong>. The scene above is a demonstration built on the
              real board component, not a screenshot, and it shows no engine score: the product
              reports Stockfish's actual reading, and inventing one for a web page would be a
              number nobody measured.
            </p>
          </div>
        </div>
      </Hold>
    </Band>
  );
}
