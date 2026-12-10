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

async function post(path, body) {
  const res = await fetch(`${API}/home/lesson/${path}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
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
          viewOnly
          interactive={false}
          showDests={false}
          showCoordinates={false}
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

export default function CoachLesson({ teach, onFinished }) {
  const reduce = useReducedMotion();
  const [view, setView] = useState(teach?.session || null);
  const [said, setSaid] = useState(null);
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
    setSaid(null); setMarks([]); setFlash([]); setPick(null);
    if (session && !session.session_id) {
      post("start", {}).then((next) => { if (live.current) setView(next); }).catch(() => {});
    }
  }, [teach]);

  const item = view?.current || null;

  const answer = useCallback(async (payload) => {
    if (!view?.session_id || !item || busy.current) return;
    busy.current = true;
    try {
      const out = await post("answer", {
        session_id: view.session_id,
        item_id: item.id,
        answer: payload,
      });
      if (!live.current) return;
      const result = out.result || {};
      setSaid(result.say || null);
      setMarks(result.hint_marks || []);
      if (result.arrows?.length) {
        setFlash(result.arrows);
        if (flashTimer.current) clearTimeout(flashTimer.current);
        flashTimer.current = setTimeout(() => live.current && setFlash([]), 2800);
      } else {
        setFlash([]);
      }
      if (out.session) setView(out.session);
    } catch {
      /* the item stands; the student can try again */
    } finally {
      busy.current = false;
    }
  }, [view, item]);

  const step = async (path) => {
    if (!view?.session_id) return;
    try {
      const next = await post(path, { session_id: view.session_id });
      if (!live.current) return;
      setSaid(null); setMarks([]); setFlash([]); setPick(null);
      setView(next);
    } catch {
      /* leave the student where they are rather than on a blank item */
    }
  };

  if (!item) return null;

  const finished = Boolean(view.finished_at);
  const moving = MOVE_KINDS.has(item.kind);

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
      <section data-testid="home-lesson" className="mt-6">
        <p className="text-lead leading-relaxed text-foreground">{view.summary?.say}</p>
        <button type="button" onClick={onFinished} className="cg-primary-action mt-6">
          Continue <ArrowRight className="h-4 w-4" aria-hidden />
        </button>
      </section>
    );
  }

  return (
    <section data-testid="home-lesson" className="mt-6">
      {view.count > 1 && (
        <p className="cg-eyebrow mb-3">
          {item.part}
          <span aria-hidden className="mx-1.5 opacity-40">·</span>
          <span className="tabular-nums">{Math.min(view.index + 1, view.count)} of {view.count}</span>
        </p>
      )}

      {item.kind === "show" ? (
        <Demonstration item={item} onWatched={() => answer({ watched: true })} />
      ) : (
        <div className="flex flex-col gap-6">
          <div className="experience-board-stage w-full max-w-[24rem]">
            <LichessBoard
              fen={item.fen}
              arrows={flash.length ? flash : item.arrows || []}
              circles={[
                ...(item.found || []).map((square) => [square, "green"]),
                ...marks.map((square) => [square, "blue"]),
                ...(pick ? [[pick, "yellow"]] : []),
              ]}
              vividArrows
              /* Taps, not drags. `selectionOnly` is the one mode that makes
                 chessground report a square without offering moves -- with
                 plain `interactive={false}` the select event never fires. */
              selectionOnly
              interactive={false}
              showDests={false}
              showCoordinates={false}
              onSquareClick={onSquare}
            />
          </div>

          <div className="min-w-0">
            <h3 className="font-heading text-xl font-semibold leading-snug tracking-tight text-foreground">
              {item.say}
            </h3>
            {item.sub && (
              <p className="mt-2 max-w-[54ch] text-body leading-relaxed text-muted-foreground">
                {item.sub}
              </p>
            )}

            <AnimatePresence initial={false}>
              {said && (
                <motion.p
                  key={said}
                  initial={reduce ? false : { opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={reduce ? undefined : { opacity: 0 }}
                  transition={{ duration: 0.3, ease: EASE }}
                  className="mt-4 text-lead leading-relaxed text-foreground"
                  aria-live="polite"
                >
                  {said}
                </motion.p>
              )}
            </AnimatePresence>

            <div className="mt-6 flex flex-wrap gap-3">
              {item.solved && (
                <button type="button" className="cg-primary-action" onClick={() => step("next")}>
                  Next <ArrowRight className="h-4 w-4" aria-hidden />
                </button>
              )}
              {item.can_skip && !item.solved && (
                <button type="button" className="cg-secondary-action" onClick={() => answer({ skip: true })}>
                  <HelpCircle className="h-4 w-4" aria-hidden /> I don’t know yet
                </button>
              )}
              {item.can_reveal && !item.solved && (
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
