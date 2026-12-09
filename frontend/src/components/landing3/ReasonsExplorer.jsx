/* §07 Signature behavioural intelligence — "One mistake. Different reasons."
 *
 * THE POINT OF THE SECTION, and why it is built this way:
 * the brief says "Do not simply swap text." So each reason owns a different
 * SCENE: a different ply of the line, a different set of arrows, a different
 * set of lit squares, a different coaching reply and a different lesson. The
 * board is doing the arguing; the text only names what the board shows.
 *
 * Position 4r1k1/pp3ppp/8/8/6n1/8/PP4KP/3Q1R2, Black to move. Verified with
 * chess.js (30 legal moves):
 *   Ne3+  forks Kg2, Qd1 and Rf1, and e3 is undefended -> Kg3 Nxd1 wins the queen
 *   Re2+  is what the student played; Qxe2 simply takes the rook
 * So there IS one mistake with one refutation, and three honest reasons a
 * 600-1500 player gives for it. The reasons are illustrative, written in a
 * student's voice. They are NOT a diagnosis, NOT a personality type, and the
 * section says so on screen -- see the closing line and the Tag component.
 */
import React, { useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import LiveBoard from "@/components/brand/LiveBoard";
import { Band, Hold, MaskedLines, Mark, Tag } from "./v3shared";

const FEN = "4r1k1/pp3ppp/8/8/6n1/8/PP4KP/3Q1R2 b - - 0 1";

const REASONS = [
  {
    key: "unseen",
    said: "I didn't notice it.",
    heading: "Recognition",
    /* scene: the knight's whole reach, before any move is chosen */
    moves: ["Ne3+", "Kg3", "Nxd1"],
    ply: 0,
    arrows: ["e3", "e5", "f6", "h6", "f2", "h2"].map((to) => ({ from: "g4", to, tone: "ghost" })),
    glows: [{ square: "e3", tone: "cool" }],
    coach: "Your knight had six squares. One of them attacked the king and the queen at the same time. You never listed it, so you never rejected it — you just didn't see it.",
    teach: "We practise naming every check and capture before choosing. Not calculating them. Just naming them.",
    lesson: "Candidate moves",
  },
  {
    key: "feared",
    said: "I saw it, but I thought the king just runs away.",
    heading: "Calculation, not evaluation",
    /* scene: play the fork, show the king's flight squares, then the payoff */
    moves: ["Ne3+", "Kg3", "Nxd1"],
    ply: 1,
    arrows: [{ from: "e3", to: "d1", tone: "primary" }],
    glows: [{ square: "g3", tone: "warn" }, { square: "h3", tone: "warn" }, { square: "d1", tone: "primary" }],
    coach: "You found it. Then you pictured the king escaping and stopped there. The king does run — to g3 or h3 — and the queen is still hanging when it arrives.",
    teach: "The feared reply gets played out on the board instead of imagined. You were calculating fine; you stopped one move early.",
    lesson: "One move further",
  },
  {
    key: "ownplan",
    said: "I was busy with my own attack.",
    heading: "Your plan, and theirs",
    /* scene: the move actually played, and its refutation */
    moves: ["Re2+", "Qxe2"],
    ply: 2,
    arrows: [{ from: "d1", to: "e2", tone: "warn" }],
    glows: [{ square: "e2", tone: "warn" }],
    coach: "Rook to e2 was check, and it was your plan, so it felt forced. The queen simply took it. Your idea was not wrong — it was never tested against their reply.",
    teach: "We keep the initiative you like. We add one habit: before the move is played, say what they do back.",
    lesson: "Their move too",
  },
];

export default function ReasonsExplorer() {
  const [active, setActive] = useState(0);
  const reduce = useReducedMotion();
  const r = REASONS[active];

  return (
    <Band tone="navy" id="behaviour" className="relative overflow-hidden py-20 sm:py-28 lg:py-36">
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-50"
        style={{ backgroundImage: "url(/art/shaft.svg)", backgroundSize: "cover", backgroundPosition: "50% 0%" }}
      />
      <Hold className="relative">
        <div className="lg:grid lg:grid-cols-[1fr_auto] lg:items-end lg:gap-12">
          <div>
            <Mark tone="gold">The difference</Mark>
            <MaskedLines
              className="v3-major mt-6"
              style={{ color: "var(--v3-navy-text)" }}
              lines={["One mistake.", "Different reasons.", "Different coaching."]}
            />
          </div>
          <p className="v3-lead v3-measure-tight mt-6 lg:mb-2 lg:mt-0" style={{ color: "var(--v3-navy-muted)" }}>
            Black is winning a queen here and doesn't. Three students, the same
            move, three different things happening in their heads.
          </p>
        </div>

        <div className="mt-14 lg:grid lg:grid-cols-[minmax(0,46%)_minmax(0,1fr)] lg:gap-14">
          {/* ── board ── */}
          <div className="relative">
            <div className="mx-auto w-full max-w-[460px] lg:max-w-none">
              <motion.div
                key={`scene-${r.key}`}
                initial={reduce ? false : { scale: 0.975, opacity: 0.55 }}
                animate={{ scale: 1, opacity: 1 }}
                transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
              >
              <LiveBoard
                key="reasons-board"
                fen={FEN}
                moves={r.moves}
                ply={reduce ? r.moves.length : r.ply}
                orientation="black"
                arrows={r.arrows}
                glows={r.glows}
                light
              />
              </motion.div>
            </div>
            <p className="v3-cap mt-4" style={{ color: "var(--v3-navy-muted)" }}>
              Black to move. A real position on the real board component — every
              line shown here is legal and was checked before it shipped.
            </p>
          </div>

          {/* ── the three readings ── */}
          <div className="mt-12 lg:mt-0">
            <h3 className="v3-mark" style={{ color: "var(--v3-gold)" }}>Why did it happen?</h3>
            <div className="mt-5 space-y-px">
              {REASONS.map((item, i) => {
                const on = i === active;
                return (
                  <button
                    key={item.key}
                    type="button"
                    aria-pressed={on}
                    data-testid={`reason-${item.key}`}
                    onClick={() => setActive(i)}
                    className="v3-rowhover group block w-full py-5 text-left transition-colors"
                    style={{
                      borderTop: "1px solid var(--v3-navy-border)",
                      borderBottom: i === REASONS.length - 1 ? "1px solid var(--v3-navy-border)" : undefined,
                    }}
                  >
                    <span className="flex items-baseline gap-4">
                      <span
                        className="v3-cap v3-tnum shrink-0 font-semibold"
                        style={{ color: on ? "var(--v3-gold)" : "rgb(182 190 204 / 0.6)" }}
                      >
                        0{i + 1}
                      </span>
                      <span className="v3-feature-h block" style={{ color: on ? "var(--v3-navy-text)" : "rgb(182 190 204 / 0.82)" }}>
                        “{item.said}”
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>

            <AnimatePresence mode="wait">
              <motion.div
                key={r.key}
                /* Slides in from the side rather than fading up: the brief
                   asks for scene changes in composition and scale, and an
                   identical fade on every state change is the thing it bans. */
                initial={reduce ? false : { opacity: 0, x: 26, clipPath: "inset(0 0 0 12%)" }}
                animate={{ opacity: 1, x: 0, clipPath: "inset(0 0 0 0%)" }}
                exit={reduce ? {} : { opacity: 0, x: -18 }}
                transition={{ duration: 0.46, ease: [0.22, 1, 0.36, 1] }}
                className="mt-8"
              >
                <p className="v3-mark" style={{ color: "var(--v3-periwinkle)" }}>{r.heading}</p>
                <p className="v3-lead mt-4" style={{ color: "var(--v3-navy-text)" }}>{r.coach}</p>
                <p className="v3-text mt-4" style={{ color: "var(--v3-navy-muted)" }}>{r.teach}</p>
                <p className="v3-cap mt-6 inline-flex items-center gap-2 rounded-[4px] px-3 py-2"
                   style={{ background: "rgb(38 60 219 / 0.3)", color: "var(--v3-periwinkle)" }}>
                  Next lesson for this student
                  <span className="font-semibold" style={{ color: "var(--v3-navy-text)" }}>{r.lesson}</span>
                </p>
              </motion.div>
            </AnimatePresence>
          </div>
        </div>

        <div className="v3-rule mt-16 pt-10 lg:mt-20">
          <p className="v3-section-h v3-measure" style={{ color: "var(--v3-navy-text)" }}>
            The mistake may look identical.{" "}
            <em className="italic" style={{ color: "var(--v3-gold)" }}>The lesson should not be.</em>
          </p>
          <div className="mt-6 flex flex-wrap items-center gap-3">
            <Tag kind="illustration" />
            <p className="v3-cap" style={{ color: "var(--v3-navy-muted)" }}>
              Written to show how the coaching differs. Choosing a reason here
              does not label you, and nothing on this page is a diagnosis.
            </p>
          </div>
        </div>
      </Hold>
    </Band>
  );
}
