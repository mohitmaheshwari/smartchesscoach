import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { X } from "lucide-react";
import { Chess } from "chess.js";

import { API } from "@/App";
import Layout from "@/components/Layout";
import LichessBoard from "@/components/LichessBoard";
import { Button } from "@/components/ui/button";
import { START_FEN, walk } from "@/components/openings/openingStory";
import { Head, Moves, Speech } from "@/components/coach/UnifiedCoachPanel";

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
      intro: firstSentences(chapter.coach_intro),
      remember: (plan.chapters.find((c) => c.kind === "close")?.remember || [])[0] || null,
      // Stop at the last thing asked: what follows is only watching.
      steps: steps.slice(0, last + 1).map((step, i) => ({ ...step, asks: asks[i] })),
    };
  }
  return null;
}

const firstSentences = (text) =>
  (String(text || "").match(/[^.!?]+[.!?]+/g) || [String(text || "")]).slice(0, 2).join("").trim();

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
const OpeningLessonRoom = ({ user, lessonKey, color, objective, onPlay, onExit }) => {
  const [plan, setPlan] = useState(null);
  const [failed, setFailed] = useState(false);
  const [phase, setPhase] = useState("intro"); // intro | moving | asking | found | done
  const [played, setPlayed] = useState(0);
  const [tried, setTried] = useState(null); // { fen, words }
  const tries = useRef(0);

  useEffect(() => {
    const stop = new AbortController();
    const query = new URLSearchParams();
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
    const timer = setTimeout(step, STEP_MS);
    return () => clearTimeout(timer);
  }, [phase, next, step]);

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
    setPhase("found");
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

  const again = () => { setPlayed(0); setTried(null); setPhase("intro"); };
  const tryInGame = () => {
    // Their own position when the lesson was about one; otherwise from the
    // first move, so they have to remember the whole line themselves.
    const at = lesson.own
      ? steps[steps.length - 2]?.fen || START_FEN
      : lesson.side === "white" ? START_FEN : steps[0].fen;
    onPlay({ fen: at, userColor: lesson.side, lesson: plan.opening_key, objective: lesson.objective });
  };

  const side = lesson?.side || color || "white";
  const theirs = side === "white" ? "black" : "white";
  const yours = phase === "asking";
  const history = steps.slice(0, played).map((s, i) => ({
    move: s.san, by: sideOf(i) === side ? "player" : "coach",
  }));

  let now = "Your opening lesson";
  let speech = null;
  if (failed || (plan && !lesson)) {
    speech = (
      <Speech words="I don’t have a lesson ready for this opening yet. Let’s play a game instead.">
        <Button className="mt-4 h-12 w-full text-base" onClick={onExit}>Play a game</Button>
      </Speech>
    );
  } else if (!lesson) {
    speech = <Speech words="Let me find your opening…" />;
  } else if (phase === "intro") {
    speech = (
      <Speech words={lesson.own ? lesson.intro : `Let’s learn the ${lesson.name}. ${lesson.intro}`}>
        <Button className="mt-4 h-12 w-full text-base" onClick={() => setPhase("moving")} data-testid="lesson-start">
          Start
        </Button>
      </Speech>
    );
  } else if (phase === "moving") {
    now = "Watch the board";
    speech = <Speech words={before?.say || "Watch how it starts."} />;
  } else if (phase === "asking") {
    now = "Your move";
    speech = (
      <div>
        {before?.say && !tried && <p className="pwc-room-small mb-3">{before.say}</p>}
        <Speech words={tried ? tried.words || "Let me look…" : next.ask} after={tried?.words ? next.ask : null}>
          <Button variant="ghost" className="-ml-3 mt-2 h-11 text-base" onClick={answered} data-testid="lesson-show-me">
            Show me
          </Button>
        </Speech>
      </div>
    );
  } else if (phase === "found") {
    now = "That’s the move";
    speech = (
      <Speech words={before?.say || "Yes, that’s it."}>
        <Button className="mt-4 h-12 w-full text-base" onClick={() => setPhase("moving")} data-testid="lesson-next">
          Next
        </Button>
      </Speech>
    );
  } else {
    now = "Now it’s yours";
    speech = (
      <Speech
        words={lesson.own ? "That’s the move to remember." : `That’s how the ${lesson.name} starts.`}
        after={lesson.remember}
      >
        <div className="mt-4 grid gap-2">
          <Button className="h-12 text-base" onClick={tryInGame} data-testid="lesson-play">Try it in a game</Button>
          <Button variant="ghost" className="h-11 text-base" onClick={again}>Go through it again</Button>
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
