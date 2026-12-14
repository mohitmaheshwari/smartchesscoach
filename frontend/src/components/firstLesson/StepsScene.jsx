import { useCallback, useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import LichessBoard from "@/components/LichessBoard";
import useStepsLesson from "@/components/firstSteps/useStepsLesson";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { callApi } from "@/lib/firstLesson";
import Stage from "./Stage";

const api = (path, body) => callApi(`/first-steps/${path}`, body);

/**
 * For a student who said they are new to chess: how the pieces move, taught
 * on the board, one class at a time (services/first_steps.py, the same classes
 * an academy child takes). Every answer is judged on the server by the rules
 * of chess. No puzzles that assume they can already play.
 *
 * `?class=<id>` opens that class (the day card's pick: a rated student starts
 * at the thinking habits, not at the rook); `&recall=1` opens only its look
 * back, and `&item=` names the real-game position the day card picked for
 * it. `&practice=1&items=a,b,c` opens a habit's practice on real games, with
 * the positions the day card picked. Without them the server picks the next
 * class from the start.
 */
export default function StepsScene({ onSkip, onHome }) {
  const params = new URLSearchParams(useLocation().search || "");
  const [view, setView] = useState(null);
  const [done, setDone] = useState(null);
  const [error, setError] = useState("");
  const asked = params.get("class");
  const recall = params.get("recall") === "1";
  const item = params.get("item");
  const practice = params.get("practice") === "1";
  const items = params.get("items");

  const start = useCallback(async (classId = asked, isRecall = recall) => {
    setError("");
    try {
      setDone(null);
      const body = classId ? { class_id: classId, recall: isRecall } : {};
      if (classId && isRecall && item) body.item = item;
      if (classId && !isRecall && practice && classId === asked) {
        body.practice = true;
        if (items) body.items = items.split(",");
      }
      setView(await api("start", body));
    } catch (e) {
      setError(e.message || "I couldn’t set up the board. Please try again.");
    }
  }, [asked, recall, item, practice, items]);
  useEffect(() => { start(); }, [start]);

  if (error) {
    return (
      <Stage key="steps-error" title="One moment…" lead={error} testId="scene-steps" onSkip={onSkip}>
        <div className="fl-actions">
          <button type="button" className="fl-btn" onClick={() => start()} data-testid="steps-retry">Try again</button>
        </div>
      </Stage>
    );
  }
  if (done) {
    // The next class in the order, or this one again: never back to the rook.
    return <StepsDone view={done} onNext={() => start(done.summary?.next_id || undefined, false)} onHome={onHome} />;
  }
  if (!view?.current) {
    return <Stage key="steps-loading" title="One moment…" lead="I’m setting up the board." testId="scene-steps" onSkip={onSkip} />;
  }
  return (
    <StepsItem
      view={view}
      setView={setView}
      onDone={(v) => {
        track(ANALYTICS_EVENTS.ONBOARDING_FIRST_STEPS_CLASS_DONE,
          { class_id: v.class_id, passed: Boolean(v.summary?.passed) });
        setDone(v);
        setView(null);
      }}
      onSkip={onSkip}
    />
  );
}

function StepsItem({ view, setView, onDone, onSkip }) {
  const lesson = useStepsLesson({ api, view, setView, onDone });
  const { cur, say, box, after, lastMove, marks, tally, arrows, onSquare, send, next, retry, watched } = lesson;

  if (cur.kind === "show" && !cur.finished) {
    return <StepsShow key={cur.id} view={view} cur={cur} onWatched={watched} onSkip={onSkip} />;
  }

  const board = (
    <div className="fl-board fl-steps-board" ref={box}>
      <LichessBoard
        key={cur.id}
        fen={after || cur.fen}
        orientation={cur.flip ? "black" : "white"}
        selectionOnly
        showDests={false}
        onSquareClick={onSquare}
        highlights={marks}
        lastMove={lastMove}
        squareTags
        arrows={arrows}
      />
    </div>
  );

  return (
    <Stage
      key={`steps-${view.session_id}`}
      title={cur.say}
      lead={cur.sub}
      testId="scene-steps"
      onSkip={onSkip}
      aside={board}
    >
      <p className="fl-note fl-steps-part" data-testid="steps-class">{view.title} · {cur.part}</p>
      {cur.kind === "choose" && !cur.finished && (
        <div className="fl-row" role="group" aria-label={cur.say}>
          {(cur.options || []).map((o) => (
            <button key={o.id} type="button" className="fl-choice fl-choice-mid" onClick={() => send({ choice: o.id })}>
              {o.label}
            </button>
          ))}
        </div>
      )}
      <div aria-live="polite">
        {say && (
          <div className={`fl-said fl-said-${say[0] || "plain"}`} data-testid="steps-said" key={say[1]}>
            <p>{say[1]}</p>
          </div>
        )}
      </div>
      <div className="fl-actions">
        {cur.finished && (
          <button type="button" className="fl-btn" onClick={next} data-testid="steps-next">Continue</button>
        )}
        {cur.can_retry && (
          <button type="button" className="fl-btn fl-btn-ghost" onClick={retry} data-testid="steps-again">Try again</button>
        )}
        {cur.can_reveal && (
          <button type="button" className="fl-quiet" onClick={() => send({ reveal: true })} data-testid="steps-reveal">
            Show me the answer
          </button>
        )}
      </div>
      <p className="fl-count">
        <span data-testid="steps-count">Step {view.index + 1} of {view.count}</span>
        {tally && <span>{tally}</span>}
      </p>
    </Stage>
  );
}

/** The coach shows the idea first, step by step, before asking anything. */
function StepsShow({ view, cur, onWatched, onSkip }) {
  const steps = cur.steps || [];
  const [at, setAt] = useState(0);
  const step = steps[at] || {};
  const last = at >= steps.length - 1;
  return (
    <Stage
      key={`show-${cur.id}`}
      title={cur.say}
      lead={cur.sub}
      testId="scene-steps"
      onSkip={onSkip}
      aside={(
        <div className="fl-board">
          <LichessBoard key={`${cur.id}-${at}`} fen={step.fen || cur.fen} orientation={cur.flip ? "black" : "white"}
            viewOnly interactive={false} showDests={false} arrows={step.arrows || []}
            highlights={(step.marks || []).map((square) => ({ square, kind: "target" }))}
            lastMove={step.last_move || null} squareTags />
        </div>
      )}
    >
      <div className="fl-said" key={at}><p>{step.say}</p></div>
      <div className="fl-actions">
        {!last && <button type="button" className="fl-btn" onClick={() => setAt(at + 1)}>Next</button>}
        {last && <button type="button" className="fl-btn" onClick={onWatched}>Got it, let me try</button>}
        {at > 0 && <button type="button" className="fl-quiet" onClick={() => setAt(at - 1)}>Back</button>}
      </div>
      <p className="fl-count"><span>Step {view.index + 1} of {view.count}</span></p>
    </Stage>
  );
}

function StepsDone({ view, onNext, onHome }) {
  const s = view.summary || {};
  return (
    <Stage
      key={`done-${view.session_id}`}
      title={s.passed ? `${view.title}: done.` : `${view.title}, once more.`}
      lead={s.say}
      testId="scene-steps-done"
    >
      {s.rule && (
        <section className="fl-goal" data-testid="steps-rule">
          <p>{s.rule}</p>
        </section>
      )}
      <p className="fl-note">Right first time: {s.first_try} of {s.steps} steps.</p>
      <div className="fl-actions">
        {s.next && (
          <button type="button" className="fl-btn" onClick={onNext} data-testid="steps-next-class">
            {s.passed ? `Next: ${s.next.toLowerCase()}` : "Do it again"}
          </button>
        )}
        <button type="button" className={s.next ? "fl-quiet" : "fl-btn"} onClick={onHome} data-testid="steps-home">
          That’s enough for now
        </button>
      </div>
    </Stage>
  );
}
