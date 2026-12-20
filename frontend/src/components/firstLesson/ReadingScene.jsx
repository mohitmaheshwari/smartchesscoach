import { useEffect, useRef, useState } from "react";
import { callApi, readingState } from "@/lib/firstLesson";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import Stage from "./Stage";
import useMoment from "./useMoment";
import { MomentAnswer, MomentBoard, momentQuestion } from "./Moment";
import FirstMoment from "./FirstMoment";

const POLL_MS = 2000;
// A request that a locked phone froze may never end. Give up and ask again.
const GIVE_UP_MS = 12 * 1000;
// Real first games took 2 to 98 minutes, half of them over 8 (prod, 2026-12-09).
const SLOW_MS = 10 * 60 * 1000;

const NOW = {
  waiting: "It’s waiting its turn.",
  reading: "I’m reading it move by move now.",
  retrying: "I had to start again. I’m still on it.",
};

const Line = ({ done, children }) => (
  <li className={done ? "fl-done" : "fl-doing"}><i aria-hidden="true" />{children}</li>
);

/** Scene 5. Says only what the queue says. No percentages: nothing measures one. */
export default function ReadingScene({ gameId, wasLoss, found, note, since, onOpen, onStart, onHome, onSkip }) {
  const [status, setStatus] = useState(null);
  const [slow, setSlow] = useState(false);
  const [trying, setTrying] = useState(false);
  const [noneLeft, setNoneLeft] = useState(false);
  const moment = useMoment(trying, () => { setTrying(false); setNoneLeft(true); });

  const state = readingState(status);
  const ready = state === "ready";
  const failed = state === "failed";
  // Proved by the quick look while the rest of the game is still being read.
  const early = !ready && !failed ? status?.first_moment : null;

  const began = useRef(since || Date.now());
  // When this visit put the button on the screen. Both ends of the wait are
  // read off one clock -- theirs -- so the difference means something even
  // though their clock may be wrong about the date.
  const offeredAt = useRef(null);
  // Did this visit ever see the game unread? `status` starts null and only
  // ever becomes non-null because a reply arrived, so it cannot tell a
  // student who sat through the read from one who came back to a finished
  // game. This can.
  const sawUnread = useRef(false);

  // Said once, the moment the button appears. Once, because the polling
  // effect below stops the moment the game is ready, so `ready` never goes
  // back and this never runs a second time on one mount.
  // `state` separates a student who sat through the read from one who came
  // back to a game already read: the second waited no time at all and would
  // flatter the number.
  useEffect(() => {
    if (!ready) return;
    const now = Date.now();
    offeredAt.current = now;
    track(ANALYTICS_EVENTS.ONBOARDING_FIRST_GAME_OFFERED, {
      state: sawUnread.current ? "waited" : "already_read",
      waited_ms: Math.max(0, now - began.current),
    });
  }, [ready]);

  const open = () => {
    track(ANALYTICS_EVENTS.ONBOARDING_FIRST_GAME_OPENED, {
      waited_ms: Math.max(0, Date.now() - (offeredAt.current || Date.now())),
    });
    onOpen();
  };

  useEffect(() => {
    // "resume" renders this scene while the first game is still being chosen.
    if (!gameId) return undefined;
    if (ready) return undefined;
    let current = null;
    let timer;
    const ask = async () => {
      clearTimeout(timer);
      current?.abort();
      const mine = new AbortController();
      current = mine;
      const giveUp = setTimeout(() => mine.abort(), GIVE_UP_MS);
      let status;
      try {
        status = await callApi(`/games/${gameId}/analysis-status`, undefined, { signal: mine.signal });
      } catch (err) {
        // Any other trouble says nothing about the game, unless it is gone.
        if (err.status === 404) status = { status: "failed" };
      } finally {
        clearTimeout(giveUp);
      }
      if (current !== mine) return;
      if (status) {
        if (readingState(status) !== "ready") sawUnread.current = true;
        setStatus(status);
      }
      setSlow(Date.now() - began.current > SLOW_MS);
      timer = setTimeout(ask, POLL_MS);
    };
    // The page was asleep: a locked phone, another tab, a lost connection.
    const wake = () => { if (document.visibilityState !== "hidden") ask(); };
    ask();
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("pageshow", wake);
    window.addEventListener("online", wake);
    return () => {
      const last = current;
      current = null;
      last?.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("pageshow", wake);
      window.removeEventListener("online", wake);
    };
  }, [gameId, ready]);

  const which = wasLoss ? "your most recent loss" : "your latest game";
  const title = ready ? "I’ve read your first game."
    : failed ? "I couldn’t read that game."
      : "I’m reading your games.";
  const lead = ready ? `It’s ${which}. Let’s look at it together.`
    : failed ? "That one’s on me, not on you. We can start another way."
      : early ? "I’ll have the whole game shortly. You can close this page — I’ll keep reading, and we’ll carry on when you come back."
        : slow ? "This one is taking longer than usual. You can close this page. I’ll keep reading, and we’ll carry on when you come back."
          : "This can take a few minutes. You can close this page. I’ll keep reading, and we’ll carry on when you come back.";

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
          {/* Words, not a count: the page's published text carries no numbers. */}
          {found > 0 && <Line done>{found === 1 ? "I have your most recent game." : "I have your recent games."}</Line>}
          <Line done>I’m starting with {which}.</Line>
          <Line done={ready}>{ready ? "I’ve read every move." : NOW[state]}</Line>
        </ul>
      )}

      {/* One site's name was not there. Said beside the games they do have. */}
      {note && <p className="fl-note" data-testid="connect-note">{note}</p>}

      {/* Something true about their own game, before the whole read is in. */}
      {early && !trying && <FirstMoment item={early} />}

      {ready && (
        <div className="fl-actions">
          <button type="button" className="fl-btn" data-testid="open-first-game" onClick={open}>Show me what you found</button>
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
