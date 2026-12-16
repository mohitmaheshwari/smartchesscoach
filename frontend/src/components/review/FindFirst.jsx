/**
 * "Find the better move" asks first, then shows (USER_TEST report 14 Dec,
 * item 1; option A, decided by the coordinator).
 *
 * The daily plan's fix:find row opens /game/<id>?move=N&find=1. Only that
 * `find=1` brings this panel: a plain /game/<id> opens exactly as before.
 * The board is the position before his move N. His guess goes to the same
 * verified grader the review used (/lab/evaluate-move, stored in
 * puzzle_attempts as "<game>_m<N>"), and that stored attempt is what ticks
 * the row (services/daily_plan.find_attempts). Right or wrong, the review
 * then opens at move N, where its card shows the better move and its
 * checked reason.
 *
 * When the position is a step of the student's AI lesson
 * (GET /lab/ai-lesson-step/<puzzle id>, services/ai_lessons.py), the panel
 * asks the lesson's own question, with its hint behind a button. Opening the
 * hint is sent with the guess as hint_used, so the answer counts as helped.
 */
import { useEffect, useMemo, useState } from "react";
import { Chess } from "chess.js";
import LichessBoard from "@/components/LichessBoard";
import { API } from "@/App";
import usePuzzleSubmissionIdentity from "@/hooks/usePuzzleSubmissionIdentity";

/** His own move N in the stored analysis: {fen, played}, or null. */
export function findMoment(analysis, moveNumber) {
  const evals = analysis?.stockfish_analysis?.move_evaluations || [];
  const n = Number(moveNumber);
  const row = evals.find((e) => Number(e?.move_number) === n && !e?.is_opponent_move);
  if (!row?.fen_before) return null;
  const their = theirLastMove(evals, n, row.fen_before);
  return { fen: row.fen_before, played: row.move || row.move_san || "", ...(their ? { their } : {}) };
}

/** The opponent's move just before move N, found on the board: the one legal
    move from the student's previous position that gives this one. Opponent
    moves have no rows of their own. null when it cannot be found. */
export function theirLastMove(evals, n, fen) {
  const prev = evals.find((e) => Number(e?.move_number) === n - 1 && !e?.is_opponent_move);
  if (!prev?.fen_after || !fen) return null;
  const placement = (f) => String(f).split(" ").slice(0, 2).join(" ");
  try {
    const hit = new Chess(prev.fen_after).moves({ verbose: true })
      .find((m) => placement(m.after) === placement(fen));
    return hit ? hit.san : null;
  } catch {
    return null;
  }
}

/** What the coach says after "Is there something here for you?" (Lesson 1,
    "Punish their mistake"). Plain words, no chess claim: the server holds
    the proved truth. */
export function spotLine(out) {
  if (out?.next === "find") {
    return out.correct
      ? "Yes. Their move gave you a chance. Now find the move."
      : "There is something here. Look again, and find the move.";
  }
  return out?.correct
    ? "Right. Their move gave you nothing new this time."
    : "Not this time. Their move gave you nothing new here.";
}

/** UCI for the grader, with the piece a pawn became ("e7e8q"). */
export function guessUci(moveData) {
  const promo = /=([QRBN])/.exec(moveData?.san || "");
  return `${moveData.from}${moveData.to}${promo ? promo[1].toLowerCase() : ""}`;
}

const bare = (san) => String(san || "").replace(/[+#!?]+$/, "");

/** What the coach says after the guess. Never ends at "wrong". */
export function resultLine(result) {
  if (result?.kind !== "right" && result?.played && bare(result.san) === bare(result.played)) {
    return "That is the move you played. Here is the better move, and why.";
  }
  if (result?.kind === "spot_right" || result?.kind === "spot_wrong") {
    return spotLine({ next: "done", correct: result.kind === "spot_right" });
  }
  if (result?.kind === "right") {
    return !result.best || result.best === result.san
      ? `Yes. ${result.san} is the better move. Here is why.`
      : `Yes. ${result.san} works too. Here is the move I checked, and why.`;
  }
  if (result?.kind === "wrong") return `Not ${result.san}. Here is the better move, and why.`;
  return "I could not check a guess on this move. Here is the better move, and why.";
}

/* On a phone the card with the reason sits below the board: once the review
   has drawn it, bring it into view. It loads after the guess, so wait for it
   (a few seconds at most). */
export const REASON_CARD = '[data-testid="move-coaching-card-v5"]';

export function scrollToReason(doc = document, every = 200, most = 40) {
  let tries = 0;
  const timer = setInterval(() => {
    const card = doc.querySelector(REASON_CARD);
    tries += 1;
    if (card || tries >= most) {
      clearInterval(timer);
      if (card && card.scrollIntoView) card.scrollIntoView({ block: "start", behavior: "smooth" });
    }
  }, every);
  return () => clearInterval(timer);
}

export function FindResult({ result }) {
  const tone = result?.kind === "right" ? "border-emerald-600/40" : "border-border";
  return (
    <div className="px-5 pt-4 pb-2" data-testid="find-first-result" data-kind={result?.kind || "unchecked"}>
      <p className={`max-w-[780px] rounded-card border ${tone} bg-card px-4 py-3 text-body text-foreground`}>
        {resultLine(result)}
      </p>
    </div>
  );
}

export default function FindFirst({ gameId, analysis, moveNumber, userColor, onGuessed }) {
  const moment = useMemo(() => findMoment(analysis, moveNumber), [analysis, moveNumber]);
  const [checking, setChecking] = useState(false);
  const [submissionId, rotate] = usePuzzleSubmissionIdentity(moment ? `${gameId}_m${moveNumber}` : null);
  const [step, setStep] = useState(null);
  const [hintShown, setHintShown] = useState(false);
  // Lesson 1: the answer to "Is there something here for you?" ({correct,
  // chance, next}) once the server graded it.
  const [spot, setSpot] = useState(null);
  const [spotError, setSpotError] = useState(false);

  useEffect(() => {
    if (!moment) return undefined;
    let alive = true;
    setStep(null);
    setHintShown(false);
    setSpot(null);
    setSpotError(false);
    fetch(`${API}/lab/ai-lesson-step/${encodeURIComponent(`${gameId}_m${moveNumber}`)}`, { credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => { if (alive) setStep(data?.step || null); })
      .catch((err) => { console.warn("lesson step not loaded; asking as before", err); });
    return () => { alive = false; };
  }, [moment, gameId, moveNumber]);

  if (!moment) return null;
  const color = userColor === "black" ? "black" : "white";
  // Ask the yes / no first; the board waits for it.
  const spotting = !!step?.spot && !spot && !spotError;

  const answerSpot = async (answer) => {
    if (checking) return;
    setChecking(true);
    try {
      const res = await fetch(`${API}/lab/ai-lesson-spot`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ puzzle_id: `${gameId}_m${moveNumber}`, answer }),
      });
      if (!res.ok) throw new Error(`spot ${res.status}`);
      const out = await res.json();
      if (out.next === "done") {
        onGuessed({ kind: out.correct ? "spot_right" : "spot_wrong", played: moment.played });
        return;
      }
      setSpot(out);
    } catch (err) {
      // Not graded and not kept: say so, then ask for the move as before.
      console.warn("spot answer not checked", err);
      setSpotError(true);
    } finally {
      setChecking(false);
    }
  };

  const guess = async (moveData) => {
    if (checking) return;
    setChecking(true);
    const san = moveData?.san || `${moveData.from}-${moveData.to}`;
    try {
      const res = await fetch(`${API}/lab/evaluate-move`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ ...(hintShown ? { hint_used: true } : {}),
          puzzle_id: `${gameId}_m${moveNumber}`,
          user_move: guessUci(moveData),
          submission_id: submissionId,
          // Nothing that names the answer is on screen yet: the server keeps
          // this first guess as an answer given alone (services/answer_memory).
          asked_first: true,
        }),
      });
      rotate();
      if (!res.ok) throw new Error(`grader ${res.status}`);
      const out = await res.json();
      onGuessed({ kind: out.is_correct ? "right" : "wrong", san, best: out.best_move_san || null,
                  played: moment.played });
    } catch {
      onGuessed({ kind: "unchecked", san, played: moment.played });
    }
  };

  return (
    <section className="px-5 py-5" data-testid="find-first">
      <div className="mx-auto flex max-w-[560px] flex-col gap-3">
        <p className="cg-eyebrow !mb-0">{step ? (step.title || "Your lesson") : "Find the better move"}</p>
        <p className="text-lead font-serif leading-snug text-foreground">
          Your game, move {moveNumber}. You played {moment.played}.
        </p>
        {step?.spot && moment.their && (
          <p className="text-body text-foreground" data-testid="find-first-their-move">They just played {moment.their}.</p>
        )}
        {spotting ? (
          <>
            <p className="text-body text-foreground" data-testid="find-first-spot-question">{step.spot_question}</p>
            <div className="flex gap-3" data-testid="find-first-spot">
              {["yes", "no"].map((a) => (
                <button
                  key={a}
                  type="button"
                  data-testid={`find-first-spot-${a}`}
                  disabled={checking}
                  onClick={() => answerSpot(a)}
                  className="min-h-[44px] min-w-[88px] rounded-card border border-border bg-card px-4 text-body font-medium text-foreground disabled:opacity-50"
                >
                  {a === "yes" ? "Yes" : "No"}
                </button>
              ))}
            </div>
          </>
        ) : step ? (
          <>
            {spot && <p className="text-body text-foreground" data-testid="find-first-spot-result">{spotLine(spot)}</p>}
            {spotError && (
              <p className="text-note text-muted-foreground" data-testid="find-first-spot-error">
                I could not check that answer. Find the move on the board.
              </p>
            )}
            <p className="text-body text-foreground" data-testid="find-first-question">{step.question}</p>
            {step.hint && (hintShown ? (
              <p className="text-note text-muted-foreground" data-testid="find-first-hint">{step.hint}</p>
            ) : (
              <button
                type="button"
                data-testid="find-first-hint-button"
                disabled={checking}
                onClick={() => setHintShown(true)}
                className="min-h-[44px] self-start text-note font-medium text-primary underline underline-offset-4 disabled:opacity-50"
              >
                Show a hint
              </button>
            ))}
          </>
        ) : (
          <p className="text-body text-muted-foreground">
            Find a better move on the board before you see the answer.
          </p>
        )}
        <div className="aspect-square w-full max-w-[480px] self-center" data-testid="find-first-board">
          <LichessBoard
            fen={moment.fen}
            orientation={color}
            interactive={!checking && !spotting}
            viewOnly={checking || spotting}
            movableColor={color}
            onMove={guess}
          />
        </div>
        {checking && (
          <p className="text-note text-muted-foreground" data-testid="find-first-checking">Checking your move…</p>
        )}
      </div>
    </section>
  );
}
