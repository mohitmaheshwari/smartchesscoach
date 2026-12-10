/**
 * Home as a conversation (COACH_KNOWS_THE_PERSON.md, 10 Dec).
 *
 * Not a page of panels. One column, one thing at a time: the coach says a
 * sentence or two, the board shows a moment from this student's own game,
 * they move or answer, the coach replies and goes on.
 *
 * Three rules this file exists to keep:
 *   - No cards, no headings over boxes, no grid of buttons. A turn is words
 *     on the page, or a board, or a question. Nothing is in a box.
 *   - The coach never says "you panic" or "you're overconfident". It says
 *     what it saw, with the clock and the score, and then asks. Every word
 *     here comes from the server; this file writes none of them.
 *   - The newest turn is the only one that asks anything. Earlier turns stay
 *     above it, quieter, so the talk reads as a talk.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";

import LichessBoard from "@/components/LichessBoard";
import { API } from "@/App";

const EASE = [0.22, 1, 0.36, 1];

function Turn({ children, delay = 0, dim = false }) {
  const reduce = useReducedMotion();
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: 10 }}
      animate={{ opacity: dim ? 0.55 : 1, y: 0 }}
      transition={{ duration: 0.45, delay: reduce ? 0 : delay, ease: EASE }}
      className="mt-7 first:mt-0 sm:mt-9"
    >
      {children}
    </motion.div>
  );
}

/* The coach speaking. The mark appears once, beside the first line, so a
   run of sentences reads as one person talking rather than a feed. */
function Said({ lines, lead }) {
  return (
    <div className="flex gap-3">
      <img
        src="/chessguru-logo.svg"
        alt=""
        className={`mt-1 h-6 w-6 shrink-0 ${lead ? "" : "invisible"}`}
      />
      <div className="min-w-0 space-y-3">
        {(lines || []).map((line) => (
          <p
            key={line}
            className="cg-editorial max-w-[38ch] text-lead leading-relaxed text-foreground"
          >
            {line}
          </p>
        ))}
      </div>
    </div>
  );
}

/* A moment out of their own game. `note` is the coach's one line under the
   board -- the clock and the score in its own words, never ours. */
function Moment({ turn, onMove, canMove }) {
  const [shown, setShown] = useState(0);
  const views = useMemo(() => [turn, ...(turn.alternates || [])], [turn]);
  const view = views[Math.min(shown, views.length - 1)];

  return (
    <div className="pl-9">
      <div className="experience-board-stage w-full max-w-[21rem] sm:max-w-[30rem]">
        <LichessBoard
          key={`${turn.id}-${shown}`}
          fen={view.fen}
          orientation={view.orientation === "black" ? "black" : "white"}
          lastMove={view.last_move || undefined}
          arrows={view.arrows || []}
          vividArrows
          showCoordinates={false}
          edgeCoordinates
          interactive={canMove}
          viewOnly={!canMove}
          showDests={canMove}
          movableColor={canMove ? view.side_to_move : null}
          onMove={canMove ? onMove : undefined}
        />
      </div>

      {view.note && (
        <p className="mt-3 max-w-[38ch] text-note leading-relaxed text-muted-foreground">
          {view.note}
        </p>
      )}

      {/* The other moment, in the same place rather than beside it: two
          boards at once is the panel we are getting rid of. */}
      {views.length > 1 && (
        <div className="mt-3 flex flex-wrap gap-4">
          {views.map((v, i) =>
            i === shown ? null : (
              <button
                key={v.switch_label || i}
                type="button"
                onClick={() => setShown(i)}
                data-testid="home-talk-switch"
                className="text-note font-medium text-foreground underline underline-offset-4 transition-colors hover:text-primary"
              >
                {v.switch_label}
              </button>
            )
          )}
        </div>
      )}
    </div>
  );
}

/* The question. Choices are plain words in a row, not a grid of buttons. */
function Ask({ turn, busy, onChoose }) {
  return (
    <div className="pl-9">
      <p className="cg-editorial max-w-[38ch] text-lead leading-relaxed text-foreground">
        {turn.text}
      </p>

      {turn.input === "choice" && (turn.choices || []).length > 0 && (
        <div className="mt-5 flex flex-wrap gap-2.5">
          {turn.choices.map((choice) => (
            <button
              key={choice.id}
              type="button"
              disabled={busy}
              onClick={() => onChoose(choice)}
              data-testid="home-talk-choice"
              className="rounded-control border border-border px-4 py-2.5 text-note font-medium text-foreground transition-colors hover:border-primary hover:text-primary disabled:opacity-60"
            >
              {choice.label}
            </button>
          ))}
        </div>
      )}

      {turn.input === "move" && turn.move_prompt && (
        <p className="mt-4 text-note text-muted-foreground">{turn.move_prompt}</p>
      )}
    </div>
  );
}

export default function HomeConversation({ talk, onFirstTouch }) {
  const [turns, setTurns] = useState(talk?.turns || []);
  const [busy, setBusy] = useState(false);
  const live = useRef(true);

  useEffect(() => {
    live.current = true;
    return () => { live.current = false; };
  }, []);

  useEffect(() => { setTurns(talk?.turns || []); }, [talk]);

  const answer = useCallback(async (body) => {
    if (busy || !talk?.id) return;
    onFirstTouch?.();
    setBusy(true);
    try {
      const res = await fetch(`${API}/home/conversation/answer`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conversation_id: talk.id, ...body }),
      });
      if (!res.ok) return;
      const next = await res.json();
      if (!live.current || !next?.turns?.length) return;
      setTurns((prev) => [...prev, ...next.turns]);
    } finally {
      if (live.current) setBusy(false);
    }
  }, [busy, talk, onFirstTouch]);

  if (!turns.length) return null;

  /* Only the last turn is live. Everything above it is what was already
     said, so it steps back rather than competing for the eye. */
  const lastIndex = turns.length - 1;

  return (
    <section data-testid="home-talk" className="mx-auto max-w-[36rem] pb-16 sm:max-w-[38rem]">
      <AnimatePresence initial={false}>
        {turns.map((turn, i) => {
          const key = turn.id || `${turn.kind}-${i}`;
          const past = i < lastIndex;
          const leadsRun = i === 0 || turns[i - 1].kind !== "say";

          if (turn.kind === "say") {
            return (
              <Turn key={key} delay={i * 0.12} dim={past && turn.kind === "say" && i < lastIndex - 2}>
                <Said lines={turn.lines} lead={leadsRun} />
              </Turn>
            );
          }
          if (turn.kind === "moment") {
            return (
              <Turn key={key} delay={i * 0.12}>
                <Moment
                  turn={turn}
                  canMove={!past && turn.input === "move"}
                  onMove={(move) =>
                    answer({ turn_id: turn.id, move: `${move.from}${move.to}` })
                  }
                />
              </Turn>
            );
          }
          if (turn.kind === "ask") {
            return (
              <Turn key={key} delay={i * 0.12}>
                <Ask
                  turn={turn}
                  busy={busy || past}
                  onChoose={(choice) => answer({ turn_id: turn.id, choice: choice.id })}
                />
              </Turn>
            );
          }
          if (turn.kind === "student") {
            return (
              <Turn key={key} delay={i * 0.12}>
                <p className="pl-9 text-body text-muted-foreground">{turn.said}</p>
              </Turn>
            );
          }
          return null;
        })}
      </AnimatePresence>
    </section>
  );
}
