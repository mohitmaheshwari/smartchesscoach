/**
 * One coaching interaction, in Game Review
 * (docs/coaching_conversations_scope.md §4).
 *
 * This is what replaces the nine-option grid at a moment the coach has something
 * to say. It is not a questionnaire with nicer wording: the coach may ask,
 * explain, demonstrate, appreciate or say nothing, it chooses the way the student
 * answers, and skipping costs him nothing.
 *
 * The static grid is NOT removed. When the coach has nothing to say, or the pilot
 * flag is off, the review renders exactly as it does today.
 */
import { ArrowRight, Loader2, RotateCcw, Undo2 } from "lucide-react";

const ACT_LABEL = {
  ask: "Your coach is asking",
  explain: "Your coach",
  demonstrate: "Your coach",
  appreciate: "Worth noticing",
};

function CoachSays({ act, compact }) {
  return (
    <>
      <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-emerald-800 dark:text-emerald-300">
        {ACT_LABEL[act.kind] || "Your coach"}
      </p>
      <h2
        className={`font-serif leading-snug text-slate-950 dark:text-zinc-100 ${compact ? "mt-1 text-lg" : "mt-2 text-2xl"}`}
        data-testid="coaching-conversation-text"
      >
        {act.text}
      </h2>
    </>
  );
}

/** compact: on a phone, where the board and the next move have to stay close. */
export default function CoachingConversationPanel({ cc, moveNumber, compact = false }) {
  const { turn, follow, busy, error } = cc;

  if (busy && !turn) {
    return (
      <div
        className="rounded-2xl border border-emerald-200/70 dark:border-emerald-500/30 bg-emerald-50/40 dark:bg-emerald-500/10 px-5 py-6"
        data-testid="coaching-conversation-loading"
      >
        <p className="flex items-center gap-2 text-sm text-emerald-900 dark:text-emerald-300">
          <Loader2 className="h-4 w-4 animate-spin" />
          Looking at this position with you…
        </p>
      </div>
    );
  }

  if (!turn || Number(turn.moveNumber) !== Number(moveNumber)) return null;

  // The coach could not read the move. That says nothing about the move, so
  // neither does this; trying again costs an engine run, so he presses for it.
  if (turn.failed) {
    return (
      <div
        className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 dark:border-white/10 bg-slate-50 dark:bg-white/5 px-5 py-4"
        data-testid="coaching-conversation-failed"
      >
        <p className="text-sm leading-6 text-slate-600 dark:text-zinc-400">
          Your coach couldn't read this move just now.
        </p>
        <button
          type="button"
          disabled={busy}
          onClick={() => cc.retry()}
          className="inline-flex min-h-11 items-center gap-1.5 rounded-xl border border-slate-200 dark:border-white/10 bg-white dark:bg-card px-4 py-2 text-sm font-medium text-slate-700 dark:text-zinc-300 hover:bg-slate-50 dark:hover:bg-white/5 disabled:opacity-40"
          data-testid="coaching-conversation-retry"
        >
          <RotateCcw className="h-3.5 w-3.5" /> Try again
        </button>
      </div>
    );
  }

  // The coach looked and had nothing to say. Then it says nothing: the card
  // below already speaks for the move, and "Your coach has nothing to add on
  // this move" above a card that explains a blunder read as a contradiction
  // (tester, 2026-12-14, on all three games). "Fine" is the engine's word,
  // said only when it said so.
  if (turn.silent || turn.act?.kind === "silent") {
    if (!turn.engineSaysFine) return null;
    return (
      <div
        className="rounded-2xl border border-slate-200 dark:border-white/10 bg-slate-50 dark:bg-white/5 px-5 py-4"
        data-testid="coaching-conversation-silent"
      >
        <p className="text-sm leading-6 text-slate-600 dark:text-zinc-400">This move was fine.</p>
      </div>
    );
  }

  const act = turn.act;
  const mode = act.input_mode || "none";
  const demo = cc.demo;

  // ------------------------------------------------- he has already answered
  if (follow) {
    return (
      <div className="space-y-4" data-testid="coaching-conversation-follow">
        <div className="rounded-2xl border border-emerald-200/70 dark:border-emerald-500/30 bg-gradient-to-br from-emerald-50 dark:from-emerald-500/10 to-white dark:to-card px-5 py-4">
          <CoachSays act={act} compact={compact} />
        </div>

        {follow.skipped ? (
          <>
            <p className="text-sm italic text-slate-500 dark:text-zinc-400">You skipped this one.</p>
            {/* Skipping must not cost him the teaching. The coach wrote this
                line for exactly this case, so it is shown whether or not the
                coach also had something further to say. */}
            {act.if_skipped && (
              <div
                className="rounded-2xl border border-slate-200 dark:border-white/10 bg-white dark:bg-card px-5 py-4"
                data-testid="coaching-conversation-skipped-explanation"
              >
                <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500 dark:text-zinc-400">
                  Still worth knowing
                </p>
                <p className="mt-2 text-[15px] leading-7 text-slate-800 dark:text-zinc-200">
                  {act.if_skipped}
                </p>
              </div>
            )}
          </>
        ) : (
          <div className="rounded-2xl border border-slate-200 dark:border-white/10 bg-white dark:bg-card px-5 py-4">
            <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500 dark:text-zinc-400">
              You said
            </p>
            {follow.moves?.length > 0 && (
              <p className="mt-2 font-mono text-sm text-slate-800 dark:text-zinc-200">
                {follow.moves.join("  ")}
              </p>
            )}
            {follow.said && (
              <p className="mt-2 text-sm leading-6 text-slate-700 dark:text-zinc-300">{follow.said}</p>
            )}
            {follow.option && (
              <p className="mt-2 text-sm leading-6 text-slate-700 dark:text-zinc-300">{follow.option}</p>
            )}
            {follow.disagreed && (
              <p className="mt-2 text-xs font-medium text-amber-700 dark:text-amber-300">
                You told the coach it had this wrong.
              </p>
            )}
          </div>
        )}

        {follow.act?.kind === "silent" ? (
          follow.skipped ? null : (
            // He answered and the coach had nothing further. Show the takeaway,
            // but say what it is: unlabelled, the pre-written skip line reads as
            // a reply to words it was written before the coach ever saw.
            <div className="rounded-2xl border border-slate-200 dark:border-white/10 bg-white dark:bg-card px-5 py-4">
              <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500 dark:text-zinc-400">
                Noted — the takeaway here
              </p>
              <p className="mt-2 text-[15px] leading-7 text-slate-700 dark:text-zinc-300">
                {act.if_skipped || "Thanks — let's keep going."}
              </p>
            </div>
          )
        ) : (
          <div
            className="rounded-2xl border border-emerald-200/70 dark:border-emerald-500/30 bg-emerald-50/40 dark:bg-emerald-500/10 px-5 py-4"
            data-testid="coaching-conversation-reply"
          >
            <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-emerald-800 dark:text-emerald-300">
              Your coach
            </p>
            <p className="mt-2 text-[15px] leading-7 text-slate-800 dark:text-zinc-200">
              {follow.act?.text}
            </p>
          </div>
        )}
      </div>
    );
  }

  // ------------------------------------------------------- waiting on him
  return (
    <div className={compact ? "space-y-3" : "space-y-4"} data-testid="coaching-conversation">
      <div className={`rounded-2xl border border-emerald-200/70 dark:border-emerald-500/30 bg-gradient-to-br from-emerald-50 dark:from-emerald-500/10 to-white dark:to-card ${compact ? "px-4 py-3" : "px-5 py-4"}`}>
        <CoachSays act={act} compact={compact} />
      </div>

      {mode === "board" && demo && (
        <div
          className={`rounded-2xl border border-sky-200 dark:border-sky-500/30 bg-sky-50/50 dark:bg-sky-500/10 ${compact ? "px-4 py-3" : "px-5 py-4"}`}
          data-testid="coaching-conversation-board"
        >
          <p className="text-sm font-medium text-sky-900 dark:text-sky-300">
            Play it out on the board — your move and the reply you were expecting.
          </p>
          {!compact && (
            <p className="mt-1 text-xs leading-5 text-sky-800 dark:text-sky-300">
              Nothing answers back. This is your line, not a game against the
              engine, so play both sides exactly as you saw it.
            </p>
          )}
          <p className={`${compact ? "mt-1.5" : "mt-3"} min-h-6 font-mono text-sm text-slate-900 dark:text-zinc-100`}>
            {demo.moves.length ? demo.moves.join("  ") : "—"}
          </p>
          <div className={`${compact ? "mt-1.5 [&>button]:min-h-11" : "mt-3"} flex gap-2`}>
            <button
              type="button"
              onClick={cc.demoUndo}
              disabled={!demo.moves.length || busy}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 dark:border-white/10 bg-white dark:bg-card px-3 py-1.5 text-xs font-medium text-slate-700 dark:text-zinc-300 hover:bg-slate-50 dark:hover:bg-white/5 disabled:opacity-40"
            >
              <Undo2 className="h-3.5 w-3.5" /> Take back
            </button>
            <button
              type="button"
              onClick={cc.demoClear}
              disabled={!demo.moves.length || busy}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 dark:border-white/10 bg-white dark:bg-card px-3 py-1.5 text-xs font-medium text-slate-700 dark:text-zinc-300 hover:bg-slate-50 dark:hover:bg-white/5 disabled:opacity-40"
            >
              <RotateCcw className="h-3.5 w-3.5" /> Start again
            </button>
          </div>
        </div>
      )}

      {(mode === "text" || mode === "board") && (
        <textarea
          value={cc.text}
          onChange={(event) => cc.setText(event.target.value)}
          rows={compact && mode === "board" ? 1 : 3}
          placeholder={
            mode === "board"
              ? "Anything you want to add? (optional)"
              : "In your own words…"
          }
          className="w-full rounded-2xl border border-slate-200 dark:border-white/10 bg-white dark:bg-card px-4 py-3 text-sm leading-6 text-slate-800 dark:text-zinc-200 placeholder:text-slate-400 focus:border-emerald-300 focus:outline-none focus:ring-2 focus:ring-emerald-600/20"
          data-testid="coaching-conversation-input"
        />
      )}

      {mode === "options" && act.options?.length > 0 && (
        <div className="grid gap-2.5" role="group" aria-label={act.text}>
          {act.options.map((option) => (
            <button
              type="button"
              key={option}
              disabled={busy}
              onClick={() => cc.answer({ option })}
              className="group flex min-h-12 w-full items-center justify-between rounded-2xl border border-slate-200 dark:border-white/10 bg-slate-50/70 dark:bg-white/5 px-4 py-3 text-left text-sm font-medium text-slate-700 dark:text-zinc-300 transition hover:-translate-y-0.5 hover:border-emerald-300 dark:hover:border-emerald-500/30 hover:bg-emerald-50 dark:hover:bg-emerald-500/10 disabled:cursor-wait disabled:opacity-60"
              data-testid="coaching-conversation-option"
            >
              <span>{option}</span>
              <ArrowRight className="h-4 w-4 opacity-40 transition group-hover:translate-x-0.5" />
            </button>
          ))}
        </div>
      )}

      <div className={`flex flex-wrap items-center gap-2 ${compact ? "[&>button]:min-h-11" : ""}`}>
        {mode !== "options" && (
          <button
            type="button"
            disabled={busy}
            onClick={() => cc.answer({})}
            className="inline-flex items-center gap-2 rounded-xl bg-emerald-700 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-800 dark:hover:bg-emerald-600 disabled:opacity-60"
            data-testid="coaching-conversation-send"
          >
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
            {mode === "none" ? "Got it" : "Send"}
          </button>
        )}
        {mode !== "none" && (
          <button
            type="button"
            disabled={busy}
            onClick={() => cc.answer({ skipped: true })}
            className="rounded-xl border border-slate-200 dark:border-white/10 bg-white dark:bg-card px-4 py-2 text-sm font-medium text-slate-600 dark:text-zinc-400 hover:bg-slate-50 dark:hover:bg-white/5 disabled:opacity-60"
            data-testid="coaching-conversation-skip"
          >
            Skip
          </button>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={() => cc.answer({ disagreed: true })}
          className="rounded-xl border border-amber-200 dark:border-amber-500/30 bg-amber-50/60 dark:bg-amber-500/10 px-4 py-2 text-sm font-medium text-amber-800 dark:text-amber-300 hover:bg-amber-50 dark:hover:bg-amber-500/10 disabled:opacity-60"
          data-testid="coaching-conversation-disagree"
        >
          That's not what happened
        </button>
      </div>

      {error && (
        <p className="text-sm text-rose-700 dark:text-rose-300" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
