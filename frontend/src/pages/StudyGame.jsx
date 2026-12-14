/**
 * StudyGame — a real game that teaches an idea he does not know yet
 * (docs/daily_coach_plan_scope.md, section 9).
 *
 * Plays through a game from his own opening, near his level, stops at the
 * moment, and asks what he would play. The move is graded on the server
 * (POST /training/theme/attempt, which also ticks the day card). Then the idea
 * is shown working on the board, then what was really played in the game.
 *
 * 2026-12-08, Mohit on the fork page ("what the hell is this UX man??"): the
 * idea's line played with no words, no move names and no marks on the board,
 * and ended on "That is the idea at work." Every step now names its move, says
 * in one sentence what it does (solution_steps, read off the board on the
 * server), draws what it attacks, and the line ends on what it won.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Chess } from "chess.js";
import LichessBoard from "@/components/LichessBoard";
import { ArrowLeft, ArrowRight, Check, ChevronRight, X } from "lucide-react";

import { API } from "@/App";
import Layout from "@/components/Layout";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";

const RESULT_WORDS = { "1-0": "White won the game.", "0-1": "Black won the game.", "1/2-1/2": "The game was drawn." };
// "When it fails" appears only when the server found an engine-checked
// position where the same move does not work (teaching_games.find_contrast).
const stepsFor = (hasContrast) => (hasContrast
  ? ["The game", "Your move", "The idea", "When it fails", "What happened"]
  : ["The game", "Your move", "The idea", "What happened"]);
const stepOf = (phase, hasContrast) => ({ replay: 0, ask: 1, verdict: 1, idea: 2, contrast: 3, game: hasContrast ? 4 : 3 }[phase]);

/** Every position along `sans` from `startFen`: [{ fen, from, to, label }]. */
function walk(sans, startFen) {
  const g = startFen ? new Chess(startFen) : new Chess();
  const out = [{ fen: g.fen(), from: null, to: null, label: "" }];
  for (const san of sans || []) {
    const n = g.moveNumber();
    const white = g.turn() === "w";
    let mv;
    try {
      mv = g.move(san);
    } catch {
      break;
    }
    if (!mv) break;
    out.push({ fen: g.fen(), from: mv.from, to: mv.to, label: `${n}${white ? "." : "..."} ${mv.san}` });
  }
  return out;
}

function MoveStrip({ positions, at, testId }) {
  const shown = positions.slice(1, at + 1);
  if (!shown.length) return null;
  return (
    <ol className="mt-4 flex flex-wrap gap-1.5" data-testid={testId} aria-label="Moves so far">
      {shown.map((p, i) => (
        <li key={i}
          className={`rounded-md px-2 py-0.5 text-note tabular-nums ${i === shown.length - 1
            ? "bg-primary/15 font-semibold text-foreground"
            : "text-muted-foreground"}`}>
          {p.label}
        </li>
      ))}
    </ol>
  );
}

export default function StudyGame({ user }) {
  const { puzzleId } = useParams();
  const [searchParams] = useSearchParams();
  const fromToday = searchParams.get("from") === "today";
  const navigate = useNavigate();

  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [step, setStep] = useState(0);            // moves of the game shown so far
  const [phase, setPhase] = useState("replay");  // replay | ask | verdict | idea | contrast | game
  const [guess, setGuess] = useState(null);       // contrast: "works" | "fails"
  const [verdict, setVerdict] = useState(null);
  const [tried, setTried] = useState(null);       // { fen, from, to }
  const [lineStep, setLineStep] = useState(0);

  useEffect(() => {
    let live = true;
    fetch(`${API}/study/${encodeURIComponent(puzzleId)}`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("unavailable"))))
      .then((body) => {
        if (!live) return;
        setData(body);
        track(ANALYTICS_EVENTS.STUDY_GAME_VIEWED, { surface: fromToday ? "day_card" : "direct" });
      })
      .catch(() => live && setError("This game could not be loaded."));
    return () => { live = false; };
  }, [puzzleId, fromToday]);

  const before = useMemo(() => walk(data?.moves_before), [data]);
  const idea = useMemo(() => walk(data?.solution, data?.pause_fen), [data]);
  const actual = useMemo(() => walk(data?.game_after, data?.pause_fen), [data]);
  const contrast = data?.contrast || null;
  const contrastLine = useMemo(
    () => (contrast ? walk([contrast.idea, ...(contrast.reply || [])], contrast.fen) : []),
    [contrast]);
  const defenceMove = useMemo(() => {
    if (!contrast) return null;
    try {
      return new Chess(contrast.before_fen).move(contrast.defence);
    } catch {
      return null;
    }
  }, [contrast]);
  const total = before.length - 1;
  const ideaSteps = data?.solution_steps || [];

  const answerMove = useMemo(() => {
    if (!data || !verdict || verdict.correct || !verdict.answer_san) return null;
    try {
      return new Chess(data.pause_fen).move(verdict.answer_san);
    } catch {
      return null;
    }
  }, [data, verdict]);

  // What the board shows, for the phase: the position, the move that led to
  // it, and any marks.
  const view = useMemo(() => {
    if (!data) return { fen: "start" };
    const pause = before[before.length - 1] || {};
    if (phase === "replay") {
      const p = before[step] || before[0];
      return { fen: p.fen, lastMove: p.from ? [p.from, p.to] : null };
    }
    if (phase === "ask") return { fen: data.pause_fen, lastMove: pause.from ? [pause.from, pause.to] : null };
    if (phase === "verdict") {
      return {
        fen: tried?.fen || data.pause_fen,
        lastMove: tried ? [tried.from, tried.to] : null,
        arrows: answerMove ? [[answerMove.from, answerMove.to, "green"]] : [],
      };
    }
    if (phase === "idea") {
      const p = idea[lineStep] || idea[0];
      const s = ideaSteps[lineStep - 1];
      const arrows = (s?.arrows || []).map(([a, b]) => [a, b, "red"]);
      return {
        fen: p.fen,
        lastMove: p.from ? [p.from, p.to] : null,
        arrows,
        highlights: (s?.arrows || []).map(([, b]) => ({ square: b, kind: "target" })),
      };
    }
    if (phase === "contrast") {
      if (!guess) return { fen: contrast.fen, lastMove: defenceMove ? [defenceMove.from, defenceMove.to] : null };
      const p = contrastLine[lineStep] || contrastLine[0];
      return { fen: p.fen, lastMove: p.from ? [p.from, p.to] : null };
    }
    const p = actual[lineStep] || actual[0];
    return { fen: p.fen, lastMove: p.from ? [p.from, p.to] : null };
  }, [data, phase, step, tried, lineStep, before, idea, actual, ideaSteps, answerMove, contrast, contrastLine,
    defenceMove, guess]);

  const onDrop = useCallback((from, to) => {
    if (phase !== "ask" || !data) return false;
    const g = new Chess(data.pause_fen);
    let played;
    try {
      played = g.move({ from, to, promotion: "q" });
    } catch {
      return false;
    }
    if (!played) return false;
    setTried({ fen: g.fen(), from: played.from, to: played.to });
    fetch(`${API}/training/theme/attempt`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ position_id: data.position_id, move_uci: `${played.from}${played.to}${played.promotion || ""}`, topic: data.topic }),
    })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("rejected"))))
      .then((v) => {
        setVerdict(v);
        setPhase("verdict");
        track(ANALYTICS_EVENTS.STUDY_GAME_ANSWERED, { outcome: v.correct ? "correct" : "incorrect" });
      })
      .catch(() => setError("That answer could not be sent. Try again."));
    return true;
  }, [phase, data]);

  if (error) {
    return (
      <Layout user={user}>
        <div className="mx-auto max-w-[620px] px-6 py-8"><p className="text-body text-foreground">{error}</p></div>
      </Layout>
    );
  }
  if (!data) {
    return (
      <Layout user={user}>
        <div className="mx-auto max-w-[620px] px-6 py-8"><p className="text-body text-muted-foreground">Loading…</p></div>
      </Layout>
    );
  }

  const solverWord = data.solver === "black" ? "Black" : "White";
  const STEPS = stepsFor(Boolean(contrast));
  const now = stepOf(phase, Boolean(contrast));
  const toGame = () => { setLineStep(0); setPhase("game"); };

  const nextButton = (label, onClick, testId) => (
    <button type="button" onClick={onClick} data-testid={testId}
      className="cg-primary-action inline-flex min-h-[44px] items-center gap-2">
      {label} <ChevronRight className="h-4 w-4" />
    </button>
  );
  const backButton = (onClick, testId, disabled) => (
    <button type="button" onClick={onClick} data-testid={testId} disabled={disabled}
      aria-label="Back one move"
      className="cg-secondary-action inline-flex min-h-[44px] items-center gap-2 disabled:opacity-40">
      <ArrowLeft className="h-4 w-4" /> Back
    </button>
  );

  const ideaDone = lineStep >= data.solution.length;
  const current = ideaSteps[lineStep - 1];

  return (
    <Layout user={user}>
      <div className="experience-page mx-auto w-full max-w-[1080px] px-4 py-6 sm:px-6 lg:py-10" data-testid="study-game">
        <header className="max-w-[640px]">
          <p className="cg-eyebrow">A game to study</p>
          <h1 className="mt-2 font-heading text-title text-foreground">{data.idea_title}</h1>
          <p className="mt-2 text-body text-muted-foreground">
            A real game{data.opening ? ` in the ${data.opening}` : ""}, played by people near your level.
            {" "}You are {solverWord}.
          </p>
        </header>

        <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,540px)_minmax(0,1fr)] lg:items-start lg:gap-10">
          {/* The product's own board, not a second library (see e4ff2b369). */}
          <div className="w-full max-w-[540px] mx-auto lg:mx-0">
            <div className="experience-board-stage">
              <div className="aspect-square w-full overflow-hidden">
                <LichessBoard
                  fen={view.fen}
                  orientation={data.solver === "black" ? "black" : "white"}
                  interactive={phase === "ask"}
                  viewOnly={phase !== "ask"}
                  showDests={phase === "ask"}
                  lastMove={view.lastMove || null}
                  arrows={view.arrows || []}
                  highlights={view.highlights || []}
                  onMove={(m) => m && onDrop(m.from, m.to)}
                />
              </div>
            </div>
          </div>

          <section className="min-w-0 rounded-card border border-border/70 bg-card p-5 sm:p-6" aria-live="polite">
            <ol className="flex flex-wrap items-center gap-x-3 gap-y-2" data-testid="study-steps">
              {STEPS.map((label, i) => (
                <li key={label} data-testid={`study-step-${i}`}
                  data-state={i < now ? "done" : i === now ? "current" : "todo"}
                  className={`inline-flex items-center gap-1.5 text-note ${i === now
                    ? "font-semibold text-foreground"
                    : i < now ? "text-muted-foreground" : "text-muted-foreground/60"}`}>
                  <span className={`inline-flex h-5 w-5 items-center justify-center rounded-full text-[11px] ${i < now
                    ? "bg-primary text-primary-foreground"
                    : i === now ? "border-2 border-primary text-foreground" : "border border-border"}`}>
                    {i < now ? <Check className="h-3 w-3" /> : i + 1}
                  </span>
                  {label}
                </li>
              ))}
            </ol>

            <div className="mt-5 border-t border-border/60 pt-5" data-testid={`study-${phase}`}>
              {phase === "replay" && (
                <>
                  <p className="text-body text-foreground">
                    Watch the game. It stops at the moment that matters.
                  </p>
                  <p className="mt-1 text-note text-muted-foreground">
                    {step === 0 ? "The start position." : `Move ${step} of ${total}.`}
                  </p>
                  <MoveStrip positions={before} at={step} testId="study-moves" />
                  <div className="mt-5 flex flex-wrap gap-3">
                    {step > 0 && backButton(() => setStep(step - 1), "study-back")}
                    {nextButton(step < total ? "Next move" : "To the moment", () => (step < total ? setStep(step + 1) : setPhase("ask")), "study-next")}
                    {step < total && (
                      <button type="button" data-testid="study-skip"
                        onClick={() => { setStep(total); setPhase("ask"); }}
                        className="cg-secondary-action inline-flex min-h-[44px] items-center gap-2">
                        Skip to the moment
                      </button>
                    )}
                  </div>
                </>
              )}

              {phase === "ask" && (
                <>
                  <p className="text-lead font-semibold text-foreground">What would you play here?</p>
                  <p className="mt-2 text-body text-muted-foreground">
                    {solverWord} to move. Move a piece on the board.
                  </p>
                  <p className="mt-4 rounded-lg bg-muted/60 px-4 py-3 text-note text-foreground">
                    <span className="font-semibold">Hint: </span>{data.idea_text}
                  </p>
                </>
              )}

              {phase === "verdict" && verdict && (
                <>
                  <p className="inline-flex items-center gap-2 text-lead font-semibold text-foreground">
                    {verdict.correct ? <Check className="h-5 w-5 text-emerald-600" /> : <X className="h-5 w-5 text-amber-600" />}
                    {verdict.correct ? "That is the move." : `Not this one. The move was ${verdict.answer_san}.`}
                  </p>
                  {!verdict.correct && answerMove && (
                    <p className="mt-2 text-body text-muted-foreground">The green arrow shows it.</p>
                  )}
                  <div className="mt-5">{nextButton("See why it works", () => { setLineStep(0); setPhase("idea"); }, "study-to-idea")}</div>
                </>
              )}

              {phase === "idea" && (
                <>
                  {lineStep === 0 && (
                    <p className="text-body text-foreground">
                      Step through the line one move at a time. {data.idea_text}
                    </p>
                  )}
                  {current && !ideaDone && (
                    <>
                      <p className="text-note font-semibold text-muted-foreground">
                        {idea[lineStep]?.label}
                      </p>
                      <p className="mt-1 text-lead text-foreground" data-testid="study-idea-note">{current.note}</p>
                    </>
                  )}
                  {ideaDone && (
                    <div data-testid="study-idea-end">
                      <p className="text-note font-semibold text-muted-foreground">
                        {idea[lineStep]?.label}
                      </p>
                      {current?.note && <p className="mt-1 text-body text-foreground">{current.note}</p>}
                      {data.outcome && (
                        <p className="mt-4 text-lead font-semibold text-foreground" data-testid="study-outcome">{data.outcome}</p>
                      )}
                      <p className="mt-4 rounded-lg bg-muted/60 px-4 py-3 text-body text-foreground">
                        <span className="font-semibold">The idea: </span>{data.idea_text}
                      </p>
                    </div>
                  )}
                  <MoveStrip positions={idea} at={lineStep} testId="study-idea-moves" />
                  <div className="mt-5 flex flex-wrap gap-3">
                    {lineStep > 0 && backButton(() => setLineStep(lineStep - 1), "study-idea-back")}
                    {!ideaDone
                      ? nextButton(lineStep === 0 ? `Play ${data.solution[0]}` : "Next move", () => setLineStep(lineStep + 1), "study-idea-next")
                      : contrast
                        ? nextButton("When it would not work", () => { setLineStep(0); setGuess(null); setPhase("contrast"); }, "study-to-contrast")
                        : nextButton("What happened in the game", toGame, "study-to-game")}
                  </div>
                </>
              )}

              {phase === "contrast" && contrast && (
                <>
                  <p className="text-lead font-semibold text-foreground" data-testid="study-contrast-question">
                    {contrast.question}
                  </p>
                  {!guess && (
                    <div className="mt-5 flex flex-wrap gap-3">
                      <button type="button" data-testid="study-contrast-works" onClick={() => setGuess("works")}
                        className="cg-secondary-action inline-flex min-h-[44px] items-center gap-2">
                        Yes, it still works
                      </button>
                      <button type="button" data-testid="study-contrast-fails" onClick={() => setGuess("fails")}
                        className="cg-secondary-action inline-flex min-h-[44px] items-center gap-2">
                        No, it fails
                      </button>
                    </div>
                  )}
                  {guess && (
                    <div data-testid="study-contrast-answer">
                      <p className="mt-3 inline-flex items-center gap-2 text-body font-semibold text-foreground">
                        {guess === "fails" ? <Check className="h-5 w-5 text-emerald-600" /> : <X className="h-5 w-5 text-amber-600" />}
                        {guess === "fails" ? "Right." : "Not this time."}
                      </p>
                      <p className="mt-1 text-body text-foreground">{contrast.answer}</p>
                      <MoveStrip positions={contrastLine} at={lineStep} testId="study-contrast-moves" />
                      {lineStep >= contrastLine.length - 1 && (
                        <p className="mt-4 rounded-lg bg-muted/60 px-4 py-3 text-body text-foreground" data-testid="study-contrast-lesson">
                          {contrast.lesson}
                        </p>
                      )}
                      <div className="mt-5 flex flex-wrap gap-3">
                        {lineStep > 0 && backButton(() => setLineStep(lineStep - 1), "study-contrast-back")}
                        {lineStep < contrastLine.length - 1
                          ? nextButton(lineStep === 0 ? `Play ${contrast.idea}` : "Next move", () => setLineStep(lineStep + 1), "study-contrast-next")
                          : nextButton("What happened in the game", toGame, "study-to-game")}
                      </div>
                    </div>
                  )}
                </>
              )}

              {phase === "game" && (
                <>
                  <p className="text-body text-foreground">
                    {data.found_in_game
                      ? `In the game, ${solverWord} found it.`
                      : `In the game, ${solverWord} missed it and played ${data.game_after[0] || "something else"}.`}
                    {" "}{RESULT_WORDS[data.result] || ""}
                  </p>
                  <MoveStrip positions={actual} at={lineStep} testId="study-game-moves" />
                  <div className="mt-5 flex flex-wrap gap-3">
                    {lineStep > 0 && backButton(() => setLineStep(lineStep - 1), "study-game-back")}
                    {lineStep < actual.length - 1 && (
                      <button type="button" onClick={() => setLineStep(lineStep + 1)} data-testid="study-game-next"
                        className={`${fromToday ? "cg-secondary-action" : "cg-primary-action"} inline-flex min-h-[44px] items-center gap-2`}>
                        Next move in the game <ChevronRight className="h-4 w-4" />
                      </button>
                    )}
                    {fromToday && (
                      <button type="button" onClick={() => navigate("/home")} data-testid="study-back-today"
                        className="cg-primary-action inline-flex min-h-[44px] items-center gap-2">
                        Back to today <ArrowRight className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                </>
              )}
            </div>
          </section>
        </div>
      </div>
    </Layout>
  );
}
