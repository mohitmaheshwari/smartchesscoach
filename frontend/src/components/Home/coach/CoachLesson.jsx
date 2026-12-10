/**
 * The beginner lesson on Home (contract `teach` type "lesson").
 *
 * The item kinds, the answer shapes and the watch-first demonstration are
 * the first-steps class's, which is where all thirteen lessons and the level
 * check come from. What is NOT lifted is that page's own `room-*` skin: it
 * is a full-screen classroom, and this has to sit inside Home. So the logic
 * is the class's and the surface is Home's.
 *
 * `hint_marks` are drawn as circles, not `highlights`: LichessBoard accepts
 * a `highlights` prop and silently drops it.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Eye, HelpCircle } from "lucide-react";

import LichessBoard from "@/components/LichessBoard";
import { API } from "@/App";

const EASE = [0.22, 1, 0.36, 1];
const MOVE_KINDS = new Set(["move_goal", "game"]);
/* `outcome` only picks a colour. "progress" is part of a right answer, not a
   half-wrong one, so it reads as encouragement. */
const OUTCOME_TONE = {
  right: "text-emerald-700 dark:text-emerald-300",
  progress: "text-emerald-700 dark:text-emerald-300",
  done: "text-emerald-700 dark:text-emerald-300",
  wrong: "text-amber-700 dark:text-amber-300",
  skipped: "text-muted-foreground",
  revealed: "text-muted-foreground",
};

/* 409 means the lesson on screen is out of date. It is not an error to
   swallow: the only recovery is to ask the coach for the page again. */
class Stale extends Error {}

async function post(path, body) {
  const res = await fetch(`${API}/home/lesson/${path}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  if (res.status === 409) throw new Stale();
  if (!res.ok) throw new Error(String(res.status));
  return res.json();
}

/** The coach plays the idea through before asking anything. */
function Demonstration({ item, onWatched }) {
  const [at, setAt] = useState(0);
  const steps = item.steps || [];
  const step = steps[at] || {};
  useEffect(() => { setAt(0); }, [item.id]);
  const last = at >= steps.length - 1;

  return (
    <>
      <div className="experience-board-stage w-full max-w-[24rem]">
        <LichessBoard
          key={`${item.id}-${at}`}
          fen={step.fen || item.fen}
          arrows={step.arrows || []}
          circles={(step.marks || []).map((square) => [square, "green"])}
          lastMove={step.last_move || undefined}
          vividArrows
          squareTags
                    viewOnly
          interactive={false}
          showDests={false}
        />
      </div>
      <div className="mt-5">
        <p className="text-lead leading-relaxed text-foreground" aria-live="polite">{step.say}</p>
        <div className="mt-3 flex gap-1.5" aria-hidden="true">
          {steps.map((_, i) => (
            <span
              key={i}
              className={`h-1 w-7 rounded-full ${i <= at ? "bg-primary" : "bg-muted"}`}
            />
          ))}
        </div>
        <div className="mt-5 flex flex-wrap gap-3">
          {at > 0 && (
            <button type="button" className="cg-secondary-action" onClick={() => setAt(at - 1)}>
              Back
            </button>
          )}
          {!last && (
            <button type="button" className="cg-primary-action" onClick={() => setAt(at + 1)}>
              Next <ArrowRight className="h-4 w-4" aria-hidden />
            </button>
          )}
          {last && (
            <button type="button" className="cg-primary-action" onClick={onWatched}>
              Got it, let me try
            </button>
          )}
        </div>
      </div>
    </>
  );
}

export default function CoachLesson({ teach, onFinished, onFirstTouch, onConflict }) {
  const reduce = useReducedMotion();
  const [view, setView] = useState(teach?.session || null);
  const [said, setSaid] = useState(null);
  const [outcome, setOutcome] = useState(null);
  const [marks, setMarks] = useState([]);
  const [flash, setFlash] = useState([]);
  const [pick, setPick] = useState(null);
  const busy = useRef(false);
  const live = useRef(true);
  const flashTimer = useRef(null);

  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      if (flashTimer.current) clearTimeout(flashTimer.current);
    };
  }, []);

  /* `session_id` is null until the lesson is started. The student pressing
     the button on Home IS that first press. */
  useEffect(() => {
    const session = teach?.session || null;
    setView(session);
    setSaid(null); setOutcome(null); setMarks([]); setFlash([]); setPick(null);
    if (session && !session.session_id) {
      post("start", {})
        .then((next) => { if (live.current) setView(next); })
        .catch((err) => { if (err instanceof Stale) onConflict?.(); });
    }
  }, [teach, onConflict]);

  const item = view?.current || null;

  const answer = useCallback(async (payload) => {
    if (!view?.session_id || !item || busy.current) return;
    onFirstTouch?.();
    busy.current = true;
    try {
      const out = await post("answer", {
        session_id: view.session_id,
        item_id: item.id,
        answer: payload,
      });
      if (!live.current) return;
      const result = out.result || {};
      /* The class API's own wording for a revealed answer, so a student who
         pressed "Show me" is actually shown it. */
      let text = result.say || "";
      if (result.reveal?.choice) text = `${text} The answer is ${result.reveal.choice}.`.trim();
      if (result.reveal?.sans?.length) {
        const label = result.reveal.sans.length === 1 ? "The move is" : "Moves that work:";
        text = `${text} ${label} ${result.reveal.sans.join(", ")}.`.trim();
      }
      setOutcome(result.outcome || null);
      setSaid(text || null);
      setMarks(result.hint_marks || []);
      if (result.arrows?.length) {
        setFlash(result.arrows);
        if (flashTimer.current) clearTimeout(flashTimer.current);
        flashTimer.current = setTimeout(() => live.current && setFlash([]), 2800);
      } else {
        setFlash([]);
      }
      if (out.session) setView(out.session);
    } catch (err) {
      if (err instanceof Stale) onConflict?.();
      /* otherwise the item stands; the student can try again */
    } finally {
      busy.current = false;
    }
  }, [view, item, onFirstTouch]);

  const step = async (path) => {
    if (!view?.session_id) return;
    try {
      const next = await post(path, { session_id: view.session_id });
      if (!live.current) return;
      setSaid(null); setOutcome(null); setMarks([]); setFlash([]); setPick(null);
      setView(next);
    } catch (err) {
      if (err instanceof Stale) onConflict?.();
      /* otherwise leave the student where they are, not on a blank item */
    }
  };

  /* On the last item the server clears `current`. Checking the item first
     hid the summary, so the lesson ended on a blank panel. */
  const finished = Boolean(view?.finished_at);
  if (!item && !finished) return null;

  const moving = item ? MOVE_KINDS.has(item.kind) : false;

  const onSquare = (square) => {
    if (finished) return;
    if (!moving) { answer({ square }); return; }
    if (!pick) { setPick(square); return; }
    const from = pick;
    setPick(null);
    answer({ move: `${from}${square}` });
  };

  if (finished) {
    return (
      <section data-testid="home-lesson" className="mt-4 sm:mt-6">
        <p className="text-lead leading-relaxed text-foreground">{view.summary?.say}</p>
        <button type="button" onClick={onFinished} className="cg-primary-action mt-6">
          Continue <ArrowRight className="h-4 w-4" aria-hidden />
        </button>
      </section>
    );
  }

  return (
    <section data-testid="home-lesson" className="mt-4 sm:mt-6">
      {view.count > 1 && (
        <p className="cg-eyebrow mb-3">
          {item.part}
          <span aria-hidden className="mx-1.5 opacity-40">·</span>
          <span className="tabular-nums">{Math.min(view.index + 1, view.count)} of {view.count}</span>
        </p>
      )}

      {item.kind === "show" ? (
        <Demonstration
          item={item}
          /* Answering only records that it was watched; the class page moves
             the student on itself (FirstStepsClass.jsx:225-229). */
          onWatched={async () => { await answer({ watched: true }); await step("next"); }}
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:gap-6 xl:grid-cols-[minmax(0,24rem)_minmax(0,1fr)] xl:items-start xl:gap-8 2xl:grid-cols-[minmax(0,30rem)_minmax(0,1fr)] 2xl:gap-10">
          {item.fen && (
          <div className="order-2 experience-board-stage w-full max-w-[24rem] xl:order-1 2xl:max-w-[30rem]">
            <LichessBoard
              fen={item.fen}
              arrows={flash.length ? flash : item.arrows || []}
              circles={[
                ...(item.found || []).map((square) => [square, "green"]),
                ...marks.map((square) => [square, "blue"]),
                ...(pick ? [[pick, "yellow"]] : []),
              ]}
              vividArrows
          squareTags
                        squareTags
                          squareTags
                          /* Taps, not drags. `selectionOnly` is the one mode that makes
                 chessground report a square without offering moves -- with
                 plain `interactive={false}` the select event never fires. */
              selectionOnly
              interactive={false}
              showDests={false}
              onSquareClick={onSquare}
            />
          </div>
          )}

          <div className="order-1 min-w-0 xl:order-2">
            <h3 className="font-heading text-xl font-semibold leading-snug tracking-tight text-foreground">
              {item.say}
            </h3>
            {/* Once the coach has answered, the instruction that asked the
                question is just the old prompt sitting under the reply. */}
            {item.sub && !said && (
              <p className="mt-2 max-w-[54ch] text-body leading-relaxed text-muted-foreground">
                {item.sub}
              </p>
            )}

            {/* A `choose` item is answered from these, not from the board.
                Without them the level check's second question has no way
                forward at all. */}
            {item.kind === "choose" && (item.options || []).length > 0 && !item.finished && (
              <ul className="mt-5 grid grid-cols-1 gap-2">
                {(item.options || []).map((option) => (
                  <li key={option.id}>
                    <button
                      type="button"
                      data-testid="home-lesson-option"
                      onClick={() => answer({ choice: option.id })}
                      className="w-full rounded-card border border-border bg-card/60 px-4 py-3 text-left text-body text-foreground transition-colors hover:bg-card"
                    >
                      {option.label}
                    </button>
                  </li>
                ))}
              </ul>
            )}

            <AnimatePresence initial={false}>
              {said && (
                <motion.p
                  key={said}
                  initial={reduce ? false : { opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={reduce ? undefined : { opacity: 0 }}
                  transition={{ duration: 0.3, ease: EASE }}
                  className={`mt-4 text-lead leading-relaxed ${OUTCOME_TONE[outcome] || "text-foreground"}`}
                  aria-live="polite"
                >
                  {said}
                </motion.p>
              )}
            </AnimatePresence>

            <div className="mt-6 flex flex-wrap gap-3">
              {/* `finished`, not `solved`: a student who said "I don't know
                  yet" or asked to be shown has finished with this item too,
                  and there has to be a way on. */}
              {item.finished && (
                <button type="button" className="cg-primary-action" onClick={() => step("next")}>
                  Next <ArrowRight className="h-4 w-4" aria-hidden />
                </button>
              )}
              {item.can_skip && !item.finished && (
                <button type="button" className="cg-secondary-action" onClick={() => answer({ skip: true })}>
                  <HelpCircle className="h-4 w-4" aria-hidden /> I don’t know yet
                </button>
              )}
              {item.can_reveal && !item.finished && (
                <button type="button" className="cg-secondary-action" onClick={() => answer({ reveal: true })}>
                  <Eye className="h-4 w-4" aria-hidden /> Show me
                </button>
              )}
              {item.can_retry && (
                <button type="button" className="cg-secondary-action" onClick={() => step("retry")}>
                  Try it again
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
