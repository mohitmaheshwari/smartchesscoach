/* §11 Play With Coach, and §12 from puzzles to behaviour.
 *
 * Both are built around the same verified position so the page can carry one
 * idea across three rooms instead of showing three unrelated demos:
 *   4r1k1/5ppp/8/8/8/8/5PPP/3R2K1  White to move. Rd7 walks into Re1#.
 * chess.js confirms the mate. The drill 1r4k1/R4ppp/8/8/8/8/5PPP/6K1 is a
 * different position with the same back rank: Rb1 is mate immediately, h3
 * stops it.
 */
import React, { useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import LiveBoard from "@/components/brand/LiveBoard";
import { Band, Hold, MaskedLines, Mark, Rise, Tag } from "./v3shared";

const PLAY_FEN = "4r1k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1";
const DRILL_FEN = "1r4k1/R4ppp/8/8/8/8/5PPP/6K1 w - - 0 1";

/* ══════════ §11 Play With Coach ══════════ */

const MODES = [
  {
    k: "words",
    tab: "Answer in words",
    said: "“Because it's the only open file and the rook does nothing where it is.”",
    reply: "Good — that is a real reason, and it is the right instinct about open files. Now hold the move for one second and look at your own back rank before you let go of the rook.",
    teach: "You reasoned about your plan. We add the second half: their reply.",
  },
  {
    k: "choice",
    tab: "Pick an answer",
    said: "Chose: “It takes the file and I can double later.”",
    reply: "That is the plan, yes. Both of the other answers you did not pick mentioned the back rank. Look at g1 before the rook leaves the first rank.",
    teach: "A tap is enough. The coach learns as much from which answer you did not choose.",
  },
  {
    k: "board",
    tab: "Play it out",
    said: "Played the continuation on the board: Rd7, and then Black's reply.",
    reply: "You have just played it out, so you have seen it. Black's rook comes to e1 and there is no square for your king. Take the move back and find the half-second that was missing.",
    teach: "Nothing is explained until after you have seen it happen.",
  },
];

export function PlayLesson() {
  const [mode, setMode] = useState(0);
  const reduce = useReducedMotion();
  const m = MODES[mode];

  return (
    <Band tone="ivory" id="play" className="relative py-20 sm:py-28 lg:py-32">
      <span aria-hidden="true" className="pointer-events-none absolute inset-0"
            style={{ backgroundImage: "url(/art/paper.svg)", backgroundSize: "300px", opacity: 0.35, mixBlendMode: "multiply" }} />
      <Hold className="relative">
        <div className="lg:grid lg:grid-cols-[1fr_minmax(0,38%)] lg:items-end lg:gap-16">
          <div>
            <Mark>Play With Coach</Mark>
            <MaskedLines className="v3-major mt-6" style={{ color: "var(--v3-ink)" }}
                         lines={["A game can be", "a lesson, too."]} />
          </div>
          <p className="v3-lead mt-6 lg:mb-2 lg:mt-0" style={{ color: "var(--v3-body)" }}>
            You play a normal game. The coach is quiet for most of it, and then
            it is not.
          </p>
        </div>

        <div className="mt-14 lg:mt-20 lg:grid lg:grid-cols-[minmax(0,44%)_minmax(0,1fr)] lg:gap-16">
          {/* board + session objective */}
          <div>
            <LiveBoard fen={PLAY_FEN} ply={0} glows={[{ square: "g1", tone: "warn" }, { square: "e8", tone: "cool" }]}
                       light className="mx-auto w-full max-w-[420px] lg:max-w-none" />
            <div className="mx-auto mt-6 max-w-[420px] lg:max-w-none">
              <div className="v3-rule pt-5">
                <p className="v3-mark" style={{ color: "var(--v3-muted)" }}>This session</p>
                <p className="v3-lead mt-2" style={{ color: "var(--v3-ink)" }}>Check their reply before you commit.</p>
                <p className="v3-cap mt-2" style={{ color: "var(--v3-muted)" }}>
                  One objective. Set from your last four games, not from a menu.
                </p>
              </div>
            </div>
          </div>

          {/* the session, as a score rather than a chat window */}
          <div className="mt-12 lg:mt-0">
            {/* the silence */}
            <div className="flex items-center gap-4">
              <div aria-hidden="true" className="flex flex-1 items-end gap-[3px]">
                {Array.from({ length: 22 }).map((_, i) => (
                  <span key={i} className="flex-1 rounded-[1px]"
                        style={{ height: i === 21 ? 26 : 9, background: i === 21 ? "var(--v3-cobalt)" : "rgb(23 28 38 / 0.14)" }} />
                ))}
              </div>
            </div>
            <p className="v3-cap mt-3" style={{ color: "var(--v3-muted)" }}>
              Twenty-one moves. The coach said nothing for any of them.
            </p>

            <div className="mt-9">
              <p className="v3-mark" style={{ color: "var(--v3-cobalt)" }}>Move 22 — it speaks</p>
              <p className="v3-feature-h v3-measure mt-4" style={{ color: "var(--v3-ink)" }}>
                “Before you play that rook — what does Black do next?”
              </p>
            </div>

            {/* three ways to answer */}
            <div className="mt-9">
              <p className="v3-mark" style={{ color: "var(--v3-muted)" }}>How you answer</p>
              <div role="tablist" aria-label="Ways to answer the coach" className="mt-3 flex flex-wrap gap-px"
                   style={{ background: "var(--v3-border)" }}>
                {MODES.map((x, i) => (
                  <button key={x.k} type="button" role="tab" aria-selected={i === mode}
                          data-testid={`play-mode-${x.k}`} onClick={() => setMode(i)}
                          className="v3-ui min-h-[48px] flex-1 px-4 font-semibold transition-colors"
                          style={{
                            background: i === mode ? "var(--v3-cobalt)" : "var(--v3-ivory)",
                            color: i === mode ? "var(--v3-white)" : "var(--v3-body)",
                          }}>
                    {x.tab}
                  </button>
                ))}
              </div>

              <AnimatePresence mode="wait">
                <motion.div key={m.k}
                            initial={reduce ? false : { opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
                            exit={reduce ? {} : { opacity: 0, y: -8 }} transition={{ duration: 0.38, ease: [0.22, 1, 0.36, 1] }}
                            className="mt-7">
                  <p className="v3-text" style={{ color: "var(--v3-muted)" }}>You</p>
                  <p className="v3-lead mt-1" style={{ color: "var(--v3-ink)" }}>{m.said}</p>
                  <div className="mt-6 rounded-[12px] px-5 py-4"
                       style={{ background: "var(--v3-brand-surface)", borderLeft: "3px solid var(--v3-cobalt)" }}>
                    <p className="v3-text" style={{ color: "var(--v3-ink)" }}>{m.reply}</p>
                  </div>
                  <p className="v3-cap mt-3" style={{ color: "var(--v3-muted)" }}>{m.teach}</p>
                </motion.div>
              </AnimatePresence>
            </div>
          </div>
        </div>

        <div className="v3-rule mt-16 pt-10">
          <p className="v3-section-h v3-measure" style={{ color: "var(--v3-ink)" }}>
            A good coach knows when to speak —{" "}
            <em className="italic" style={{ color: "var(--v3-cobalt)" }}>and when to let you think.</em>
          </p>
          <div className="mt-6 flex flex-wrap items-center gap-3">
            <Tag kind="restricted" />
            <p className="v3-cap v3-measure" style={{ color: "var(--v3-muted)" }}>
              Playing a full game against the coach is open to everyone today.
              Answering it in your own words, as above, is a pilot running on a
              single account and is not something a new visitor can switch on.
            </p>
          </div>
        </div>
      </Hold>
    </Band>
  );
}

/* ══════════ §12 From personalised puzzles to behaviour improvement ══════════ */

const THREAD = [
  {
    k: "notice",
    when: "In a game you already played",
    fen: PLAY_FEN, moves: ["Rd7", "Re1#"], ply: 2,
    glows: [{ square: "e1", tone: "warn" }],
    title: "A decision, not a blunder",
    body: "The rook went to the open file and the game ended two moves later. The coach does not file this under “tactics”. It files it under what you did not check.",
    kind: "Noticed",
  },
  {
    k: "practise",
    when: "Four days later",
    fen: DRILL_FEN, moves: ["h3"], ply: 0,
    glows: [{ square: "g1", tone: "cool" }, { square: "b8", tone: "warn" }],
    title: "A different board, the same hole",
    body: "Not the position you lost — a new one with the same weakness, so you cannot answer it from memory. You find it, with the coach having set it up and asked.",
    kind: "Found when asked",
  },
  {
    k: "apply",
    when: "In your next real game",
    fen: PLAY_FEN, moves: ["h3"], ply: 1,
    glows: [{ square: "h3", tone: "primary" }],
    title: "Nobody asked this time",
    body: "Same shape, live game, no prompt. You spent one move making a square for your king before anything was wrong. This is the only step that counts as learning.",
    kind: "Found unprompted",
  },
];

export function BeyondPuzzles() {
  return (
    <Band tone="periwinkle" id="loop" className="py-20 sm:py-28 lg:py-32">
      <Hold>
        <div className="max-w-[820px]">
          <Mark>The loop</Mark>
          <MaskedLines className="v3-major mt-6" style={{ color: "var(--v3-ink)" }}
                       lines={["Personalised puzzles", "are only the beginning."]} />
          <p className="v3-lead mt-7" style={{ color: "var(--v3-body)" }}>
            Plenty of products will make puzzles out of your mistakes. The
            question is what happens on the third board.
          </p>
        </div>

        {/* one thread, three boards on it, deliberately not level with
            each other — the middle one sits lower so the eye travels */}
        <div className="relative mt-16 lg:mt-24">
          <span aria-hidden="true" className="absolute left-0 right-0 top-[120px] hidden h-px lg:block"
                style={{ background: "linear-gradient(90deg, rgb(38 60 219 / 0), rgb(38 60 219 / 0.45) 12%, rgb(38 60 219 / 0.45) 88%, rgb(38 60 219 / 0))" }} />
          <ol className="grid gap-12 lg:grid-cols-3 lg:gap-10">
            {THREAD.map((t, i) => (
              <Rise key={t.k} delay={i * 0.12}>
                <li className={i === 1 ? "lg:pt-16" : i === 2 ? "lg:pt-8" : ""}>
                  <p className="v3-mark" style={{ color: "var(--v3-cobalt)" }}>{t.when}</p>
                  <div className="relative mt-5">
                    <LiveBoard fen={t.fen} moves={t.moves} ply={t.ply} glows={t.glows} light
                               className="w-full max-w-[330px]" />
                  </div>
                  <p className="v3-cap mt-4 inline-block rounded-[4px] px-2 py-1 font-semibold"
                     style={{
                       background: i === 2 ? "rgb(20 125 100 / 0.14)" : "rgb(23 28 38 / 0.07)",
                       color: i === 2 ? "var(--v3-positive)" : "var(--v3-muted)",
                     }}>
                    {t.kind}
                  </p>
                  <h3 className="v3-feature-h mt-4" style={{ color: "var(--v3-ink)" }}>{t.title}</h3>
                  <p className="v3-text mt-3" style={{ color: "var(--v3-body)" }}>{t.body}</p>
                </li>
              </Rise>
            ))}
          </ol>
        </div>

        <div className="v3-rule mt-16 pt-10" style={{ borderTopColor: "rgb(38 60 219 / 0.25)" }}>
          <p className="v3-section-h v3-measure" style={{ color: "var(--v3-ink)" }}>
            The goal isn't another solved puzzle.{" "}
            <em className="italic" style={{ color: "var(--v3-cobalt)" }}>It's a better decision in your next game.</em>
          </p>
          <div className="mt-6 flex flex-wrap items-center gap-3">
            <Tag kind="illustration" />
            <p className="v3-cap v3-measure" style={{ color: "var(--v3-muted)" }}>
              Three legal positions showing how one idea travels. Solving something
              the coach set up for you and finding it yourself in a live game are
              counted as different things, and only the second one closes a habit.
            </p>
          </div>
        </div>
      </Hold>
    </Band>
  );
}
