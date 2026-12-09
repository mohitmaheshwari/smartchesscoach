import React, { useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { RotateCcw } from "lucide-react";
import BoardScene from "@/components/brand/BoardScene";

/**
 * The interactive coaching demonstration.
 *
 * The point it has to make: an engine answers the position, a coach answers the
 * *person*. Three visitors can miss the same move for three different reasons,
 * and each reason needs a different lesson. So the visitor picks their reason
 * and the teaching changes under them.
 *
 * ----------------------------------------------------------------------------
 * HONESTY NOTES -- read before editing a word of the copy below.
 *
 * 1. This is written coaching on a fixed teaching position. It is NOT the live
 *    coach and it is NOT an LLM call. The chip on the panel says so, in plain
 *    words, where the visitor will read it.
 * 2. Every chess claim here was proved mechanically, not asserted. The script
 *    is in the commit message; what it established on this position:
 *      - the FEN is legal, White to move;
 *      - Nf6+ is legal and is check;
 *      - Black has exactly three legal replies -- Kh8, Kg7, Kf8 -- so nothing
 *        captures or blocks on f6, and every one of the three loses the queen
 *        to a capture on the next move;
 *      - Ng5 is legal, and after it Black has many replies that keep the queen.
 *    Those are the only facts the coaching text leans on.
 * 3. No evaluation number appears anywhere. We have no Stockfish reading for
 *    this position in this session, so printing "-2.8" would be an invention.
 *    The engine panel shows what an engine gives you that a coach does not: the
 *    move, and nothing about you.
 * ----------------------------------------------------------------------------
 */

// Legal, White to move. Verified with chess.js.
export const DEMO_FEN = "6k1/3q1p1p/6p1/8/4N3/8/5PPP/6K1 w - - 0 1";

const STUDENTS = [
  {
    key: "unseen",
    choice: "I didn't see anything here.",
    aside: "Most common",
    heading: "Then the work is the first look, not the calculation.",
    body:
      "You did not miss this because you calculate badly. You missed it because the knight never got asked a question. Your knight on e4 already touches f6 — it did before you started thinking. One habit, for your next game: before you move a piece, say out loud what it reaches from the square it is standing on.",
    close: "That is the lesson I would set you. Not harder puzzles — a louder first look.",
    arrow: { from: "e4", to: "f6" },
  },
  {
    key: "defended",
    choice: "I saw Nf6+, but I thought a pawn could take it.",
    aside: "Half-right",
    heading: "Your instinct was right. Trust it harder.",
    body:
      "You checked whether the square was defended before you committed. That is the habit good players have and most players your rating do not. The defender you were picturing is a pawn on g7 — and in this position it is on g6 instead. Nothing reaches f6: not the pawn, not the queen, not the king.",
    close: "So the fix is not a new skill. It is finishing the check you already started.",
    arrow: { from: "e4", to: "f6" },
  },
  {
    key: "attacking",
    choice: "I wanted to attack, so I played Ng5 to hit f7.",
    aside: "Right plan, wrong order",
    heading: "The plan was not wrong. The order was.",
    body:
      "Ng5 keeps your attack alive, and I would rather coach a player who looks for attacks than one who waits. But Ng5 hands Black a free move, and the queen simply walks away. Nf6+ asks first: Black has only king moves, and every one of them loses the queen.",
    close: "When you have a forcing move and an attacking move, look at the forcing one first.",
    arrow: { from: "e4", to: "f6" },
  },
];

export default function CoachingDemo() {
  const reduce = useReducedMotion();
  const [picked, setPicked] = useState(null);
  const student = STUDENTS.find((s) => s.key === picked) || null;

  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(0,0.92fr)_minmax(0,1.08fr)] lg:items-start lg:gap-12">
      {/* the board */}
      <div className="lg:sticky lg:top-24">
        <BoardScene
          fen={DEMO_FEN}
          from={student ? student.arrow.from : null}
          to={student ? student.arrow.to : null}
          tilt={0}
          glow={false}
          playMove={false}
          arrowDelay={0.12}
        />
        <p className="mt-4 text-note leading-relaxed" style={{ color: "rgb(244 245 240 / 0.52)" }}>
          White to move, a queen down for a knight. There is one move that wins it
          straight back — and three different reasons a player misses it.
        </p>
      </div>

      {/* the coaching */}
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <span
            className="rounded-full px-3 py-1 text-meta font-bold uppercase tracking-[0.16em]"
            style={{
              background: "rgb(217 182 116 / 0.12)",
              color: "rgb(217 182 116)",
              border: "1px solid rgb(217 182 116 / 0.3)",
            }}
          >
            Illustrative demo
          </span>
          <span className="text-meta" style={{ color: "rgb(244 245 240 / 0.45)" }}>
            Written coaching on a fixed position — not the live coach.
          </span>
        </div>

        {/* what an engine gives you */}
        <div
          className="mt-6 rounded-[14px] p-4"
          style={{ background: "rgb(244 245 240 / 0.04)", border: "1px solid rgb(244 245 240 / 0.09)" }}
        >
          <p className="text-meta font-bold uppercase tracking-[0.18em]" style={{ color: "rgb(244 245 240 / 0.4)" }}>
            What an engine tells you
          </p>
          <p className="mt-2 font-mono text-note" style={{ color: "rgb(217 182 116)" }}>
            you played Ng5 &nbsp;·&nbsp; best move Nf6+
          </p>
          <p className="mt-2 text-note leading-relaxed" style={{ color: "rgb(244 245 240 / 0.55)" }}>
            True, complete, and it has told you nothing about yourself. Three players
            who all played Ng5 get this identical line.
          </p>
        </div>

        {/* the coach's question */}
        <p
          className="mt-7 text-lead font-semibold leading-snug"
          style={{ color: "rgb(244 245 240)" }}
        >
          “Before we look at the alternatives — what were you expecting Black to do?”
        </p>
        <p className="mt-2 text-note" style={{ color: "rgb(244 245 240 / 0.5)" }}>
          Pick the answer closest to yours.
        </p>

        <div className="mt-5 flex flex-col gap-3">
          {STUDENTS.map((s) => {
            const active = picked === s.key;
            return (
              <button
                key={s.key}
                type="button"
                onClick={() => setPicked(s.key)}
                aria-pressed={active}
                data-testid={`demo-answer-${s.key}`}
                className="group flex min-h-[56px] w-full items-center justify-between gap-3 rounded-[13px] px-4 py-3 text-left transition-colors focus:outline-none focus-visible:ring-2"
                style={{
                  background: active ? "rgb(var(--cg-accent-rgb) / 0.16)" : "rgb(244 245 240 / 0.04)",
                  border: active
                    ? "1px solid rgb(var(--cg-accent-rgb) / 0.55)"
                    : "1px solid rgb(244 245 240 / 0.1)",
                  color: "rgb(244 245 240 / 0.9)",
                  ["--tw-ring-color"]: "rgb(var(--cg-accent-rgb))",
                }}
              >
                <span className="text-note font-semibold leading-snug">{s.choice}</span>
                <span
                  className="shrink-0 text-meta font-bold uppercase tracking-[0.14em]"
                  style={{ color: active ? "rgb(var(--cg-accent-rgb))" : "rgb(244 245 240 / 0.34)" }}
                >
                  {s.aside}
                </span>
              </button>
            );
          })}
        </div>

        <AnimatePresence mode="wait">
          {student && (
            <motion.div
              key={student.key}
              initial={reduce ? false : { opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0 }}
              exit={reduce ? undefined : { opacity: 0, y: -8 }}
              transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}
              className="mt-6 rounded-[16px] p-5 sm:p-6"
              style={{
                background: "rgb(20 34 30 / 0.85)",
                border: "1px solid rgb(var(--cg-accent-rgb) / 0.3)",
                boxShadow: "0 26px 56px -24px rgb(0 0 0 / 0.75)",
              }}
            >
              <p
                className="flex items-center gap-2 text-meta font-bold uppercase tracking-[0.18em]"
                style={{ color: "rgb(var(--cg-accent-rgb))" }}
              >
                <img src="/pieces/white-knight.svg" alt="" aria-hidden="true" className="h-4 w-4" />
                Your coach
              </p>
              <p className="mt-3 text-body font-semibold leading-snug" style={{ color: "rgb(244 245 240)" }}>
                {student.heading}
              </p>
              <p className="mt-3 text-note leading-relaxed" style={{ color: "rgb(244 245 240 / 0.72)" }}>
                {student.body}
              </p>
              <p
                className="mt-4 border-t pt-4 text-note font-semibold leading-relaxed"
                style={{ borderColor: "rgb(244 245 240 / 0.12)", color: "rgb(244 245 240 / 0.88)" }}
              >
                {student.close}
              </p>
              <button
                type="button"
                onClick={() => setPicked(null)}
                className="mt-5 inline-flex min-h-[44px] items-center gap-2 text-note font-semibold focus:outline-none focus-visible:underline"
                style={{ color: "rgb(244 245 240 / 0.55)" }}
              >
                <RotateCcw className="h-4 w-4" aria-hidden="true" />
                Try a different answer
              </button>
            </motion.div>
          )}
        </AnimatePresence>

        {!student && (
          <p className="mt-6 text-note leading-relaxed" style={{ color: "rgb(244 245 240 / 0.45)" }}>
            Same position. Same wrong move. Three different lessons — because the
            reason is the thing worth teaching, and only you know it.
          </p>
        )}
      </div>
    </div>
  );
}
