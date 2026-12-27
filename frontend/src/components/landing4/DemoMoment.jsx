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
      className="lc-on-white overflow-hidden rounded-[14px]"
      style={{
        background: "var(--lc-white)",
        border: "1px solid rgb(255 255 255 / 0.18)",
        boxShadow: "0 40px 70px -32px rgb(0 0 0 / 0.5)",
      }}
    >
      <header
        className="flex items-center justify-between gap-3 px-5 py-3"
        style={{ borderBottom: "1px solid var(--lc-line)" }}
      >
        <span className="flex items-center gap-2.5">
          <img src="/pieces/white-knight.svg" alt="" aria-hidden="true"
               className="lc-mark h-5 w-5" />
          <span className="leading-tight">
            <span className="block text-note font-bold">Your coach</span>
            <span className="lc-lede block text-meta">Threat awareness</span>
          </span>
        </span>
        <span className="lc-mock-label">Demo</span>
      </header>

      <div className="grid gap-5 p-5 md:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)] md:gap-6">
        <div className="lc-board">
          <HeroBoard
            fen={DEMO_FEN}
            arrow={false}
            caption={null}
            plain
            highlight={right ? ["h4", "d6", "h2"] : ["h4", "d6"]}
          />
          <p className="lc-lede mt-2.5 flex items-center justify-between text-meta">
            <span className="flex items-center gap-1.5">
              <span aria-hidden="true" className="inline-block h-2 w-2 rounded-full"
                    style={{ background: "var(--lc-white)", border: "1px solid var(--lc-muted)" }} />
              White to move
            </span>
            <span>Sample position</span>
          </p>
        </div>

        <div className="flex flex-col">
          <p className="lc-mock-label">Your coach</p>
          <p className="lc-display lc-h3 mt-2">
            Before you make your move, what is Black threatening?
          </p>
          <p className="lc-lede mt-2.5 text-note">
            Look at the queen and the bishop. Which square are they both
            attacking?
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
                  className="min-h-[42px] min-w-[64px] rounded-[7px] px-4 text-sm font-semibold transition-colors focus:outline-none focus-visible:ring-2"
                  style={{
                    background: isPicked
                      ? isAnswer ? "var(--lc-green)" : "var(--lc-warm)"
                      : "var(--lc-cream)",
                    color: isPicked && isAnswer ? "var(--lc-white)" : "var(--lc-ink)",
                    border: `1px solid ${
                      isPicked
                        ? isAnswer ? "var(--lc-green)" : "var(--lc-warm-line)"
                        : "var(--lc-line)"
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
              initial={reduce ? false : { opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
              className="mt-4 rounded-[9px] px-4 py-3 text-sm"
              style={{
                background: "var(--lc-cream)",
                border: "1px solid var(--lc-line)",
                color: "var(--lc-ink)",
                lineHeight: 1.65,
              }}
            >
              {chosen.reply}
            </motion.p>
          )}
        </div>
      </div>
    </div>
  );
}
