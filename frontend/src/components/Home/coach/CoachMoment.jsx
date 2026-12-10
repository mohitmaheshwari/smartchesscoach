/**
 * The teaching moment on Home: one position from the student's own game,
 * answered on a real board (spec B6, contract `teach` type "position").
 *
 * Every word on it comes from the coach. This component decides nothing
 * about chess: it draws the position the server sent, sends back the move
 * or the choice the student made, and prints the reply. `verdict` only
 * picks a colour -- `good_move` is praise, so it must never read as an
 * error.
 *
 * The steps matter. After a move that was not it, the coach asks the student
 * to play the OPPONENT's reply: same board, other colour to move. Finding it
 * and not finding it lead to different teaching, so the board has to let
 * them try rather than show them.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Lightbulb, RotateCcw } from "lucide-react";

import LichessBoard from "@/components/LichessBoard";
import { API } from "@/App";

const EASE = [0.22, 1, 0.36, 1];

/* Praise, a correction and "I cannot say" must not look the same. */
const VERDICT_TONE = {
  right: "text-emerald-700 dark:text-emerald-300",
  good_move: "text-emerald-700 dark:text-emerald-300",
  not_yet: "text-amber-700 dark:text-amber-300",
  shown: "text-foreground",
  thanks: "text-foreground",
  cannot_tell: "text-muted-foreground",
};

export default function CoachMoment({ teach, onFinished, onConflict, onFirstTouch }) {
  const reduce = useReducedMotion();
  const first = teach?.step || null;
  const [step, setStep] = useState(first);
  const [result, setResult] = useState(null);
  const [hint, setHint] = useState(null);
  const [busy, setBusy] = useState(false);
  const positionId = teach?.position_id;
  const liveRef = useRef(true);

  useEffect(() => {
    liveRef.current = true;
    return () => { liveRef.current = false; };
  }, []);

  /* A different position arrived (the coach moved on): start it clean. */
  useEffect(() => {
    setStep(teach?.step || null);
    setResult(null);
    setHint(null);
  }, [teach?.position_id, teach?.step]);

  const send = useCallback(async (body) => {
    if (!positionId || busy) return;
    /* The board IS the start button now, so the first answer is what tells
       the coach this was opened. */
    onFirstTouch?.();
    setBusy(true);
    try {
      const res = await fetch(`${API}/home/position/answer`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ position_id: positionId, step: step?.step, ...body }),
      });
      /* The coach has moved this position on. Asking again is the whole
         recovery: anything we drew is now about a position that is gone. */
      if (res.status === 409) { onConflict?.(); return; }
      if (!res.ok) return;
      const data = await res.json();
      if (!liveRef.current) return;
      setHint(null);
      setResult(data);
    } finally {
      if (liveRef.current) setBusy(false);
    }
  }, [positionId, step, busy, onConflict, onFirstTouch]);

  const askForHint = async () => {
    if (!positionId) return;
    try {
      const res = await fetch(`${API}/home/position/hint`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ position_id: positionId }),
      });
      if (!res.ok) return;
      const data = await res.json();
      if (liveRef.current && data?.hint) setHint(data.hint);
    } catch {
      /* no hint this time; the question stands on its own */
    }
  };

  const onMove = (move) => {
    const promotion = String(move.san || "").includes("=") ? "q" : "";
    send({ move: `${move.from}${move.to}${promotion}` });
  };

  const advance = () => {
    if (!result) return;
    if (result.finished) { onFinished?.(); return; }
    setStep(result.next || step);
    setResult(null);
  };

  const retry = () => {
    setStep(teach?.step || null);
    setResult(null);
    setHint(null);
  };

  if (!teach || !step) return null;

  const showing = result || step;
  const canMove = !result && step.input === "move" && !busy;
  const choices = !result && step.input === "choice" ? step.choices || [] : [];

  return (
    <section data-testid="home-moment" className="mt-4 sm:mt-6">
      {/* On a phone the question comes first, so the thing to do is on screen
          without scrolling past a board. On a wide screen the board takes the
          room and the coach talks beside it. */}
      <div className="grid grid-cols-1 gap-4 sm:gap-6 xl:grid-cols-[minmax(0,24rem)_minmax(0,1fr)] xl:items-start xl:gap-8 2xl:grid-cols-[minmax(0,30rem)_minmax(0,1fr)] 2xl:gap-10">
        <div className="order-2 experience-board-stage w-full max-w-[24rem] xl:order-1 2xl:max-w-[30rem]">
          <LichessBoard
            fen={showing.fen}
            orientation={teach.orientation === "black" ? "black" : "white"}
            lastMove={result?.last_move || undefined}
            arrows={result?.arrows || []}
            vividArrows
          squareTags
                      squareTags
                        interactive={canMove}
            viewOnly={!canMove}
            showDests={canMove}
            movableColor={canMove ? step.side_to_move : null}
            onMove={canMove ? onMove : undefined}
          />
        </div>

        <div className="order-1 min-w-0 xl:order-2">
          {teach.about && <p className="cg-eyebrow">{teach.about}</p>}
          {teach.say && (
            <p className="mt-1.5 text-body leading-relaxed text-foreground sm:mt-2">{teach.say}</p>
          )}

          <AnimatePresence mode="wait" initial={false}>
            {result ? (
              <motion.div
                key={`said-${result.say}`}
                initial={reduce ? false : { opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={reduce ? undefined : { opacity: 0 }}
                transition={{ duration: 0.34, ease: EASE }}
                className="mt-5"
              >
                <p className={`text-lead leading-relaxed ${VERDICT_TONE[result.verdict] || "text-foreground"}`}>
                  {result.say}
                </p>
                <div className="mt-6 flex flex-wrap gap-3">
                  <button
                    type="button"
                    onClick={advance}
                    data-testid="home-moment-continue"
                    className="cg-primary-action"
                  >
                    Continue
                  </button>
                  {result.finished && result.can_retry && (
                    <button type="button" onClick={retry} className="cg-secondary-action">
                      <RotateCcw className="h-4 w-4" aria-hidden /> Try it again
                    </button>
                  )}
                </div>
              </motion.div>
            ) : (
              <motion.div
                key={`ask-${step.step}`}
                initial={reduce ? false : { opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={reduce ? undefined : { opacity: 0 }}
                transition={{ duration: 0.34, ease: EASE }}
                className="mt-4 sm:mt-5"
              >
                <p className="text-lead leading-relaxed text-foreground">{step.ask}</p>

                {choices.length > 0 && (
                  <ul className="mt-5 grid grid-cols-1 gap-2">
                    {choices.map((choice) => (
                      <li key={choice.id}>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => send({ choice: choice.id })}
                          data-testid="home-moment-choice"
                          className="w-full rounded-card border border-border bg-card/60 px-4 py-3 text-left text-body text-foreground transition-colors hover:bg-card disabled:opacity-60"
                        >
                          {choice.label}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}

                {hint && (
                  <p className="mt-4 rounded-card border border-border bg-muted/40 p-4 text-note leading-relaxed text-muted-foreground">
                    {hint}
                  </p>
                )}

                {/* Only on the first question. On the reply step the student is
                  playing the opponent's move, and a hint there would answer
                  the thing they are being asked to find. */}
              {teach.hint_ready && !hint && step.step === "move" && (
                  <button
                    type="button"
                    onClick={askForHint}
                    className="mt-5 inline-flex items-center gap-2 text-note font-medium text-muted-foreground transition-colors hover:text-foreground"
                  >
                    <Lightbulb className="h-4 w-4" aria-hidden />
                    Give me a hint
                  </button>
                )}
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
    </section>
  );
}
