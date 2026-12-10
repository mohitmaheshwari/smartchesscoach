import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { X } from "lucide-react";
import { Chess } from "chess.js";

import { API } from "@/App";
import Layout from "@/components/Layout";
import LichessBoard from "./LichessBoard";
import { Button } from "@/components/ui/button";
import { START_FEN, walk } from "@/components/openings/openingStory";
import { Head, Moves, Speech } from "./UnifiedCoachPanel";

// Long enough to see a move land before the next one.
const STEP_MS = 1100;
const JUDGE_MS = 8000;
const CANNOT_TELL = "That may be good too. Here I am looking for a different move.";

const sideOf = (index) => (index % 2 === 0 ? "white" : "black");

/** One lesson from the plan: the student's own position when they have one,
 *  otherwise the opening's main line. Null when there is nothing to ask. */
export function pickLesson(plan) {
  const side = plan?.player_color;
  for (const chapter of plan?.chapters || []) {
    if (chapter.kind !== "walkthrough") continue;
    const frames = walk(START_FEN, (chapter.play || []).map((step) => step.move));
    const steps = frames.map((frame, i) => ({ ...chapter.play[i], ...frame }));
    const asks = steps.map((step, i) => Boolean(step.ask) && sideOf(i) === side);
    const last = asks.lastIndexOf(true);
    if (last < 0) continue;
    return {
      name: plan.name,
      side,
      own: Boolean(chapter.objective_key),
      objective: chapter.objective_key || null,
      start: chapter.speak_start || null,
      end: chapter.speak_end || null,
      // Stop at the last thing asked: what follows is only watching.
      steps: steps.slice(0, last + 1).map((step, i) => ({ ...step, asks: asks[i] })),
    };
  }
  return null;
}

const saidAt = (step) => step?.speak || step?.say || "";
// A move nobody has to find still gets its sentence read.
const readingTime = (words) => Math.max(STEP_MS, 900 + words.length * 45);

async function judge(step, fen, tried) {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), JUDGE_MS);
  try {
    const move = new Chess(fen).move({ from: tried.from, to: tried.to, promotion: "q" });
    const response = await fetch(`${API}/openings/lesson/try`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      signal: stop.signal,
      body: JSON.stringify({
        fen, move: `${move.from}${move.to}${move.promotion || ""}`,
        expected: step.move, known_wrong: step.known_wrong || null,
      }),
    });
    const data = response.ok ? await response.json() : null;
    if (data?.verdict === "found") return { found: true };
    if (data?.verdict === "wrong") return { words: "That one costs you something. Have another look." };
    return { words: data?.message || CANNOT_TELL };
  } catch {
    return { words: CANNOT_TELL };
  } finally {
    clearTimeout(timer);
  }
}

/** An opening taught move by move on the Play with Coach board: the coach
 *  plays the other side, stops, asks, and the student finds the move. */
const OpeningLessonRoom = ({ user, lessonKey, color, objective, starting, onPlay, onPlayAnyway, onExit }) => {
  const [plan, setPlan] = useState(null);
  const [failed, setFailed] = useState(false);
  // Opened from the start screen, which is taller than a phone.
  useLayoutEffect(() => { window.scrollTo(0, 0); }, []);
  const [phase, setPhase] = useState("intro"); // intro | moving | asking | found | done
  const [played, setPlayed] = useState(0);
  const [tried, setTried] = useState(null); // { fen, words }
  const tries = useRef(0);

  useEffect(() => {
    const stop = new AbortController();
    const query = new URLSearchParams({ speak: "true" });
    if (color) query.set("player_color", color);
    if (objective) query.set("objective", objective);
    fetch(`${API}/openings/${encodeURIComponent(lessonKey)}/lesson-plan?${query}`, {
      credentials: "include", signal: stop.signal,
    })
      .then((response) => (response.ok ? response.json() : Promise.reject(response.status)))
      .then(setPlan)
      .catch((error) => { if (error?.name !== "AbortError") setFailed(true); });
    return () => stop.abort();
  }, [lessonKey, color, objective]);

  const lesson = useMemo(() => (plan ? pickLesson(plan) : null), [plan]);
  const steps = lesson?.steps || [];
  const next = steps[played];
  const before = steps[played - 1];
  // Their own game starts on the position itself, not on move one.
  const opening = lesson?.own ? steps.length - 1 : 0;
  const ownStart = useRef(null);
  useEffect(() => {
    if (!lesson || ownStart.current === lesson) return;
    ownStart.current = lesson;
    setPlayed(opening);
  }, [lesson, opening]);
  const fen = before?.fen || START_FEN;

  const step = useCallback(() => setPlayed((n) => n + 1), []);

  // The coach's side, and the student's first easy moves, play themselves.
  useEffect(() => {
    if (phase !== "moving") return undefined;
    if (!next) {
      setPhase("done");
      return undefined;
    }
    if (next.asks) {
      setPhase("asking");
      return undefined;
    }
    const timer = setTimeout(step, played ? readingTime(saidAt(before)) : STEP_MS);
    return () => clearTimeout(timer);
  }, [phase, next, step, played, before]);

  // The coach only knows a lesson was done if this page says so.
  useEffect(() => {
    if (phase !== "done") return;
    fetch(`${API}/openings/${encodeURIComponent(lessonKey)}/progress`, {
      method: "POST", credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ objective: lesson?.objective || null }),
    }).catch(() => {});
  }, [phase, lessonKey, lesson?.objective]);

  const answered = () => {
    tries.current += 1;
    setTried(null);
    step();
    // One question is the whole lesson when it is from their own game.
    setPhase(lesson.own ? "done" : "found");
  };

  const answer = async (move) => {
    if (phase !== "asking" || !next || tried?.fen) return;
    if (move.from === next.lastMove[0] && move.to === next.lastMove[1]) {
      answered();
      return;
    }
    const mine = (tries.current += 1);
    // Let the student see their move, then give the position back.
    setTried({ fen: move.fen, words: null });
    const result = await judge(next, fen, move);
    if (mine !== tries.current) return;
    if (result.found) answered();
    else setTried({ fen: null, words: result.words });
  };
  useEffect(() => () => { tries.current += 1; }, []);

  const again = () => { setPlayed(opening); setTried(null); setPhase("intro"); };
  const tryInGame = () => {
    // Their own position when the lesson was about one, with the move they just
    // found already played; otherwise from the first move, so they have to
    // remember the whole line themselves.
    const at = lesson.own
      ? steps[opening].fen
      : lesson.side === "white" ? START_FEN : steps[0].fen;
    onPlay({ fen: at, userColor: lesson.side, lesson: plan.opening_key, objective: lesson.objective });
  };

  const side = lesson?.side || color || "white";
  const theirs = side === "white" ? "black" : "white";
  const yours = phase === "asking";
  const question = next?.question || next?.ask;
  const history = steps.slice(0, played).map((s, i) => ({
    move: s.san, by: sideOf(i) === side ? "player" : "coach",
  }));

  let now = "Your opening lesson";
  let speech = null;
  if (failed || (plan && !lesson)) {
    speech = (
      <Speech words="I don’t have a lesson ready for this opening yet. Let’s play a game instead.">
        <Button className="mt-4 h-12 w-full text-base" onClick={onPlayAnyway}>Play a game</Button>
      </Speech>
    );
  } else if (!lesson) {
    speech = <Speech words="Let me find your opening…" />;
  } else if (phase === "intro") {
    speech = (
      <Speech
        words={lesson.start
          || `Let’s go through the ${lesson.name} together. You have ${lesson.side}, and I’ll play the other side.`}
      >
        <Button className="mt-4 h-12 w-full text-base" onClick={() => setPhase("moving")} data-testid="lesson-start">
          {lesson.own ? "Let me try" : "Start"}
        </Button>
      </Speech>
    );
  } else if (phase === "moving") {
    now = "Watch the board";
    speech = <Speech words={saidAt(before) || "Watch how it starts."} />;
  } else if (phase === "asking") {
    now = "Your move";
    speech = (
      <Speech
        words={tried ? tried.words || "Let me look…" : (!lesson.own && saidAt(before)) || question}
        after={tried && !tried.words ? null : question}
      >
        <Button variant="ghost" className="-ml-3 mt-2 h-11 text-base" onClick={answered} data-testid="lesson-show-me">
          Show me
        </Button>
      </Speech>
    );
  } else if (phase === "found") {
    now = "That’s the move";
    speech = (
      <Speech words={saidAt(before) || "Yes, that’s it."}>
        <Button className="mt-4 h-12 w-full text-base" onClick={() => setPhase("moving")} data-testid="lesson-next">
          Next
        </Button>
      </Speech>
    );
  } else {
    now = lesson.own ? "That’s the move" : "Now it’s yours";
    speech = (
      <Speech
        words={lesson.own
          ? saidAt(before) || "Yes, that’s the move."
          : lesson.end || `That’s how the ${lesson.name} starts.`}
        after={lesson.own ? "Now play on from here against me." : "Now try it against me."}
      >
        <div className="mt-4 grid grid-cols-2 gap-2">
          <Button className="h-12 text-base" onClick={tryInGame} disabled={starting} data-testid="lesson-play">
            {starting ? "Starting…" : lesson.own ? "Play on" : "Play it now"}
          </Button>
          <Button variant="outline" className="h-12 text-base" onClick={again} disabled={starting}>Once more</Button>
        </div>
      </Speech>
    );
  }

  return (
    <Layout user={user} fullBleed>
      <div className="experience-page experience-pwc-page pwc-root pwc-unified pwc-lesson flex flex-col flex-1 min-h-0">
        <div className="pwc-shell" data-testid="opening-lesson-room">
          <div className="pwc-board-col">
            <div className="flex flex-1 min-h-0 flex-col">
              <div className="w-full mx-auto max-w-[min(96vw,calc(100dvh-340px))] lg:max-w-[min(calc(100vh-230px),100%)]">
                <div className="pwc-room-bar" data-active={phase === "moving"}>
                  <div className="pwc-room-who">
                    <span className="pwc-room-dot" data-color={theirs} />Coach
                  </div>
                  <button type="button" className="pwc-room-tool" onClick={onExit} aria-label="Leave the lesson">
                    <X className="h-5 w-5" /><span>Leave</span>
                  </button>
                </div>
                <div className="experience-board-stage relative aspect-square overflow-hidden rounded-lg">
                  <LichessBoard
                    fen={tried?.fen || fen}
                    orientation={side}
                    lastMove={tried?.fen ? null : before?.lastMove || null}
                    interactive={yours && !tried?.fen}
                    viewOnly={!yours || Boolean(tried?.fen)}
                    movableColor={yours ? side : null}
                    onMove={answer}
                  />
                </div>
                <div className="pwc-room-bar mt-2" data-active={yours}>
                  <div className="pwc-room-who">
                    <span className="pwc-room-dot" data-color={side} />You
                    {yours && <span className="pwc-room-turn">Your move</span>}
                  </div>
                </div>
              </div>
            </div>
          </div>
          <div className="pwc-coach-col pwc-sheet-hold">
            <div className="pwc-coach-body">
              <section className="pwc-room-panel" aria-live="polite" data-testid="opening-lesson-panel">
                <Head now={now} mine={yours} />
                {speech}
                <Moves history={history} userColor={side} />
              </section>
            </div>
          </div>
        </div>
      </div>
    </Layout>
  );
};

export default OpeningLessonRoom;
