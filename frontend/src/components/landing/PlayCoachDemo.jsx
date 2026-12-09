import React, { useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Hand, Keyboard, MousePointerClick, RotateCcw } from "lucide-react";
import LiveBoard from "@/components/brand/LiveBoard";

/**
 * Play With Coach -- the coach watches, notices, asks, and teaches to YOUR
 * answer.
 *
 * The argument: the same wrong move gets three different lessons, because
 * three different things went wrong inside three different heads. The visitor
 * supplies the reason and the teaching changes under them.
 *
 * WHAT IS REAL, AND WHAT IS NOT
 *  - Playing a game with the coach watching is open to every account
 *    (/play-with-coach, App.js:794).
 *  - The back-and-forth below -- you explain, it teaches to the explanation --
 *    is the coaching conversation, and that is behind an env master switch AND
 *    a per-user flag (backend/routes/coaching_conversation.py:10). Closed
 *    pilot. The page says so.
 *  - The three ways to answer are not invented for this page. The conversation
 *    defines input_mode as "board" | "text" | "options" | "none"
 *    (backend/services/coaching_conversation.py:411) and the panel renders each
 *    of them (frontend/src/components/review/CoachingConversationPanel.jsx:73).
 *    All three are built; all three are inside the pilot.
 *  - This demo itself is written coaching on a fixed position. Not an LLM call,
 *    and it does not pretend to be one.
 *
 * CHESS, PROVED with chess.js before the copy was written:
 *   FEN legal, White to move.
 *   Rd7 is legal, and after it Re1 is legal AND IS CHECKMATE.
 *   The complete set of White moves that allow mate next move is
 *     Rd2, Rd3, Rd4, Rd5, Rd6, Rd7, Re1 -- so even contesting the file with
 *     Re1 loses, to Rxe1#.
 *   After h3 first, Re1 is no longer mate.
 *   No evaluation number is shown anywhere: we have no engine reading for this
 *   position, so printing one would be an invention.
 */

const FEN = "4r1k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1";
const LINE = ["Rd7", "Re1#"];

const ANSWERS = [
  {
    key: "unseen",
    choice: "I didn't really look at their rook.",
    aside: "Most common",
    heading: "Then the work is not calculation. It is one question.",
    body: "Nothing was wrong with your calculation — you never started it, because the position never asked you to. Their rook had been sitting on e8 doing one job the whole game. One habit, for your next game: before you choose your move, say what their last move was for.",
    close: "That single question would have saved this game, and it costs you two seconds.",
  },
  {
    key: "covered",
    choice: "I saw it, but I thought my back rank was covered.",
    aside: "Half-right",
    heading: "It was covered. By the rook you just moved.",
    body: "You were right about the danger and right that something was holding it — you were one step behind on which thing. The rook on d1 was the entire defence, so the moment it leaves the first rank the mate is on. Worth knowing: going to e1 to contest the file loses as well, because the rook is simply taken, with mate.",
    close: "The fix is small. When you move a piece, ask what it was doing before you moved it.",
  },
  {
    key: "seventh",
    choice: "I wanted the seventh rank.",
    aside: "Right plan, wrong order",
    heading: "The plan was not wrong. The order was.",
    body: "A rook on the seventh is exactly what you should be playing for, and I would rather coach a player who goes for it than one who shuffles. But the seventh rank was still going to be there in one move. Give your own king a square to breathe first, and the same idea works — after that, their rook arriving on the first rank is not mate at all.",
    close: "When a plan is good and a danger is live, deal with the danger. The plan waits.",
  },
];

const MODES = [
  { icon: Keyboard, label: "Type it", note: "say what you were thinking, in your own words" },
  { icon: MousePointerClick, label: "Pick it", note: "choose from answers written for this position" },
  { icon: Hand, label: "Play it", note: "put the continuation you meant on the board" },
];

export default function PlayCoachDemo() {
  const reduce = useReducedMotion();
  const [picked, setPicked] = useState(null);
  const answer = ANSWERS.find((a) => a.key === picked) || null;

  return (
    <div className="grid gap-10 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] lg:items-start lg:gap-16">
      <div className="lg:sticky lg:top-24">
        <LiveBoard
          fen={FEN}
          moves={LINE}
          ply={answer ? 2 : 1}
          arrows={answer ? [{ from: "e8", to: "e1", tone: "warn" }] : [{ from: "d1", to: "d7", tone: "ghost" }]}
          glows={answer ? [{ square: "g1", tone: "warn" }] : [{ square: "e8", tone: "gold" }]}
          light
        />
        <p className="mt-4 text-note leading-relaxed" style={{ color: "rgb(244 245 240 / 0.5)" }}>
          {answer
            ? "Re1 is mate. Nothing can take the rook, and your king has no square to go to."
            : "You have just played Rd7, taking the seventh rank. Their rook has been sitting on e8 all game."}
        </p>

        <div className="mt-7 border-t pt-6" style={{ borderColor: "rgb(244 245 240 / 0.12)" }}>
          <p className="text-meta font-bold uppercase tracking-[0.18em]" style={{ color: "rgb(244 245 240 / 0.4)" }}>
            Three ways to answer the coach
          </p>
          <ul className="mt-4 space-y-3">
            {MODES.map((m) => (
              <li key={m.label} className="flex items-start gap-3">
                <m.icon className="mt-0.5 h-4 w-4 shrink-0" style={{ color: "rgb(217 182 116)" }} aria-hidden="true" />
                <span className="text-note leading-snug" style={{ color: "rgb(244 245 240 / 0.66)" }}>
                  <strong style={{ color: "rgb(244 245 240 / 0.9)" }}>{m.label}</strong> — {m.note}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-meta leading-relaxed" style={{ color: "rgb(244 245 240 / 0.38)" }}>
            All three are built. All three sit inside the closed pilot today.
            Here, you can use the middle one.
          </p>
        </div>
      </div>

      <div>
        <p className="text-meta font-bold uppercase tracking-[0.24em]" style={{ color: "rgb(217 182 116)" }}>
          Play with the coach
        </p>
        <h2 className="mt-5 font-heading text-[clamp(2.2rem,5vw,4rem)] font-semibold leading-[0.98] tracking-[-0.045em]">
          It doesn't correct you.
          <span className="block" style={{ color: "rgb(var(--cg-accent-rgb))" }}>It asks you first.</span>
        </h2>
        <p className="mt-6 max-w-xl text-lead leading-relaxed" style={{ color: "rgb(244 245 240 / 0.62)" }}>
          An engine would print the move and move on. A coach wants to know what
          you saw — because the lesson lives in your answer, not in the position.
        </p>

        <p className="mt-9 text-[clamp(1.15rem,2.1vw,1.5rem)] font-semibold leading-snug" style={{ color: "rgb(244 245 240)" }}>
          “Before I show you anything — what was their rook on e8 doing?”
        </p>

        <div className="mt-6 flex flex-col">
          {ANSWERS.map((a) => {
            const on = picked === a.key;
            return (
              <button
                key={a.key}
                type="button"
                onClick={() => setPicked(a.key)}
                aria-pressed={on}
                data-testid={`play-answer-${a.key}`}
                className="group flex min-h-[64px] w-full items-center justify-between gap-4 border-b py-4 text-left transition-colors focus:outline-none focus-visible:underline"
                style={{ borderColor: "rgb(244 245 240 / 0.12)" }}
              >
                <span
                  className="text-body font-semibold leading-snug transition-colors"
                  style={{ color: on ? "rgb(var(--cg-accent-rgb))" : "rgb(244 245 240 / 0.78)" }}
                >
                  {a.choice}
                </span>
                <span
                  className="shrink-0 text-meta font-bold uppercase tracking-[0.14em]"
                  style={{ color: on ? "rgb(var(--cg-accent-rgb))" : "rgb(244 245 240 / 0.3)" }}
                >
                  {a.aside}
                </span>
              </button>
            );
          })}
        </div>

        <div className="min-h-[268px]">
          <AnimatePresence mode="wait">
            {answer ? (
              <motion.div
                key={answer.key}
                initial={reduce ? false : { opacity: 0, y: 14 }}
                animate={{ opacity: 1, y: 0 }}
                exit={reduce ? undefined : { opacity: 0, y: -8 }}
                transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
                className="mt-8 border-l-2 pl-6"
                style={{ borderColor: "rgb(var(--cg-accent-rgb))" }}
              >
                <p className="flex items-center gap-2 text-meta font-bold uppercase tracking-[0.18em]" style={{ color: "rgb(var(--cg-accent-rgb))" }}>
                  <img src="/pieces/white-knight.svg" alt="" aria-hidden="true" className="h-4 w-4" />
                  Your coach
                </p>
                <p className="mt-3 text-[clamp(1.05rem,1.8vw,1.3rem)] font-semibold leading-snug" style={{ color: "rgb(244 245 240)" }}>
                  {answer.heading}
                </p>
                <p className="mt-3 text-note leading-relaxed" style={{ color: "rgb(244 245 240 / 0.7)" }}>
                  {answer.body}
                </p>
                <p className="mt-4 text-note font-semibold leading-relaxed" style={{ color: "rgb(244 245 240 / 0.9)" }}>
                  {answer.close}
                </p>
                <button
                  type="button"
                  onClick={() => setPicked(null)}
                  className="mt-5 inline-flex min-h-[44px] items-center gap-2 text-note font-semibold focus:outline-none focus-visible:underline"
                  style={{ color: "rgb(244 245 240 / 0.52)" }}
                >
                  <RotateCcw className="h-4 w-4" aria-hidden="true" />
                  Answer differently
                </button>
              </motion.div>
            ) : (
              <motion.p
                key="idle"
                initial={reduce ? false : { opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={reduce ? undefined : { opacity: 0 }}
                className="mt-8 border-l-2 pl-6 text-note leading-relaxed"
                style={{ borderColor: "rgb(244 245 240 / 0.14)", color: "rgb(244 245 240 / 0.46)" }}
              >
                Same position. Same losing move. Three different lessons — because
                the reason is the thing worth teaching, and only you know it.
              </motion.p>
            )}
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
}
