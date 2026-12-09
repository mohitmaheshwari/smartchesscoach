import React, { useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import LiveBoard from "@/components/brand/LiveBoard";

/**
 * "Same position. Different minds."
 *
 * The behavioural argument, made on one board. Five players meet the same
 * position and choose five different moves, and the move is the window.
 *
 * HONESTY -- read before changing a word.
 *  - Labelled illustrative on the page. These are five ways a real player
 *    chooses, not a personality test and not a measured profile. The
 *    constitution forbids invented personality scores (§6) and this section
 *    produces none.
 *  - Every claim below was proved with chess.js before it was written:
 *      position: Two Knights after 1.e4 e5 2.Nf3 Nc6 3.Bc4 Nf6 4.Ng5, Black
 *        to move, legal;
 *      f7 really is attacked twice -- if it were White's turn, Nxf7 and Bxf7+
 *        are both legal;
 *      all five candidate moves are legal;
 *      after d5 and after Qe7, taking on f7 LOSES White material;
 *      after Bc5, Nxe4 and d6, taking on f7 WINS White material.
 *    Those material swings are counted, not evaluated -- no engine score is
 *    claimed anywhere.
 *  - The closing line says what the coach can actually observe today. It does
 *    not say we detect five personalities, because we do not.
 */

// 1.e4 e5 2.Nf3 Nc6 3.Bc4 Nf6 4.Ng5 -- verified legal, Black to move.
const FEN = "r1bqkb1r/pppp1ppp/2n2n2/4p1N1/2B1P3/8/PPPP1PPP/RNBQK2R b KQkq - 5 4";

const MINDS = [
  {
    key: "counter",
    label: "Hits back",
    move: "d5",
    blurb: "Does not defend. Strikes in the middle instead, and suddenly the pawn on f7 is not the story any more.",
    proof: "After this, taking on f7 costs White material.",
    coach: "This player is comfortable when it gets sharp. The work is not courage — it is checking that the counter-blow actually lands before it is played.",
    arrows: [{ from: "d7", to: "d5", tone: "primary" }],
  },
  {
    key: "attack",
    label: "Plays for the attack",
    move: "Bc5",
    blurb: "Leaves the pawn where it is and goes straight at the king. The pawn is being offered, and that is the whole idea.",
    proof: "The pawn really can be taken — that is the price of the attack, not an oversight.",
    coach: "I would never coach this player to stop looking for attacks. I would coach them to know which of their attacks is an investment and which is just a hope.",
    arrows: [{ from: "f8", to: "c5", tone: "primary" }, { from: "g5", to: "f7", tone: "warn" }],
  },
  {
    key: "grab",
    label: "Takes what looks free",
    move: "Nxe4",
    blurb: "A pawn is sitting there with nothing on it, so it goes. The question nobody asked: what is that knight on g5 doing?",
    proof: "Taking on f7 now wins material for White.",
    coach: "Not a greedy player — a fast one. The habit worth building is one beat of delay: before you take, say what the other side wanted.",
    arrows: [{ from: "f6", to: "e4", tone: "primary" }, { from: "g5", to: "f7", tone: "warn" }],
  },
  {
    key: "safe",
    label: "Keeps everything safe",
    move: "Qe7",
    blurb: "Guards the square and asks for nothing. Nothing will go wrong here. Nothing will go right either.",
    proof: "After this, taking on f7 costs White material — the defence works.",
    coach: "The defending is already good. What is missing is the other half: in every quiet position, find one thing you could be trying to win.",
    arrows: [{ from: "d8", to: "e7", tone: "primary" }],
  },
  {
    key: "autopilot",
    label: "Carries on developing",
    move: "d6",
    blurb: "A sensible move in almost any other position. Here it answers a question nobody asked.",
    proof: "Taking on f7 now wins material for White.",
    coach: "This is the one I most want to talk to. The move is not careless — it is a good habit applied to the wrong moment. That is a conversation, not a drill.",
    arrows: [{ from: "d7", to: "d6", tone: "primary" }, { from: "g5", to: "f7", tone: "warn" }],
  },
];

export default function MindsSection() {
  const reduce = useReducedMotion();
  const [key, setKey] = useState("grab");
  const mind = MINDS.find((m) => m.key === key) || MINDS[0];

  return (
    <div className="grid gap-12 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:items-start lg:gap-16">
      {/* the five minds, as type rather than as cards */}
      <div>
        <p className="text-meta font-bold uppercase tracking-[0.24em]" style={{ color: "rgb(217 182 116)" }}>
          Behavioural understanding
        </p>
        <h2 className="mt-5 font-heading text-[clamp(2.2rem,5vw,4rem)] font-semibold leading-[0.98] tracking-[-0.045em]">
          Same position.
          <span className="block" style={{ color: "rgb(var(--cg-accent-rgb))" }}>Different minds.</span>
        </h2>
        <p className="mt-6 max-w-xl text-lead leading-relaxed" style={{ color: "rgb(244 245 240 / 0.62)" }}>
          Five players, the same rating, the same board. The move each one reaches
          for is the thing a rating cannot tell you — and the thing a coach needs
          most.
        </p>

        <ul className="mt-10 border-t" style={{ borderColor: "rgb(244 245 240 / 0.12)" }}>
          {MINDS.map((m) => {
            const on = m.key === key;
            return (
              <li key={m.key} className="border-b" style={{ borderColor: "rgb(244 245 240 / 0.12)" }}>
                <button
                  type="button"
                  onClick={() => setKey(m.key)}
                  aria-pressed={on}
                  data-testid={`mind-${m.key}`}
                  className="group flex min-h-[72px] w-full items-baseline gap-4 py-4 text-left transition-colors focus:outline-none focus-visible:underline"
                >
                  <span
                    className="font-mono text-note tabular-nums transition-colors"
                    style={{ color: on ? "rgb(var(--cg-accent-rgb))" : "rgb(244 245 240 / 0.3)" }}
                  >
                    {m.move}
                  </span>
                  <span className="flex-1">
                    <span
                      className="block font-heading text-[clamp(1.1rem,2vw,1.5rem)] font-semibold tracking-[-0.02em] transition-colors"
                      style={{ color: on ? "rgb(244 245 240)" : "rgb(244 245 240 / 0.46)" }}
                    >
                      {m.label}
                    </span>
                    {on && (
                      <motion.span
                        initial={reduce ? false : { opacity: 0, y: -4 }}
                        animate={{ opacity: 1, y: 0 }}
                        className="mt-1.5 block text-note leading-relaxed"
                        style={{ color: "rgb(244 245 240 / 0.6)" }}
                      >
                        {m.blurb}
                      </motion.span>
                    )}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      {/* the board, and what the coach would do about it */}
      <div className="lg:sticky lg:top-24">
        <LiveBoard
          fen={FEN}
          moves={[mind.move]}
          ply={1}
          orientation="black"
          arrows={mind.arrows}
          glows={[{ square: "f7", tone: "gold" }]}
          showLast={false}
          light
        />
        <p className="mt-3 text-meta leading-relaxed" style={{ color: "rgb(244 245 240 / 0.4)" }}>
          f7 is attacked twice. Every one of the five moves is legal, and each
          answers that — or does not — in its own way.
        </p>

        <AnimatePresence mode="wait">
          <motion.div
            key={mind.key}
            initial={reduce ? false : { opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={reduce ? undefined : { opacity: 0, y: -8 }}
            transition={{ duration: 0.4, ease: [0.22, 1, 0.36, 1] }}
            className="mt-6 border-l-2 pl-5"
            style={{ borderColor: "rgb(var(--cg-accent-rgb))" }}
          >
            <p className="text-meta font-bold uppercase tracking-[0.18em]" style={{ color: "rgb(var(--cg-accent-rgb))" }}>
              What I would coach
            </p>
            <p className="mt-2.5 text-body leading-relaxed" style={{ color: "rgb(244 245 240 / 0.86)" }}>
              {mind.coach}
            </p>
            <p className="mt-3 font-mono text-meta" style={{ color: "rgb(217 182 116)" }}>
              {mind.proof}
            </p>
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  );
}

/** Stated under the section, so the claim stays the size of the evidence. */
export function MindsDisclosure() {
  return (
    <p className="mx-auto mt-16 max-w-3xl text-center text-note leading-relaxed" style={{ color: "rgb(244 245 240 / 0.45)" }}>
      Illustrative — five ways a real player chooses, not a personality test and
      not a score we would put on you. What the coach can genuinely see in your
      games today is the position, every legal alternative, the move you chose
      and what it cost. Why you chose it is the part only you can supply, which
      is exactly why it asks.
    </p>
  );
}
