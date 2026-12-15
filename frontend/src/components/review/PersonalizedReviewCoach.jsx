import { useEffect, useMemo, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Eye,
  Loader2,
  RotateCcw,
  Sparkles,
} from "lucide-react";

import { API } from "../../App";
import { ANALYTICS_EVENTS, track } from "../../lib/analytics";
import CandidateComparisonCard from "./CandidateComparisonCard";
import CoachingConversationPanel from "./CoachingConversationPanel";
import ReflectFlow from "../coachplan/ReflectFlow";


const ROLE_LABELS = Object.freeze({
  turning_point: "The moment that changed the game",
  demonstrated_knowledge: "What you understood",
  opponent_plan: "What your opponent was trying",
  missed_opportunity: "An opportunity you didn't notice",
  knowledge_gap: "A new idea for you",
  recurring_connection: "A pattern I recognize",
  reflection: "Before I explain",
});


const eventMap = (events) => new Map(
  (events || []).map((event) => [event.event_id, event])
);


export const boardArrowsForReviewVisual = (visual = {}) => {
  if (visual.relationship_arrows?.length) {
    return visual.relationship_arrows.map((arrow) => [
      arrow.from,
      arrow.to,
      arrow.role === "safe_move"
        ? "green"
        : arrow.role === "opportunity"
          ? "blue"
          : "amber",
    ]);
  }
  return (visual.arrows || []).map(([from, to]) => [from, to, "amber"]);
};


// A card whose caption reads out a stored engine line asks the why engine
// for the reason instead (docs/why_shared_answer_scope.md, part B). Mohit
// 2026-11-27 on 18.Qd2: "this just tells the line straight up ... we have an
// engine that should be called and should call LLM for translating to
// English". The answer is the engine's finding in the words layer's English;
// when the engine has no reason, the card names the better move and says no
// more. The stored line is never shown.
export const engineArrows = (data) => (data?.arrows || [])
  .filter((a) => a?.from && a?.to)
  .map((a, i) => ({
    from: a.from,
    to: a.to,
    role: i % 2 === 1 ? "threat" : (data.direction === "missed" ? (i === 0 ? "safe_move" : "opportunity") : "threat"),
  }));

export function EngineReason({ gameId, move, onShowVisual }) {
  const [state, setState] = useState({ status: "loading", data: null });
  useEffect(() => {
    let cancelled = false;
    const opponent = move?.actor === "opponent";
    setState({ status: "loading", data: null });
    fetch(
      `${API}/coach/why/${gameId}/${move?.number}`
        + `?san=${encodeURIComponent(move?.san || "")}`
        + `&opponent=${opponent ? "true" : "false"}`,
      { credentials: "include" },
    )
      .then((res) => (res.ok ? res.json() : { found: false, reason: `http_${res.status}` }))
      .then((data) => {
        if (cancelled) return;
        setState({ status: "done", data });
        const arrows = engineArrows(data);
        if (data?.found && arrows.length) {
          onShowVisual?.({
            arrows: arrows.map((a) => [a.from, a.to]),
            relationship_arrows: arrows,
            highlights: [],
          });
        }
      })
      .catch(() => {
        if (!cancelled) setState({ status: "done", data: { found: false, reason: "network" } });
      });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gameId, move?.number, move?.san, move?.actor]);

  if (state.status === "loading") {
    return (
      <p className="mt-3 flex items-center gap-2 text-[15px] text-slate-500 dark:text-zinc-400" data-testid="engine-reason-loading">
        <Loader2 className="h-4 w-4 animate-spin" />
        Working out why...
      </p>
    );
  }
  const data = state.data || {};
  if (data.found && data.text) {
    return (
      <p className="mt-3 text-[17px] leading-8 text-slate-800 dark:text-zinc-200" data-testid="engine-reason-text">
        {data.text}
      </p>
    );
  }
  return (
    <p className="mt-3 text-[17px] leading-8 text-slate-800 dark:text-zinc-200" data-testid="engine-reason-none">
      {data.better_move
        ? `${data.better_move} was the stronger move here. I can't put the reason into words yet.`
        : "I can't put the reason for this one into words yet."}
    </p>
  );
}


export default function PersonalizedReviewCoach({
  gameId,
  plan,
  events,
  prompts,
  reflectionResponses,
  tapMoments,
  tapResponses,
  onChapterSelect,
  onShowVisual,
  onNavigate,
  onReplay,
  moves,
  onCompareCandidate,
  comparisonPlayingPly,
  conversation,
}) {
  const eventsById = useMemo(() => eventMap(events), [events]);
  const promptsByEvent = useMemo(
    () => new Map((prompts || []).map((prompt) => [prompt.event_id, prompt])),
    [prompts]
  );
  // docs/review_tap_reflection_scope.md: a moment the board can grade is
  // answered by tapping, and the reply depends on why it happened.
  const tapByEvent = useMemo(
    () => new Map((tapMoments || []).map((moment) => [moment.key, moment])),
    [tapMoments]
  );
  const [tapAnswers, setTapAnswers] = useState(() => Object.fromEntries(
    (tapResponses || []).map((item) => [item.event_id, item])
  ));
  const pendingTap = useRef({});
  const [activeIndex, setActiveIndex] = useState(-1);
  const [answers, setAnswers] = useState(() => Object.fromEntries(
    (reflectionResponses || []).map((item) => [item.event_id, item])
  ));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const openedAtRef = useRef(Date.now());
  const chapters = plan?.chapters || [];

  useEffect(() => {
    setAnswers(Object.fromEntries(
      (reflectionResponses || []).map((item) => [item.event_id, item])
    ));
  }, [reflectionResponses]);

  useEffect(() => {
    setTapAnswers(Object.fromEntries(
      (tapResponses || []).map((item) => [item.event_id, item])
    ));
  }, [tapResponses]);

  if (!plan || !chapters.length) return null;

  const showChapter = (index) => {
    const chapter = chapters[index];
    const event = chapter ? eventsById.get(chapter.event_id) : null;
    if (!chapter || !event) return;
    openedAtRef.current = Date.now();
    setError("");
    setActiveIndex(index);
    onChapterSelect?.(event, index);
    // Opening a chapter is what makes the coach look at it. The engine run and
    // the model call happen here, once, off the page load.
    const moveNumber = Number(event.move?.number);
    if (conversation?.enabled && conversation.hasMoment?.(moveNumber)) {
      conversation.open(moveNumber);
    } else {
      conversation?.reset?.();
    }
  };

  const submitReflection = async (event, prompt, optionId) => {
    if (submitting || answers[event.event_id]) return;
    setSubmitting(true);
    setError("");
    try {
      const response = await fetch(`${API}/reflect/v2/game-review-event`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          game_id: gameId,
          event_id: event.event_id,
          prompt_id: prompt.prompt_id,
          shown_option_ids: prompt.options.map((option) => option.id),
          selected_option_id: optionId,
          elapsed_ms: Math.max(0, Date.now() - openedAtRef.current),
          answered_before_reveal: true,
        }),
      });
      if (!response.ok) throw new Error("reflection was not saved");
      const receipt = await response.json();
      setAnswers((current) => ({
        ...current,
        [event.event_id]: {
          event_id: event.event_id,
          prompt_id: prompt.prompt_id,
          selected_option_id: receipt.selected_option_id || optionId,
          answered_before_reveal: true,
        },
      }));
      track(ANALYTICS_EVENTS.REVIEW_COACH_REFLECTION_SUBMITTED, {
        chapter_role: chapters[activeIndex]?.role,
        chapter_index: activeIndex,
      });
    } catch (_error) {
      setError("I couldn't save that answer. Please try once more.");
    } finally {
      setSubmitting(false);
    }
  };

  const submitTap = async (event, answers) => {
    const response = await fetch(`${API}/reflect/v2/game-review-tap`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        game_id: gameId,
        event_id: event.event_id,
        picks: answers.picks || [],
        tapped: answers.tapped || [],
        seen_in_game: answers.seen_in_game,
        better: answers.better || [],
      }),
    });
    if (!response.ok) throw new Error("tap reflection was not saved");
    const receipt = await response.json();
    pendingTap.current[event.event_id] = receipt;
    track(ANALYTICS_EVENTS.REVIEW_COACH_REFLECTION_SUBMITTED, {
      chapter_role: chapters[activeIndex]?.role,
      chapter_index: activeIndex,
      reflection_mode: "tap",
      cause: receipt.cause || "none",
    });
    return receipt;
  };

  const checkTapMove = async (event, uci) => {
    const response = await fetch(`${API}/reflect/v2/game-review-tap/try`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_id: gameId, event_id: event.event_id, uci }),
    });
    if (!response.ok) return false;
    const result = await response.json();
    return Boolean(result.ok);
  };

  const checkTapBetter = async (event, uci) => {
    const response = await fetch(`${API}/reflect/v2/game-review-tap/better`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_id: gameId, event_id: event.event_id, uci }),
    });
    if (!response.ok) return null;
    return response.json();
  };

  if (activeIndex === -1) {
    return (
      <motion.section
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        className="relative overflow-hidden rounded-[28px] border border-emerald-900/10 dark:border-white/10 bg-gradient-to-br from-[#f7fbf5] dark:from-emerald-950/40 via-white dark:via-card to-[#f6f1ff] dark:to-violet-950/40 p-6 md:p-8 shadow-[0_24px_70px_-36px_rgba(32,69,56,0.45)]"
        data-testid="personalized-review-intro"
      >
        <div className="absolute -right-16 -top-20 h-52 w-52 rounded-full bg-violet-200/30 dark:bg-violet-500/15 blur-3xl" />
        <div className="absolute -bottom-20 -left-12 h-48 w-48 rounded-full bg-emerald-200/35 dark:bg-emerald-500/15 blur-3xl" />
        <div className="relative">
          <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-emerald-800/10 dark:border-white/10 bg-white/75 dark:bg-white/5 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-[0.18em] text-emerald-800 dark:text-emerald-300">
            <Sparkles className="h-3.5 w-3.5" />
            Your coach's game plan
          </div>
          <h2 className="max-w-xl font-serif text-3xl leading-tight tracking-[-0.025em] text-slate-950 dark:text-zinc-100 md:text-[42px]">
            {plan.opening}
          </h2>
          <p className="mt-5 max-w-xl text-[17px] leading-8 text-slate-600 dark:text-zinc-400">
            {plan.game_arc}
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-4">
            <button
              type="button"
              onClick={() => {
                track(ANALYTICS_EVENTS.REVIEW_COACH_STARTED, {
                  chapter_count: chapters.length,
                });
                showChapter(0);
              }}
              className="group inline-flex min-h-12 items-center gap-3 rounded-full bg-slate-950 dark:bg-emerald-700 px-6 py-3 text-sm font-semibold text-white shadow-lg shadow-slate-900/15 transition hover:-translate-y-0.5 hover:bg-emerald-900 dark:hover:bg-emerald-700 focus:outline-none focus:ring-2 focus:ring-emerald-600 focus:ring-offset-2"
              data-testid="personalized-review-start"
            >
              Review this game with me
              <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-1" />
            </button>
            <span className="text-sm text-slate-500 dark:text-zinc-400">
              {chapters.length === 1 ? "One useful moment" : `${chapters.length} useful moments`}
            </span>
          </div>
        </div>
      </motion.section>
    );
  }

  if (activeIndex >= chapters.length) {
    return (
      <motion.section
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        className="rounded-[28px] border border-emerald-900/10 dark:border-white/10 bg-gradient-to-br from-[#f4faf1] dark:from-emerald-950/40 to-white dark:to-card p-6 md:p-8 shadow-[0_24px_70px_-38px_rgba(32,69,56,0.45)]"
        data-testid="personalized-review-takeaway"
      >
        <div className="mb-5 flex h-11 w-11 items-center justify-center rounded-2xl bg-emerald-900 dark:bg-emerald-700 text-white shadow-lg shadow-emerald-900/20">
          <Check className="h-5 w-5" />
        </div>
        <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-emerald-800 dark:text-emerald-300">
          What I want you to take forward
        </p>
        <h2 className="mt-3 font-serif text-3xl leading-tight tracking-[-0.02em] text-slate-950 dark:text-zinc-100">
          {plan.takeaway}
        </h2>
        <div className="mt-8 flex flex-wrap gap-3">
          {plan.next_action && (
            <button
              type="button"
              onClick={() => {
                track(ANALYTICS_EVENTS.REVIEW_COACH_NEXT_ACTION_STARTED, {
                  action_kind: plan.next_action.action_kind,
                  content_kind: plan.next_action.content_kind,
                });
                onNavigate?.(plan.next_action.href);
              }}
              className="inline-flex min-h-11 items-center gap-2 rounded-full bg-emerald-900 dark:bg-emerald-700 px-5 py-3 text-sm font-semibold text-white transition hover:-translate-y-0.5 hover:bg-emerald-800 dark:hover:bg-emerald-600 focus:outline-none focus:ring-2 focus:ring-emerald-600 focus:ring-offset-2"
              data-testid="personalized-review-next-action"
            >
              Practise this idea
              <ArrowRight className="h-4 w-4" />
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              setActiveIndex(-1);
              onReplay?.();
            }}
            className="inline-flex min-h-11 items-center gap-2 rounded-full border border-slate-200 dark:border-white/10 bg-white dark:bg-card px-5 py-3 text-sm font-semibold text-slate-700 dark:text-zinc-300 transition hover:border-slate-300 dark:hover:border-white/10 hover:bg-slate-50 dark:hover:bg-white/5 focus:outline-none focus:ring-2 focus:ring-slate-400 focus:ring-offset-2"
            data-testid="personalized-review-replay"
          >
            <RotateCcw className="h-4 w-4" />
            Replay the game
          </button>
        </div>
      </motion.section>
    );
  }

  const chapter = chapters[activeIndex];
  const event = eventsById.get(chapter.event_id);
  if (!event) return null;
  const prompt = promptsByEvent.get(event.event_id);
  const answer = answers[event.event_id];
  const tapMoment = tapByEvent.get(event.event_id);
  const tapAnswer = tapAnswers[event.event_id];
  const selectedOption = prompt?.options?.find(
    (option) => option.id === answer?.selected_option_id
  );
  const selectedLabel = selectedOption?.label;
  const selectedReply = (selectedOption?.reply || "").trim();
  const canReveal = tapMoment ? Boolean(tapAnswer) : (!prompt || Boolean(answer));
  // A line-reading card's principle and arrows belong to the stored line
  // ("count every recapture to the end"), not to the engine's reason, so
  // they are not shown next to it.
  const fromEngine = Boolean(event.teaching?.explain_from_engine);
  const keepLine = (tapAnswer?.keep_line || (fromEngine ? "" : event.teaching?.principle) || "").trim();
  const visual = fromEngine ? {} : (event.teaching?.visual || {});
  // docs/coaching_conversations_scope.md. The pilot takes over the answering
  // step only where the coach actually selected this move; everywhere else the
  // existing reflection prompt is untouched.
  const eventMoveNumber = Number(event.move?.number);
  const conversationActive = Boolean(
    conversation?.enabled && conversation.hasMoment?.(eventMoveNumber)
  );
  const moveRecord = (moves || [])[Number(event.move?.ply) - 1] || {};
  const candidateComparison = moveRecord.candidate_comparison || null;
  const hasVisual = Boolean(
    visual.relationship_arrows?.length
    || visual.arrows?.length
    || visual.highlights?.length
  );

  return (
    <section
      className="rounded-[28px] border border-slate-200/80 dark:border-white/10 bg-white dark:bg-card p-5 md:p-7 shadow-[0_24px_70px_-42px_rgba(15,23,42,0.55)]"
      data-testid="personalized-review-chapter"
    >
      <div className="mb-6 flex items-center justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-emerald-800 dark:text-emerald-300">
            {event.teaching?.moment_label || ROLE_LABELS[chapter.role] || "A moment worth understanding"}
          </p>
          <p className="mt-1 text-sm text-slate-500 dark:text-zinc-400">
            Move {event.move.number} · {event.move.san}
          </p>
        </div>
        <span className="rounded-full bg-slate-100 dark:bg-white/10 px-3 py-1 text-xs font-medium text-slate-500 dark:text-zinc-400">
          {activeIndex + 1} of {chapters.length}
        </span>
      </div>

      <AnimatePresence mode="wait">
        {!canReveal && tapMoment ? (
          <motion.div
            key={`tap-${event.event_id}`}
            initial={{ opacity: 0, x: 8 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: -8 }}
            data-testid="personalized-tap-reflection"
          >
            <ReflectFlow
              key={event.event_id}
              mode="review"
              moment={tapMoment}
              onSubmit={(tapAnswersForMoment) => submitTap(event, tapAnswersForMoment)}
              checkMove={(uci) => checkTapMove(event, uci)}
              checkBetter={(uci) => checkTapBetter(event, uci)}
              closeLabel="See the explanation"
              onClose={() => {
                const receipt = pendingTap.current[event.event_id];
                if (receipt) {
                  setTapAnswers((current) => ({ ...current, [event.event_id]: receipt }));
                }
              }}
            />
          </motion.div>
        ) : !canReveal ? (
          <motion.div
            key="reflection"
            initial={{ opacity: 0, x: 8 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: -8 }}
          >
            {event.teaching?.headline && (
              <div className="mb-6 rounded-2xl border border-amber-200/70 dark:border-amber-500/30 bg-gradient-to-br from-amber-50 dark:from-amber-500/10 to-white dark:to-card px-5 py-4">
                <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-800 dark:text-amber-300">
                  Your position
                </p>
                <h2 className="mt-2 font-serif text-2xl leading-snug text-slate-950 dark:text-zinc-100">
                  {event.teaching.headline}
                </h2>
                {event.teaching.practical_lead && (
                  <p className="mt-2 text-sm leading-6 text-slate-600 dark:text-zinc-400">
                    {event.teaching.practical_lead}
                  </p>
                )}
              </div>
            )}
            {/* docs/coaching_conversations_scope.md: at a moment the coach has
                something to say, the nine-option grid is replaced by a real
                interaction. When it has nothing, or the pilot flag is off, the
                grid below is exactly what it has always been. */}
            {conversationActive ? (
              <CoachingConversationPanel
                cc={conversation}
                moveNumber={eventMoveNumber}
              />
            ) : (
            <>
            <h2 className="font-serif text-2xl leading-snug text-slate-950 dark:text-zinc-100 md:text-[30px]">
              {prompt.question}
            </h2>
            <div className="mt-6 grid gap-2.5" role="group" aria-label={prompt.question}>
              {prompt.options.map((option) => (
                <button
                  type="button"
                  key={option.id}
                  disabled={submitting}
                  onClick={() => submitReflection(event, prompt, option.id)}
                  className="group flex min-h-12 w-full items-center justify-between rounded-2xl border border-slate-200 dark:border-white/10 bg-slate-50/70 dark:bg-white/5 px-4 py-3 text-left text-sm font-medium text-slate-700 dark:text-zinc-300 transition hover:-translate-y-0.5 hover:border-emerald-300 dark:hover:border-emerald-500/30 hover:bg-emerald-50 dark:hover:bg-emerald-500/10 focus:outline-none focus:ring-2 focus:ring-emerald-600 focus:ring-offset-2 disabled:cursor-wait disabled:opacity-60"
                  data-testid={`personalized-reflection-option-${option.id}`}
                >
                  <span>{option.label}</span>
                  {submitting ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <ArrowRight className="h-4 w-4 opacity-40 transition group-hover:translate-x-0.5 group-hover:opacity-80" />
                  )}
                </button>
              ))}
            </div>
            {error && (
              <p className="mt-3 text-sm text-rose-700 dark:text-rose-300" role="alert">
                {error}
              </p>
            )}
            </>
            )}
          </motion.div>
        ) : (
          <motion.div
            key="reveal"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
          >
            {event.teaching?.headline && (
              <div className="mb-5">
                <h2 className="font-serif text-3xl leading-tight text-slate-950 dark:text-zinc-100">
                  {event.teaching.headline}
                </h2>
                {event.teaching.practical_lead && (
                  <p className="mt-2 text-sm leading-6 text-slate-600 dark:text-zinc-400">
                    {event.teaching.practical_lead}
                  </p>
                )}
              </div>
            )}
            {tapAnswer?.summary?.length > 0 && (
              <div
                className="mb-5 rounded-2xl border border-violet-100 dark:border-violet-500/30 bg-violet-50/70 dark:bg-violet-500/10 px-4 py-3"
                data-testid="personalized-tap-summary"
              >
                <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-300">
                  What you told me
                </p>
                {tapAnswer.summary.map((line) => (
                  <p key={line} className="mt-1 text-sm text-violet-950 dark:text-violet-300">{line}</p>
                ))}
              </div>
            )}
            {!tapAnswer && selectedLabel && (
              <div className="mb-5 rounded-2xl border border-violet-100 dark:border-violet-500/30 bg-violet-50/70 dark:bg-violet-500/10 px-4 py-3">
                <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-300">
                  What you told me
                </p>
                <p className="mt-1 text-sm text-violet-950 dark:text-violet-300">{selectedLabel}</p>
                {selectedReply && (
                  <p
                    className="mt-2 text-sm leading-6 text-slate-700 dark:text-zinc-300"
                    data-testid="personalized-answer-reply"
                  >
                    {selectedReply}
                  </p>
                )}
              </div>
            )}
            <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-emerald-800 dark:text-emerald-300">
              What actually happened
            </p>
            {fromEngine ? (
              <EngineReason gameId={gameId} move={event.move} onShowVisual={onShowVisual} />
            ) : (
              <p className="mt-3 text-[17px] leading-8 text-slate-800 dark:text-zinc-200">
                {event.teaching.caption}
              </p>
            )}
            {keepLine && keepLine !== event.teaching.caption && (
              <div
                className="mt-5 rounded-2xl border border-emerald-100 dark:border-emerald-500/30 bg-emerald-50/70 dark:bg-emerald-500/10 px-4 py-4"
                data-testid="personalized-keep-line"
              >
                <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-emerald-800 dark:text-emerald-300">
                  Keep this with you
                </p>
                <p className="mt-1.5 text-sm leading-6 text-emerald-950 dark:text-emerald-300">
                  {keepLine}
                </p>
              </div>
            )}
            <CandidateComparisonCard
              comparison={candidateComparison}
              playing={comparisonPlayingPly === Number(event.move?.ply)}
              onCompare={(comparison) => {
                onCompareCandidate?.(
                  comparison,
                  moveRecord.fen_before,
                  Number(event.move?.ply) - 1,
                );
              }}
            />
            {hasVisual && (
              <button
                type="button"
                onClick={() => {
                  track(ANALYTICS_EVENTS.REVIEW_COACH_VISUAL_SHOWN, {
                    chapter_role: chapter.role,
                    chapter_index: activeIndex,
                  });
                  onShowVisual?.(visual);
                }}
                className="mt-5 inline-flex min-h-10 items-center gap-2 rounded-full border border-slate-200 dark:border-white/10 px-4 py-2 text-sm font-semibold text-slate-700 dark:text-zinc-300 transition hover:border-emerald-300 dark:hover:border-emerald-500/30 hover:bg-emerald-50 dark:hover:bg-emerald-500/10 focus:outline-none focus:ring-2 focus:ring-emerald-600 focus:ring-offset-2"
                data-testid="personalized-review-show-visual"
              >
                <Eye className="h-4 w-4" />
                Show the relationship
              </button>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      {canReveal && (
        <div className="mt-8 flex items-center justify-between border-t border-slate-100 dark:border-white/10 pt-5">
          <button
            type="button"
            disabled={activeIndex === 0}
            onClick={() => showChapter(activeIndex - 1)}
            className="inline-flex min-h-10 items-center gap-2 rounded-full px-3 py-2 text-sm font-medium text-slate-500 dark:text-zinc-400 transition hover:bg-slate-100 dark:hover:bg-white/10 disabled:invisible"
          >
            <ArrowLeft className="h-4 w-4" />
            Previous
          </button>
          <button
            type="button"
            onClick={() => {
              if (activeIndex + 1 < chapters.length) {
                showChapter(activeIndex + 1);
              } else {
                track(ANALYTICS_EVENTS.REVIEW_COACH_COMPLETED, {
                  chapter_count: chapters.length,
                });
                setActiveIndex(chapters.length);
              }
            }}
            className="group inline-flex min-h-11 items-center gap-2 rounded-full bg-slate-950 dark:bg-emerald-700 px-5 py-2.5 text-sm font-semibold text-white transition hover:-translate-y-0.5 hover:bg-emerald-900 dark:hover:bg-emerald-700 focus:outline-none focus:ring-2 focus:ring-emerald-600 focus:ring-offset-2"
            data-testid="personalized-review-continue"
          >
            {activeIndex + 1 < chapters.length ? "Next moment" : "What to take forward"}
            <ArrowRight className="h-4 w-4 transition group-hover:translate-x-0.5" />
          </button>
        </div>
      )}
    </section>
  );
}
