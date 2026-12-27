import { useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import HeroBoard from "@/components/brand/HeroBoard";

/**
 * One coaching moment, playable by a stranger who has not signed in.
 *
 * THE POSITION IS REAL AND PROVED, not drawn to look convincing.
 * backend/scripts/verify_landing_demo_position.py checks all of this with
 * python-chess and Stockfish, and every check passes:
 *
 *   - legal, White to move, nobody in check, material even
 *   - the black queen on h4 and the bishop on d6 BOTH attack h2 -- the answer
 *   - f2 is attacked by the queen only, e5 by the bishop only, so both wrong
 *     answers are wrong for a real reason rather than being far away
 *   - if White does nothing, Qxh2 is mate; the engine agrees, mate in one
 *   - White is not lost: the engine's best move is Qxd6 and White stands well
 *
 * If the position is ever edited, re-run that script. A board that lies on the
 * landing page is worse than no board.
 */
export const DEMO_FEN = "r4rk1/pp3ppp/2pb1n2/8/7q/2N5/PPP1BPPP/R2Q1RK1 w - - 0 1";
export const DEMO_ANSWER = "h2";

const OPTIONS = [
  {
    square: "h2",
    reply:
      "That is it. The queen comes down the h-file and the bishop looks along the long diagonal, and h2 is where the two lines cross. If White plays something else, Qxh2 is mate.",
  },
  {
    square: "f2",
    reply:
      "Close. The queen does hit f2, through g3. But the bishop on d6 is looking at e5, f4, g3, h2 -- it never reaches f2. One attacker is not the same as two.",
  },
  {
    square: "e5",
    reply:
      "Close. The bishop does hit e5. But the queen on h4 cannot reach it: from h4 she sees along the rank, the file, and the diagonals through g3 and g5. So e5 has one attacker, not two.",
  },
];

export default function DemoMoment() {
  const reduce = useReducedMotion();
  const [picked, setPicked] = useState(null);
  const chosen = OPTIONS.find((o) => o.square === picked) || null;
  const right = picked === DEMO_ANSWER;

  return (
    <div
      className="mx-auto w-full max-w-md overflow-hidden rounded-[22px]"
      style={{
        background: "rgb(9 24 19 / 0.78)",
        border: "1px solid rgb(255 255 255 / 0.1)",
        boxShadow: "0 40px 80px -30px rgb(0 0 0 / 0.8)",
      }}
    >
      <header className="flex items-center justify-between gap-3 border-b border-white/10 px-5 py-4">
        <span className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.18em] text-[#7EE7C2]">
          <img src="/pieces/white-knight.svg" alt="" aria-hidden="true" className="h-4 w-4" />
          Your coach
        </span>
        <span className="text-xs font-semibold uppercase tracking-[0.18em] text-white/40">
          Demo
        </span>
      </header>

      <div className="px-5 pt-5">
        <HeroBoard
          fen={DEMO_FEN}
          arrow={false}
          caption={null}
          highlight={right ? ["h4", "d6", "h2"] : ["h4", "d6"]}
        />
        <p className="mt-3 text-center text-xs font-medium uppercase tracking-[0.16em] text-white/40">
          White to move
        </p>
      </div>

      <div className="px-5 pb-5 pt-4">
        <p className="text-sm font-semibold leading-relaxed text-white sm:text-base">
          Before you move, what is Black threatening? Look at the queen and the
          bishop. Which square are they both attacking?
        </p>

        <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Choose a square">
          {OPTIONS.map((option) => {
            const isPicked = picked === option.square;
            const isAnswer = option.square === DEMO_ANSWER;
            return (
              <button
                key={option.square}
                type="button"
                data-testid={`demo-option-${option.square}`}
                aria-pressed={isPicked}
                onClick={() => setPicked(option.square)}
                className="min-h-[44px] min-w-[72px] rounded-full px-5 text-sm font-bold transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-[#7EE7C2]"
                style={{
                  background: isPicked
                    ? isAnswer ? "#7EE7C2" : "rgb(255 128 102 / 0.18)"
                    : "rgb(255 255 255 / 0.07)",
                  color: isPicked && isAnswer ? "#071411" : "rgb(255 255 255 / 0.85)",
                  border: `1px solid ${
                    isPicked
                      ? isAnswer ? "#7EE7C2" : "rgb(255 128 102 / 0.55)"
                      : "rgb(255 255 255 / 0.14)"
                  }`,
                }}
              >
                {option.square}
              </button>
            );
          })}
        </div>

        {chosen && (
          <motion.p
            key={chosen.square}
            data-testid="demo-reply"
            initial={reduce ? false : { opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
            className="mt-4 rounded-2xl px-4 py-3 text-sm leading-relaxed text-white/80"
            style={{
              background: "rgb(255 255 255 / 0.05)",
              border: "1px solid rgb(255 255 255 / 0.1)",
            }}
          >
            {chosen.reply}
          </motion.p>
        )}
      </div>
    </div>
  );
}
