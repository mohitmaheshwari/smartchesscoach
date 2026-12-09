/**
 * One coaching moment inside a live game.
 *
 * It appears only when the one thing this session is about actually happened,
 * and it never blocks the board: the student may answer, or ignore it and play
 * on.
 *
 * The important rule here is that HOW he answers is the coach's choice for this
 * position, carried on `input_mode`, and this component branches on it. The
 * Game Review version of this card drew a row of option buttons regardless of
 * input_mode, which is what made that moment a questionnaire no matter what the
 * backend offered -- so the branch is the point of this file, not decoration.
 *
 *   options   choices the coach wrote for THIS board (never a fixed vocabulary)
 *   text      his own words
 *   board     he plays the line out on the real board. Nothing answers back --
 *             both sides are his, because what is being learned is the reply HE
 *             expected. He can still type instead if he would rather say it.
 *   none      the coach said its piece and asked nothing
 *
 * Extracted from CoachPlaySidebar so it can be tested on its own: nothing in
 * the suite ever rendered it while it lived inside a 2,000-line sidebar.
 */
import React, { useEffect, useRef, useState } from "react";

const EYEBROW = {
  appreciate: "Well spotted",
  ask: "Your coach is asking",
};

export default function SessionMomentCard({
  moment,
  replying = false,
  onAnswer,
  onDismiss,
  /* the line he is playing out on the real board, when the coach asked for one */
  line = null,
  onUndoLineMove,
}) {
  const [draft, setDraft] = useState("");
  const replyRef = useRef(null);
  const answeredNow = Boolean(moment?.answered);

  // Put the REPLY in front of him when it lands, not the top of the card.
  // Measured on a phone at 390x844: left alone the sheet sits scrolled past the
  // card and he reads the tail of the sentence ("...continues Kxf1 Kd6");
  // scrolled to the card's top he reads the question again with the reply below
  // the fold. The thing he is waiting for is the answer.
  useEffect(() => {
    // jsdom has no scrollIntoView, and a missing scroll must never be an
    // exception in the middle of the coach answering him.
    if (answeredNow && typeof replyRef.current?.scrollIntoView === "function") {
      replyRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [answeredNow]);

  if (!moment) return null;

  const mode = moment.input_mode || "none";
  const options = moment.options || [];
  const answered = Boolean(moment.answered);
  const said = moment.answeredWith || {};

  const submitText = (event) => {
    event.preventDefault();
    const value = (draft || "").trim();
    if (!value || replying) return;
    onAnswer?.({ text: value });
    setDraft("");
  };

  return (
    <div
      className={`rounded-lg border px-3.5 py-3 ${
        moment.action === "appreciate"
          ? "border-emerald-300 bg-emerald-500/10 dark:border-emerald-900/50"
          : "border-primary/30 bg-primary/5"
      }`}
      data-testid="session-moment-card"
    >
      <p className="text-meta uppercase tracking-[0.2em] text-muted-foreground font-semibold mb-1.5">
        {EYEBROW[moment.action] || "Your coach"}
      </p>
      <p
        className="text-note leading-relaxed text-foreground"
        data-testid="session-moment-text"
      >
        {moment.text}
      </p>

      {!answered && mode === "options" && options.length > 0 && (
        <div
          className="mt-3 flex flex-col gap-1.5"
          data-testid="session-moment-options"
        >
          {options.map((opt, i) => (
            <button
              key={`${i}-${opt}`}
              type="button"
              disabled={replying}
              onClick={() => onAnswer?.({ option: opt })}
              className="w-full text-left rounded-md border border-border/70 bg-background/60 px-3 py-2 text-note leading-snug text-foreground transition hover:border-primary/50 hover:bg-primary/5 disabled:opacity-50"
              data-testid={`session-moment-option-${i}`}
            >
              {opt}
            </button>
          ))}
        </div>
      )}

      {!answered && mode === "board" && line && (
        <div className="mt-3" data-testid="session-moment-board">
          <p className="text-meta leading-snug text-muted-foreground">
            Play it out on the board — your move and the reply you expected.
            Nothing answers back, so play both sides as you saw it.
          </p>
          <p
            className="mt-2 min-h-5 font-mono text-meta text-foreground"
            data-testid="session-moment-line"
          >
            {line.moves.length ? line.moves.join("  ") : "—"}
          </p>
          <div className="mt-2 flex items-center gap-3">
            <button
              type="button"
              disabled={replying || !line.moves.length}
              onClick={() => onAnswer?.({ moves: line.moves })}
              className="rounded-md bg-primary px-3 py-1.5 text-meta font-semibold text-primary-foreground disabled:opacity-40"
              data-testid="session-moment-send-line"
            >
              {replying ? "Sending…" : "That was my line"}
            </button>
            <button
              type="button"
              disabled={replying || !line.moves.length}
              onClick={() => onUndoLineMove?.()}
              className="text-meta font-medium text-muted-foreground hover:underline disabled:opacity-40"
              data-testid="session-moment-undo"
            >
              Take back
            </button>
          </div>
        </div>
      )}

      {!answered && (mode === "text" || mode === "board") && (
        <form
          className="mt-3 space-y-2"
          data-testid="session-moment-text-form"
          onSubmit={submitText}
        >
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            disabled={replying}
            rows={2}
            placeholder="In your own words…"
            className="w-full resize-none rounded-md border border-border/70 bg-background/60 px-3 py-2 text-note leading-snug text-foreground placeholder:text-muted-foreground/70 focus:border-primary/50 focus:outline-none disabled:opacity-50"
            data-testid="session-moment-input"
          />
          <div className="flex items-center gap-3">
            <button
              type="submit"
              disabled={replying || !(draft || "").trim()}
              className="rounded-md bg-primary px-3 py-1.5 text-meta font-semibold text-primary-foreground disabled:opacity-40"
              data-testid="session-moment-send"
            >
              {replying ? "Sending…" : "Tell the coach"}
            </button>
            {/* Skipping must not cost him the lesson. */}
            <button
              type="button"
              disabled={replying}
              onClick={() => onAnswer?.({ skipped: true })}
              className="text-meta font-medium text-muted-foreground hover:underline disabled:opacity-50"
              data-testid="session-moment-skip"
            >
              Not now
            </button>
          </div>
        </form>
      )}

      {!answered && mode === "none" && (
        <button
          type="button"
          onClick={() => onDismiss?.()}
          className="mt-3 text-meta font-medium text-primary hover:underline"
          data-testid="session-moment-continue"
        >
          Keep playing
        </button>
      )}

      {answered && (
        <div ref={replyRef} className="mt-2.5 space-y-2"
             data-testid="session-moment-answered">
          {(said.text || said.option) && (
            <p className="text-meta leading-snug text-muted-foreground italic">
              You said: {said.text || said.option}
            </p>
          )}
          {said.moves?.length > 0 && (
            <p
              className="font-mono text-meta leading-snug text-muted-foreground"
              data-testid="session-moment-said-line"
            >
              You played: {said.moves.join("  ")}
            </p>
          )}
          {said.skipped && (
            <p className="text-meta leading-snug text-muted-foreground italic">
              You skipped this one.
            </p>
          )}
          {moment.followUp && (
            <p
              className="text-note leading-relaxed text-foreground"
              data-testid="session-moment-reply"
            >
              {moment.followUp}
            </p>
          )}
          <button
            type="button"
            onClick={() => onDismiss?.()}
            className="text-meta font-medium text-primary hover:underline"
            data-testid="session-moment-continue"
          >
            Keep playing
          </button>
        </div>
      )}
    </div>
  );
}
