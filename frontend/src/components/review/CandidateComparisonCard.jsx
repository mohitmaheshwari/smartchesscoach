import { Play, Sparkles } from "lucide-react";


export default function CandidateComparisonCard({
  comparison,
  onCompare,
  playing = false,
}) {
  const played = comparison?.played;
  const stronger = comparison?.stronger;
  if (
    !comparison?.headline
    || !played?.summary
    || !stronger?.summary
    || !played?.moves?.length
    || !stronger?.moves?.length
  ) {
    return null;
  }

  return (
    <section
      className="mt-5 overflow-hidden rounded-2xl border border-violet-200/80 dark:border-violet-500/30 bg-gradient-to-br from-violet-50 dark:from-violet-500/10 via-white dark:via-card to-emerald-50/60 dark:to-emerald-500/10"
      data-testid="candidate-comparison-card"
    >
      <div className="p-4 md:p-5">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-violet-900 dark:bg-violet-700 text-white">
            <Sparkles className="h-4 w-4" aria-hidden="true" />
          </span>
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-300">
              What was possible here
            </p>
            <h3 className="mt-1 font-serif text-xl leading-snug text-slate-950 dark:text-zinc-100">
              {comparison.headline}
            </h3>
          </div>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div className="rounded-xl border border-slate-200 dark:border-white/10 bg-white/80 dark:bg-white/5 p-3.5">
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500 dark:text-zinc-400">
              What happened
            </p>
            <p className="mt-1.5 text-sm leading-6 text-slate-700 dark:text-zinc-300">
              {played.summary}
            </p>
          </div>
          <div className="rounded-xl border border-emerald-200 dark:border-emerald-500/30 bg-emerald-50/70 dark:bg-emerald-500/10 p-3.5">
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-emerald-700 dark:text-emerald-300">
              What you could play
            </p>
            <p className="mt-1.5 text-sm leading-6 text-emerald-950 dark:text-emerald-300">
              {stronger.summary}
            </p>
          </div>
        </div>

        <button
          type="button"
          disabled={playing}
          onClick={() => onCompare?.(comparison)}
          className="mt-4 inline-flex min-h-10 items-center gap-2 rounded-full bg-slate-950 dark:bg-emerald-700 px-4 py-2 text-sm font-semibold text-white transition hover:-translate-y-0.5 hover:bg-violet-900 dark:hover:bg-violet-700 focus:outline-none focus:ring-2 focus:ring-violet-500 focus:ring-offset-2 disabled:cursor-wait disabled:opacity-60"
          data-testid="candidate-comparison-play"
        >
          <Play className="h-4 w-4" aria-hidden="true" />
          {playing ? "Showing both lines…" : "Show both lines on the board"}
        </button>
      </div>

      {comparison.memory_cue && (
        <div className="border-t border-violet-100 dark:border-violet-500/30 bg-white/65 dark:bg-white/5 px-4 py-3 md:px-5">
          <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-emerald-700 dark:text-emerald-300">
            Remember
          </p>
          <p className="mt-1 text-sm font-medium text-slate-800 dark:text-zinc-200">
            {comparison.memory_cue}
          </p>
        </div>
      )}
    </section>
  );
}
