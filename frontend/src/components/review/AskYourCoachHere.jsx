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
import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, X } from "lucide-react";

import { API } from "@/App";

export const WHOLE_GAME = "Where did I lose this game?";
export const PLAN = "What is the plan here?";
export const THEIR_THREAT = "What are they threatening?";
export const WHY_BAD = "Why is this move bad?";
export const WHAT_INSTEAD = "What should I play here?";
const FAILED = "Your coach could not answer just now. Try again in a moment.";
/* Tailwind's sm breakpoint: under it the review is one column. */
const PHONE_WIDTH = "(max-width: 639px)";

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
  /* On a phone the box sat under the card, so reading an answer pushed the
     board off the top of the screen -- and the answer is about a move he can
     only follow on the board. On a phone it opens as a sheet over the bottom
     of the screen instead, and the board stays where it is.

     Left null, the box asks the SCREEN whether it is a phone. The review's
     own `wide` could not answer it: `wide` is true only in the new phone
     review on a computer, so `!wide` called a 1440px desktop a phone and put
     the sheet over it (shot run, 20 Dec). Tests pass it to force either. */
  phone = null,
  boardRef = null,
  className = "",
}) {
  const [turns, setTurns] = useState([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const inFlight = useRef(false);

  /* Is this open at all? Asked once, with a GET that says nothing to the
     coach. Until the answer comes back, and for ever if it is 404, this
     renders nothing: the student is never shown a coach that cannot answer.
     Closed is the default, so a failed check hides it too. */
  const [available, setAvailable] = useState(null);
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`${API}/coach/play/chat/available`, {
          credentials: "include",
        });
        if (alive) setAvailable(res.ok);
      } catch {
        if (alive) setAvailable(false);
      }
    })();
    return () => { alive = false; };
  }, []);

  const about = aboutLine(move, userWhite);
  const [narrow, setNarrow] = useState(
    () => (typeof window !== "undefined" && window.matchMedia
      ? window.matchMedia(PHONE_WIDTH).matches : false));
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return undefined;
    const mq = window.matchMedia(PHONE_WIDTH);
    const read = (e) => setNarrow(Boolean(e.matches));
    read(mq);
    mq.addEventListener?.("change", read);
    return () => mq.removeEventListener?.("change", read);
  }, []);
  const onPhone = phone === null ? narrow : Boolean(phone);
  const sheet = onPhone && open;

  /* Stepping to another move closes the sheet: the question it was holding
     was about the move he has just left. */
  const at = move ? `${move.move_number}/${move.move_san}` : "";
  useEffect(() => { setOpen(false); }, [at]);

  /* The board first, then the sheet over the bottom of it. */
  useEffect(() => {
    if (!sheet) return undefined;
    const board = boardRef?.current;
    if (board?.scrollIntoView) {
      board.scrollIntoView({ block: "start", behavior: "smooth" });
    }
    return undefined;
  }, [sheet, boardRef]);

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

  /* Nothing at all until the route says it is open. Below every hook, so the
     hook order never changes when the answer arrives. Closed is the default
     and a failed check counts as closed, so the student is never shown a
     coach that cannot answer. */
  if (available !== true) return null;

  /* On a phone, before the sheet is open: the label and the ready questions,
     and nothing else. Tapping one opens the sheet and asks it, so he never
     taps twice to get an answer. */
  if (onPhone && !open) {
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
        <div className="mt-3 flex flex-wrap gap-2">
          {readyQuestions(move, faulted, cardAsksWhy).map((q) => (
            <button
              key={q}
              type="button"
              data-testid="review-ask-ready"
              onClick={() => { setOpen(true); ask(q); }}
              className="rounded-full border border-border/70 px-3 py-1.5 text-note text-foreground hover:border-primary/60"
            >
              {q}
            </button>
          ))}
          <button
            type="button"
            data-testid="review-ask-open"
            onClick={() => setOpen(true)}
            className="rounded-full border border-dashed border-border/70 px-3 py-1.5 text-note text-muted-foreground"
          >
            Ask something else
          </button>
        </div>
      </section>
    );
  }

  return (
    <section
      data-testid="review-ask-coach"
      data-sheet={sheet ? "open" : undefined}
      className={sheet
        /* Over the bottom of the screen, with its own scroll, clear of the
           phone's home bar AND of the app's own bottom nav.
           38vh, not 52: at 52 the sheet covered the bottom row of the board,
           which is the one thing it exists to keep on screen (coordinator,
           21 Dec, reading the shots). A phone board is about a screen width
           tall, so the sheet has to start below it. */
        ? "fixed inset-x-0 bottom-0 z-40 max-h-[38vh] overflow-y-auto rounded-t-2xl "
          + "border-t border-border bg-background p-4 shadow-[0_-8px_24px_rgba(0,0,0,0.18)] "
          + "pb-[calc(5rem+env(safe-area-inset-bottom,0px))]"
        : className}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <p className="text-meta font-medium uppercase tracking-[0.22em] text-primary">Ask your coach</p>
        {about && (
          <p data-testid="review-ask-about" className="text-note text-muted-foreground">
            About {about}
          </p>
        )}
        {sheet && (
          <button
            type="button"
            data-testid="review-ask-close"
            aria-label="Close"
            onClick={() => setOpen(false)}
            className="ml-auto rounded-full p-1 text-muted-foreground hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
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

      <form
        className="mt-3 flex gap-2"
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

    </section>
  );
}
