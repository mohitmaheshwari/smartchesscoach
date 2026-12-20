/**
 * AskYourCoachHere — "Ask your coach" on the game-review page
 * (ASK_YOUR_COACH_GAME_REVIEW.md, 20 Dec).
 *
 * The same coach as Home and Play with Coach: POST /coach/play/chat,
 * services/coach_chat.py, every existing check on every answer. The only new
 * thing is which board it is about. This box sends the move he is looking at
 * (game id + move number + whose move it is) and NOT a position: the server
 * walks the game's own PGN, so the page cannot ask the coach about a game
 * this student never played.
 *
 * It follows the board. Step to another move and the next question is about
 * that move, which is why the ready questions and the "About ..." line are
 * rebuilt from `move` on every render rather than kept in state.
 */
import { useCallback, useRef, useState } from "react";
import { Loader2 } from "lucide-react";

import { API } from "@/App";

export const WHOLE_GAME = "Where did I lose this game?";
export const PLAN = "What is the plan here?";
export const THEIR_THREAT = "What are they threatening?";
export const WHY_BAD = "Why is this move bad?";
export const WHAT_INSTEAD = "What should I play here?";
const FAILED = "Your coach could not answer just now. Try again in a moment.";

/** What the question is about, as the move list writes it: "14...Nxe4". */
export function aboutLine(move, userWhite) {
  if (!move?.move_san || !move?.move_number) return "";
  const byWhite = Boolean(move.is_user_move) === Boolean(userWhite);
  return `${move.move_number}${byWhite ? "." : "..."}${move.move_san}`;
}

/** The ready questions that fit this place. Order matters: his own mistake
 *  first, because that is what he opened the game to understand.
 *
 *  `cardAsksWhy` is the card's own "Why was this bad?" button, a few lines
 *  above this box. Two buttons asking one question, side by side, is a
 *  choice he should not have to make, so the card keeps the why -- it is
 *  the written, reviewed answer, and its wording already follows the grade
 *  (moveSeverity.whyButtonLabel). He can still type the question here. */
export function readyQuestions(move, faulted, cardAsksWhy = false) {
  if (!move?.move_san) return [WHOLE_GAME];
  if (!move.is_user_move) return [THEIR_THREAT, PLAN, WHOLE_GAME];
  if (!faulted) return [PLAN, WHAT_INSTEAD, WHOLE_GAME];
  return cardAsksWhy
    ? [WHAT_INSTEAD, PLAN, WHOLE_GAME]
    : [WHY_BAD, WHAT_INSTEAD, WHOLE_GAME];
}

export default function AskYourCoachHere({
  gameId,
  move = null,
  userWhite = true,
  faulted = false,
  cardAsksWhy = false,
  className = "",
}) {
  const [turns, setTurns] = useState([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);

  const about = aboutLine(move, userWhite);

  const ask = useCallback(
    async (question) => {
      const text = String(question || "").trim();
      if (!text || inFlight.current || !gameId) return;
      inFlight.current = true;
      setBusy(true);
      setDraft("");
      // A follow-up ("And if he takes?") belongs to the same conversation, so
      // the coach is handed what has been said already.
      const history = turns.flatMap((t) => [
        { role: "user", content: t.question },
        ...(t.answer ? [{ role: "coach", content: t.answer }] : []),
      ]);
      setTurns((prev) => [...prev, { question: text, answer: null, about }]);
      let reply = { answer: FAILED, failed: true };
      try {
        const res = await fetch(`${API}/coach/play/chat`, {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message: text,
            history,
            surface: "game_review",
            game_id: gameId,
            // The full move as the move list numbers it. The server turns it
            // into a half-move with the game's own colour.
            move_number: move?.move_number ?? null,
            is_user_move: move?.is_user_move !== false,
          }),
        });
        if (res.ok) {
          const body = await res.json();
          if (body?.response) {
            reply = { answer: body.response, subject: body.subject_san || "" };
          }
        }
      } catch {
        /* the failed reply above */
      }
      setTurns((prev) => prev.map((t, i) => (i === prev.length - 1 ? { ...t, ...reply } : t)));
      inFlight.current = false;
      setBusy(false);
    },
    [turns, gameId, move, about]
  );

  return (
    <section data-testid="review-ask-coach" className={className}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <p className="text-meta font-medium uppercase tracking-[0.22em] text-primary">Ask your coach</p>
        {about && (
          <p data-testid="review-ask-about" className="text-note text-muted-foreground">
            About {about}
          </p>
        )}
      </div>

      {turns.length > 0 && (
        <div className="mt-4 space-y-5">
          {turns.map((t, i) => (
            <div key={i} data-testid="review-ask-turn">
              <p className="text-note text-muted-foreground">
                {t.question}
                {t.about && <span className="ml-2 opacity-70">({t.about})</span>}
              </p>
              {t.answer === null ? (
                <p
                  data-testid="review-ask-thinking"
                  className="mt-1 inline-flex items-center gap-2 text-body text-muted-foreground"
                >
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Your coach is thinking…
                </p>
              ) : (
                <p
                  data-testid="review-ask-answer"
                  className="mt-1 text-body leading-relaxed text-foreground"
                >
                  {t.answer}
                </p>
              )}
            </div>
          ))}
        </div>
      )}

      <div className="mt-3 flex flex-wrap gap-2">
        {readyQuestions(move, faulted, cardAsksWhy).map((q) => (
          <button
            key={q}
            type="button"
            disabled={busy}
            data-testid="review-ask-ready"
            onClick={() => ask(q)}
            className="rounded-full border border-border/70 px-3 py-1.5 text-note text-foreground hover:border-primary/60 disabled:opacity-50"
          >
            {q}
          </button>
        ))}
      </div>

      <form
        className="mt-4 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          ask(draft);
        }}
      >
        <input
          data-testid="review-ask-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          maxLength={500}
          placeholder={about ? `Ask about ${about}` : "Ask about this game"}
          aria-label="Ask your coach"
          className="min-w-0 flex-1 rounded-lg border border-border/70 bg-background px-3 py-2 text-body text-foreground placeholder:text-muted-foreground focus:border-primary/70 focus:outline-none"
        />
        <button
          type="submit"
          disabled={busy || !draft.trim()}
          className="rounded-lg bg-primary px-4 py-2 text-note font-medium text-primary-foreground disabled:opacity-50"
        >
          Ask
        </button>
      </form>
    </section>
  );
}
