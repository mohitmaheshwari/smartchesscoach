import { useEffect, useState } from "react";
import { callApi, readingState } from "@/lib/firstLesson";
import Stage from "./Stage";
import useMoment from "./useMoment";
import { MomentAnswer, MomentBoard, momentQuestion } from "./Moment";

const POLL_MS = 5000;
const SLOW_MS = 3 * 60 * 1000;

const NOW = {
  waiting: "It’s waiting its turn.",
  reading: "I’m reading it move by move now.",
  retrying: "I had to start again. I’m still on it.",
};

const Line = ({ done, children }) => (
  <li className={done ? "fl-done" : "fl-doing"}><i aria-hidden="true" />{children}</li>
);

/** Scene 5. Says only what the queue says. No percentages: nothing measures one. */
export default function ReadingScene({ gameId, wasLoss, found, onOpen, onStart, onHome, onSkip }) {
  const [status, setStatus] = useState(null);
  const [slow, setSlow] = useState(false);
  const [trying, setTrying] = useState(false);
  const [noneLeft, setNoneLeft] = useState(false);
  const moment = useMoment(trying, () => { setTrying(false); setNoneLeft(true); });

  const state = readingState(status);
  const ready = state === "ready";
  const failed = state === "failed";

  useEffect(() => {
    if (ready) return undefined;
    let stop = false;
    let timer;
    const ask = async () => {
      try {
        const s = await callApi(`/games/${gameId}/analysis-status`);
        if (!stop) setStatus(s);
      } catch { /* a dropped request says nothing about the game; ask again */ }
      if (!stop) timer = setTimeout(ask, POLL_MS);
    };
    ask();
    return () => { stop = true; clearTimeout(timer); };
  }, [gameId, ready]);

  useEffect(() => {
    const t = setTimeout(() => setSlow(true), SLOW_MS);
    return () => clearTimeout(t);
  }, []);

  const which = wasLoss ? "your most recent loss" : "your latest game";
  const title = ready ? "I’ve read your first game."
    : failed ? "I couldn’t read that game."
      : "I’m reading your games.";
  const lead = ready ? `It’s ${which}. Let’s look at it together.`
    : failed ? "That one’s on me, not on you. We can start another way."
      : slow ? "This one is taking longer than usual. You can leave. I’ll keep reading."
        : "This usually takes a few minutes. You can leave. I’ll keep reading.";

  return (
    <Stage
      key={failed ? "failed" : "reading"}
      title={title}
      lead={lead}
      testId="scene-reading"
      sound={Boolean(trying && moment.item)}
      onSkip={ready ? undefined : onSkip}
    >
      {!failed && (
        <ul className="fl-steps" aria-live="polite" data-testid="reading-steps">
          {found > 0 && <Line done>I have {found} of your recent games.</Line>}
          <Line done>I’m starting with {which}.</Line>
          <Line done={ready}>{ready ? "I’ve read every move." : NOW[state]}</Line>
        </ul>
      )}

      {ready && (
        <div className="fl-actions">
          <button type="button" className="fl-btn" data-testid="open-first-game" onClick={onOpen}>Show me what you found</button>
        </div>
      )}

      {failed && (
        <div className="fl-actions">
          <button type="button" className="fl-btn" data-testid="reading-start" onClick={onStart}>Start another way</button>
          <button type="button" className="fl-btn fl-btn-ghost" onClick={onHome}>Go to my home page</button>
        </div>
      )}

      {!ready && !failed && !trying && (
        <div className="fl-actions">
          {!noneLeft && (
            <button type="button" className="fl-btn fl-btn-ghost" data-testid="reading-try" onClick={() => setTrying(true)}>
              Try one more position
            </button>
          )}
          <button type="button" className="fl-quiet" data-testid="reading-home" onClick={onHome}>Go to my home page</button>
        </div>
      )}

      {/* Stays up when the game is ready: nobody loses a position mid-thought. */}
      {!failed && trying && moment.item && (
        <div className="fl-while">
          <h2 className="fl-h2">{ready ? "Or finish this one first" : "While you wait"}</h2>
          <p className="fl-lead">{momentQuestion(moment.item)}</p>
          <MomentBoard moment={moment} />
          <MomentAnswer moment={moment} />
          {moment.result && (
            <div className="fl-actions">
              <button type="button" className="fl-btn fl-btn-ghost" data-testid="reading-another" disabled={moment.sending} onClick={moment.load}>Another position</button>
            </div>
          )}
        </div>
      )}
    </Stage>
  );
}
