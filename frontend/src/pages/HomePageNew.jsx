/**
 * HOME — the coach conversation, not a dashboard.
 *
 * See docs/home_page_coach_conversation_scope.md for the full spec. The
 * page is one continuous narrative from GET /home/coach-conversation:
 * relationship-stage opener, continuity callback, a hedged belief about
 * why the headline pattern exists, one action, encouragement. No cards,
 * no percentages, no confidence scores, no elo predictions.
 */

import { useState, useEffect, useMemo, useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
import ChancesCard from "@/components/coach/ChancesCard";
import CoachMovements from "@/components/coach/CoachMovements";
import { motion } from "framer-motion";
import { API } from "@/App";
import { ANALYTICS_EVENTS, track, trackCurriculum } from "@/lib/analytics";
import { pageEnter, staggerContainer, staggerItem, fadeInUp, scaleIn } from "@/lib/motion";
import Layout from "@/components/Layout";
import LastGameCard from "@/components/Home/LastGameCard";
import BetweenGamesPanel from "@/components/Home/BetweenGamesPanel";
import HomeCoachLines from "@/components/Home/HomeCoachLines";
import DayCard from "@/components/Home/DayCard";
import FollowUpLine from "@/components/Home/FollowUpLine";
import AskYourCoach from "@/components/Home/AskYourCoach";
import CoachPlanCard from "@/components/Home/CoachPlanCard";
import PreparedFocus from "@/components/Home/PreparedFocus";
import HomeLoadingSkeleton from "@/components/HomeLoadingSkeleton";
import CanonicalFocusRail from "@/components/experience/CanonicalFocusRail";
import CurriculumHome from "@/components/curriculum/CurriculumHome";
import { loadPersonalCurriculum } from "@/lib/personalCurriculum";
import {
  ChevronRight,
  Swords,
  FlaskConical,
  Target,
  BookOpen,
  Import,
  ArrowRight,
} from "lucide-react";

const timeOfDayGreeting = () => {
  const h = new Date().getHours();
  if (h < 5) return "Up late";
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
};

const formatWhen = () => {
  const now = new Date();
  const day = now.toLocaleDateString(undefined, { weekday: "long" });
  const time = now.toLocaleTimeString(undefined, {
    hour: "numeric",
    minute: "2-digit",
  });
  return `${day} · ${time}`;
};

const NAV = [
  { id: "play", icon: Swords, label: "Play with Coach", sub: "coached games", href: "/play-with-coach" },
  { id: "lab", icon: FlaskConical, label: "Lab", sub: "review games", href: "/lab" },
  { id: "training", icon: Target, label: "Training", sub: "drill patterns", href: "/training" },
  { id: "openings", icon: BookOpen, label: "Openings", sub: "your repertoire", href: "/openings" },
];

export default function HomePageNew({ user }) {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [hasGames, setHasGames] = useState(false);
  // The day card's stage: "rules" hides the game and diagnostic buttons below
  // it. undefined until the card has answered, so they never flash first.
  const [dayStage, setDayStage] = useState(undefined);
  const [diagnosticStatus, setDiagnosticStatus] = useState(null);
  const [lastSession, setLastSession] = useState(null);
  const [activeFocus, setActiveFocus] = useState(null);
  const [focusGameBusy, setFocusGameBusy] = useState(false);
  const [curriculum, setCurriculum] = useState(null);
  const [curriculumLoading, setCurriculumLoading] = useState(true);
  // The single coach conversation — see docs/home_page_coach_conversation_scope.md.
  // Replaces the old recommendations grid / improvement-% / domain-score-grid
  // stack below with one narrative: relationship stage, continuity, a
  // hedged belief about why the headline pattern exists, and one action.
  const [coachConversation, setCoachConversation] = useState(null);

  // Experiment 0 (2026-08-05) — Home had zero analytics; this is pure
  // observation before any redesign, per the product-residency agreement.
  // Refs, not state, so mounting/observing doesn't trigger re-renders.
  const mirrorRef = useRef(null);
  const conversationEndRef = useRef(null);
  const mirrorSeenRef = useRef(false);
  const conversationSeenRef = useRef(false);
  const curriculumDecisionShownRef = useRef(null);
  const curriculumDecisionElementRef = useRef(null);

  useEffect(() => {
    // Four INDEPENDENT reads. They used to be four sequential `await`s inside
    // one try block, which had two faults:
    //
    //   1. `if (res.ok)` guards a non-ok RESPONSE, but a THROWN fetch (dropped
    //      connection, CORS, DNS) skipped straight to the catch and abandoned
    //      every later request. dashboard-v2 was last and is the ONLY one that
    //      sets hasGames, so one flaky earlier call showed the brand-new-player
    //      screen -- "Let's begin with your chess" -- to somebody with a
    //      history. Seen 2026-11-26 on an account with 10 analysed games while
    //      dashboard-v2 itself correctly returned games_analyzed: 10. The
    //      comment further down this file records the same failure reaching a
    //      player with 52.
    //   2. Serial waiting: Home sat through three reads it does not need
    //      before the one it does.
    //
    // Now each read fails alone and they run together.
    const readJson = async (path) => {
      try {
        const res = await fetch(`${API}${path}`, { credentials: "include" });
        return res.ok ? await res.json() : null;
      } catch (e) {
        console.error(`Home: ${path} failed`, e);
        return null;
      }
    };

    (async () => {
      const [conv, focus, diag, dash] = await Promise.all([
        readJson("/home/coach-conversation"),
        readJson("/coach/active-focus"),
        readJson("/diagnostic/status"),
        readJson("/home/dashboard-v2"),
      ]);

      if (conv && conv.has_conversation) setCoachConversation(conv);
      if (focus) setActiveFocus(focus);
      if (diag) setDiagnosticStatus(diag);
      if (dash) {
        if (dash.games_analyzed > 0 || dash.games_imported > 0) setHasGames(true);
        if (dash.last_session) setLastSession(dash.last_session);
      }

      setLoading(false);
      // Fired once per page load regardless of which branch (onboarding
      // / no-focus-yet / full conversation) renders — "home_viewed" is
      // the denominator every other Home event is a rate against.
      // "Return within 24h" is deliberately NOT a client event here —
      // it's computed downstream from repeat home_viewed timestamps,
      // not something a single page load can observe about itself.
      track(ANALYTICS_EVENTS.FUNNEL_HOME_VIEWED);
    })();
  }, []);

  useEffect(() => {
    let cancelled = false;
    loadPersonalCurriculum(API, user?.user_id, "home")
      .then((data) => {
        if (!cancelled) setCurriculum(data);
      })
      .catch(() => {
        if (!cancelled) setCurriculum(null);
      })
      .finally(() => {
        if (!cancelled) setCurriculumLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [user?.user_id]);

  const pic = activeFocus?.personal_improvement_cycle?.eligible
    ? activeFocus.personal_improvement_cycle
    : null;
  const canonicalContext = activeFocus?.coaching_context || null;
  const currentLearningDecision = useMemo(() => (
    canonicalContext
      ? {
          decision_id: `legacy_context:${canonicalContext.primary_focus?.topic_key || "current"}`,
          decision_source: "canonical_coaching_context",
          recommendation_kind: "repair",
          content_type: "coaching_focus",
          content_id: canonicalContext.primary_focus?.topic_key || "current",
        }
      : pic
        ? {
            decision_id: `legacy_pic:${pic.focus_kind || "piece_safety"}`,
            decision_source: "personal_improvement_cycle",
            recommendation_kind: "repair",
            content_type: "pattern_drill",
            content_id: pic.focus_kind || "piece_safety",
          }
        : null
  ), [canonicalContext, pic]);

  useEffect(() => {
    if (!currentLearningDecision) return;
    const element = curriculumDecisionElementRef.current;
    if (!element) return;
    const observer = new IntersectionObserver((entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      if (curriculumDecisionShownRef.current === currentLearningDecision.decision_id) return;
      curriculumDecisionShownRef.current = currentLearningDecision.decision_id;
      trackCurriculum(ANALYTICS_EVENTS.CURRICULUM_DECISION_SHOWN, {
        surface: "legacy_home",
        ...currentLearningDecision,
        origin: "recommendation",
        is_recommended: true,
      });
      observer.disconnect();
    }, { threshold: 0.6 });
    observer.observe(element);
    return () => observer.disconnect();
  }, [currentLearningDecision]);

  const updateFocusGame = async (action, body = null) => {
    setFocusGameBusy(true);
    try {
      const response = await fetch(
        `${API}/coach/active-focus/focus-game/${action}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: body ? JSON.stringify(body) : undefined,
        }
      );
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Focus Game update failed");
      setActiveFocus((current) => ({
        ...current,
        personal_improvement_cycle: {
          ...current.personal_improvement_cycle,
          focus_game: result.pending_focus_game,
        },
      }));
      track(ANALYTICS_EVENTS.PIC_FOCUS_GAME_UPDATED, {
        action,
        status: result.pending_focus_game?.status,
      });
    } catch (error) {
      console.error("Focus Game update failed:", error);
    } finally {
      setFocusGameBusy(false);
    }
  };

  // Mirror / Coach Conversation "seen" — IntersectionObserver, not mount,
  // since both can render off-screen below the fold on a short viewport.
  // Fires once each, ever, per page load.
  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          if (entry.target === mirrorRef.current && !mirrorSeenRef.current) {
            mirrorSeenRef.current = true;
            track(ANALYTICS_EVENTS.FUNNEL_HOME_MIRROR_READ);
          }
          if (entry.target === conversationEndRef.current && !conversationSeenRef.current) {
            conversationSeenRef.current = true;
            track(ANALYTICS_EVENTS.FUNNEL_HOME_CONVERSATION_SCROLLED);
          }
        }
      },
      { threshold: 0.6 }
    );
    if (mirrorRef.current) observer.observe(mirrorRef.current);
    if (conversationEndRef.current) observer.observe(conversationEndRef.current);
    return () => observer.disconnect();
  }, [lastSession, coachConversation]);


  // ─── Pretty name ───────────────────────────────────────────────────
  const rawName = user?.display_name || user?.name || user?.email?.split("@")[0] || "";
  const firstName = rawName.split(/[\s._-]/).filter(Boolean)[0] || "";
  const displayName =
    firstName.length <= 12
      ? firstName.charAt(0).toUpperCase() + firstName.slice(1).toLowerCase()
      : "";

  // ─── Onboarding ────────────────────────────────────────────────────
  if (loading || curriculumLoading) {
    return (
      <Layout user={user}>
        <HomeLoadingSkeleton />
      </Layout>
    );
  }

  // The coach pages come first. Prod sets PERSONAL_CURRICULUM_ENABLED with
  // PERSONAL_CURRICULUM_ROLES=admin,super_admin, so for an admin this branch
  // returned before the coach-pages Home below and the plan never showed on
  // the owner's own account (Mohit, 2026-11-16: "why bhutramohit doesn't see
  // this screen?"). View-as of a normal player never took this branch.
  const coachPagesHome = Boolean(user?.coach_pages);

  if (curriculum?.enabled && !coachPagesHome) {
    return (
      <CurriculumHome
        user={user}
        curriculum={curriculum}
        greeting={
          displayName
            ? timeOfDayGreeting() + ", " + displayName + "."
            : timeOfDayGreeting() + "."
        }
      />
    );
  }

  if (curriculum?.paused && !coachPagesHome) {
    return (
      <Layout user={user}>
        <main className="cg-page" data-testid="phase8-paused-state">
          <motion.section
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            className="cg-panel p-6 sm:p-9"
          >
            <p className="cg-eyebrow">Your coaching plan</p>
            <h1 className="cg-title mt-3">Your work is saved.</h1>
            <p className="cg-lede mt-4 max-w-[620px]">
              {curriculum.message ||
                "Your lesson and progress are saved. Your coach is preparing the next step."}
            </p>
            <div className="mt-7 flex flex-wrap gap-3">
              <button
                type="button"
                onClick={() => navigate("/lab")}
                className="cg-primary-action"
              >
                Review my games
              </button>
              <button
                type="button"
                onClick={() => navigate("/training")}
                className="cg-secondary-action"
              >
                Keep practising
              </button>
            </div>
          </motion.section>
        </main>
      </Layout>
    );
  }

  if (!hasGames) {
    // Waits for the day card only where there is one (coach pages).
    const rulesStage = dayStage === "rules" || (Boolean(user?.coach_pages) && dayStage === undefined);
    return (
      <Layout user={user}>
        <div className="cg-page" data-testid="home-page">
          <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} className="space-y-12">
            <div className="flex items-baseline justify-between">
              <p className="text-muted-foreground text-note">
                {displayName ? `${timeOfDayGreeting()}, ${displayName}.` : `${timeOfDayGreeting()}.`}
              </p>
              <p className="text-muted-foreground/60 text-meta uppercase tracking-[0.22em]">{formatWhen()}</p>
            </div>

            {/* Today, for a student with no games yet (curriculum map, First
                Steps): the next class to learn, e.g. how the rook moves for
                someone who said they are new to chess. Without this a student
                with no games never saw the day card at all. DayCard renders
                nothing until the day has tasks, panel included. */}
            {user?.coach_pages && <DayCard onStage={setDayStage} />}

            {/* ─── DIAGNOSTIC CTA (ONBOARDING) ─── */}
            {/* Not while he is still learning how the pieces move (the day
                card's "rules" stage): positions and a game need the rules. */}
            {(() => {
              const shouldShow = !rulesStage && diagnosticStatus && diagnosticStatus.status !== "complete" && diagnosticStatus.status !== "superseded";
              return shouldShow;
            })() && (
              <section>
                <div className="cg-coach-card">
                  <div className="flex items-start justify-between">
                    <div>
                      <h3 className="text-lead font-heading font-semibold text-foreground mb-2">Let me learn how you see the board.</h3>
                      <p className="text-note text-foreground/85 mb-4">
                        {diagnosticStatus.status === "in_progress"
                          ? "We have already started. Let’s pick up where you left off."
                          : "A short set of positions will help me choose the right first lesson for you."}
                      </p>
                      <button
                        onClick={() => navigate("/diagnostic")}
                        className="cg-secondary-action"
                      >
                        {diagnosticStatus.status === "in_progress" ? "Continue with me" : "Show me how I think"}
                        <ArrowRight className="h-3.5 w-3.5" strokeWidth={2} />
                      </button>
                    </div>
                  </div>
                </div>
              </section>
            )}

            {!rulesStage && (
            <section>
              <div className="cg-hero">
                <p className="cg-eyebrow">Our first session</p>
                <h1 className="cg-title">Let’s begin with your chess—not a generic course.</h1>
                <p className="cg-lede">
                  Play naturally. I’ll watch how you make decisions and choose the first idea worth working on together.
                </p>

              <div className="mt-8 flex flex-wrap items-center gap-5">
                <motion.button
                  whileHover={{ scale: 1.02 }}
                  whileTap={{ scale: 0.98 }}
                  onClick={() => navigate("/play-with-coach")}
                  className="cg-primary-action"
                >
                  <Swords className="h-4 w-4" strokeWidth={2} />
                  Play my first game
                  <ArrowRight className="h-4 w-4" strokeWidth={2} />
                </motion.button>
              </div>
              </div>
            </section>
            )}

            <section className="pt-8 border-t border-border/60">
              <p className="text-meta uppercase tracking-[0.22em] text-muted-foreground font-semibold mb-3">
                Already play elsewhere?
              </p>
              <p className="text-note text-muted-foreground mb-5 leading-relaxed max-w-[480px]">
                Connect your Chess.com or Lichess account and I'll analyze your existing games.
              </p>
              <button
                onClick={() => navigate("/import")}
                className="text-note text-foreground hover:underline transition-colors inline-flex min-h-[44px] items-center gap-1.5"
              >
                <Import className="h-3.5 w-3.5" strokeWidth={1.75} />
                Connect Chess.com or Lichess
              </button>
            </section>
          </motion.div>
        </div>
      </Layout>
    );
  }

  // ─── Main page ──────────────────────────────────────────────────────
  return (
    <Layout user={user}>
      <motion.div
        variants={pageEnter}
        initial="initial"
        animate="animate"
        className="cg-page"
        data-testid="home-page"
      >
        <motion.div variants={staggerContainer} initial="initial" animate="animate">
          {/* ─── GREETING ─── */}
          <motion.div variants={fadeInUp} className="flex items-baseline justify-between mb-10 md:mb-12">
            <p className="text-muted-foreground text-note">
              {displayName ? `${timeOfDayGreeting()}, ${displayName}.` : `${timeOfDayGreeting()}.`}
            </p>
            <p className="text-muted-foreground/60 text-meta uppercase tracking-[0.22em]">{formatWhen()}</p>
          </motion.div>

          {/* ─── YOUR LAST GAME ───
              The only card on this page built from BOTH sides of the board,
              so the only one that can say who was the better player rather
              than what he did wrong. It fetches on its own and renders
              nothing until it has an answer, because the review costs a few
              seconds the first time a game is seen and Home must not wait.

              It sits here, above the session, because it is the part of this
              page that changes every time he plays -- Mohit, 2026-10-16:
              *"something that keeps on changing as he keeps on playing
              games"*.

              It was first mounted inside the `!hasGames` branch above, where
              a card about his last game cannot ever appear. That is the fifth
              time this session a finished surface was wired into a branch its
              audience does not take, and the comment below already said so. */}
          {user?.coach_pages ? (
            /* ─── THE COACH PAGES HOME (docs/coach_pages_scope.md) ───
               Mohit, 2026-11-13: the coaching plan we developed for the player
               belongs on Home. The plan first (the read and the steps to the
               next level), then the last game, then what to do before the next
               one. The older blocks below (coach session, conversation, nav
               tiles) are left out for coach-pages players only. */
            <>
              {/* Today's tasks first (docs/daily_coach_plan_scope.md): the
                  day's slice of the plan below, plus one new thing. */}
              {/* ONE card, not two. Today and the plan were two identical
                  panels carrying two to-do lists that partly repeat each
                  other -- "find the better move in one of your games" above
                  and "find it in your own games" below -- so the player had
                  to work out whether they were the same work. They are: the
                  comment above has always said Today is the day's slice of
                  the plan. Now the page says it too. */}
              <motion.div variants={fadeInUp}>
                <section
                  id="today"
                  data-testid="home-coach-panel"
                  className="mb-10 rounded-panel border border-border/70 bg-card p-6 shadow-e2 md:p-8"
                >
                  {/* "Did it hold?" (GET /home/follow-up). It was mounted
                      only in the conversation branch below, which
                      coach-pages players never take, so on the 9G journey
                      Home never fetched it (item 7). */}
                  <FollowUpLine />
                  <DayCard flush />
                  <CoachPlanCard flush />
                  {/* Ask your coach (signed 17 Dec): in this branch AND the
                      other one, so every student has it. */}
                  <AskYourCoach className="mt-8 border-t border-border/60 pt-6" />
                </section>
              </motion.div>
              <motion.div variants={fadeInUp} className="mb-12 md:mb-16">
                <LastGameCard />
                <BetweenGamesPanel />
              </motion.div>
            </>
          ) : (
          <>
          <motion.div variants={fadeInUp} className="mb-12 md:mb-16">
            <LastGameCard />
            {/* BetweenGamesPanel lives in the coach-pages branch above: the
                server answers {enabled: false} for everyone else. Its two
                lines about the player himself reach everyone through
                HomeCoachLines (docs/home_behaviour_and_clock_scope.md). */}
            <HomeCoachLines />

          </motion.div>

          {/* ─── THE COACHING SESSION ───
              docs/home_as_a_coach_scope.md

              Mohit, 2026-10-07: *"it is still not looking like a coach, it
              looks like a report"* — and then the process itself: a coach reads
              your games, tells you what is good and what is bad, trains the
              bad, and plays you.

              THIS IS MOUNTED HERE BECAUSE THIS IS THE PAGE PEOPLE SEE. It went
              into CurriculumHome first, which looked right — that component is
              the newer, better-written home — and reaches NOBODY: measured
              2026-10-07, all 128 users fall through to this branch, because
              PERSONAL_CURRICULUM_ENABLED is not set on prod at all, so
              `curriculum.enabled` is false for everyone including admins. It is
              mounted in both, and this is the one that counts.

              That is the fourth time this session a finished surface was wired
              into a branch users do not take. The lesson is not "check the
              branch" — it is that "mounted" and "reaching a person" are
              different claims and only the second one is worth making.

              It absorbs FindingCard (the finding is now movement one's second
              line), SessionCard (its celebrated good move is the board inside
              movement one) and ChancesCard (passed in as movement one's
              assessment, because the reading IS part of what the coach knows
              about you). Three cards became one movement; nothing was dropped. */}
          <CoachMovements assessment={<ChancesCard />} />
          {lastSession?.story && (
            <motion.section ref={mirrorRef} variants={fadeInUp} className="mb-12 md:mb-16">
              <div className="text-meta uppercase tracking-[0.22em] text-muted-foreground font-semibold mb-4">
                Since you last played
              </div>
              <div className="cg-panel p-6">
                <p className="text-note leading-relaxed text-foreground">{lastSession.story}</p>
                {(lastSession.game_id || lastSession.game_ids?.[0]) && (
                  <button
                    onClick={() => {
                      track(ANALYTICS_EVENTS.FUNNEL_HOME_CTA_CLICKED, { cta: "review_this_game" });
                      navigate(`/game/${lastSession.game_id || lastSession.game_ids[0]}`);
                    }}
                    className="cg-link mt-4 text-note"
                  >
                    Review this game
                    <ChevronRight className="h-3 w-3" strokeWidth={2} />
                  </button>
                )}
              </div>
            </motion.section>
          )}

          {/* ─── THE COACH CONVERSATION ───
              See docs/home_page_coach_conversation_scope.md. This is the
              whole page now: relationship-stage opener, continuity, a
              hedged belief about why the headline pattern exists, one
              action, encouragement. Replaces the old ten-section stack
              (recommendations grid with elo/confidence numbers, a raw
              percentage-improvement line, a numeric domain-score grid,
              and five smaller cards that all competed for "the one thing
              to do today") with a single flow. No cards, no stats. */}
          {coachConversation?.has_conversation || canonicalContext ? (
            <motion.section variants={fadeInUp} className="cg-coach-card mb-16 md:mb-20 max-w-[720px]">
              {coachConversation?.thinking_signature && (
                <p className="text-body leading-relaxed text-foreground mb-5">
                  {coachConversation.thinking_signature}
                </p>
              )}
              {coachConversation?.narrative && (
                <>
                  <p className="text-body leading-relaxed text-foreground mb-5">
                    {coachConversation.narrative.stage_opener}
                  </p>
                  <p className="text-body leading-relaxed text-foreground mb-5">
                    {coachConversation.narrative.continuity}{" "}
                    {coachConversation.narrative.belief}
                  </p>
                </>
              )}
              {/* "I'll tell you how it looks tomorrow", answered: did the
                  advice hold in the new games (GET /home/follow-up). */}
              <FollowUpLine />
              {canonicalContext ? (
                <div ref={curriculumDecisionElementRef}>
                  <CanonicalFocusRail
                    context={canonicalContext}
                    onAction={(action) => {
                      track(ANALYTICS_EVENTS.FUNNEL_HOME_CTA_CLICKED, {
                        cta: "coaching_context_next_action",
                        schema_version: canonicalContext.schema_version,
                        context_id: canonicalContext.context_id,
                        instruction_id: canonicalContext.primary_focus?.instruction_id || null,
                        action_type: action.type,
                      });
                      if (currentLearningDecision) {
                        trackCurriculum(ANALYTICS_EVENTS.CURRICULUM_PRIMARY_CLICKED, {
                          surface: "legacy_home",
                          ...currentLearningDecision,
                          origin: "recommendation",
                          is_recommended: true,
                        });
                      }
                      navigate(action.href);
                    }}
                  />
                </div>
              ) : pic ? (
                <div ref={curriculumDecisionElementRef} className="experience-focus-rail border-l-2 border-[rgb(var(--cg-accent-rgb)/0.5)] pl-4 mb-7 max-w-[600px]">
                  <p className="cg-eyebrow mb-2">
                    {pic.learner_state?.label || "Learning"}
                    {pic.learner_state?.refresh_needed ? " · Refresh needed" : ""}
                  </p>
                  <p className="text-lead font-medium text-foreground mb-2">
                    {pic.focus_label}
                  </p>
                  <p className="text-note leading-relaxed text-foreground mb-2">
                    {pic.instruction_text || "Before you move, check whether the piece will be safe on its new square."}
                  </p>
                  <p className="text-note leading-relaxed text-muted-foreground">
                    I have seen this same decision in more than one of your games. We’ll stay with it until your response begins to change over the board.
                  </p>
                  {/* What else the games show. The picker already ranks these
                      and writes them onto the focus document, and until now
                      every one was thrown away: Home named one thing out of
                      six the system holds. components/FocusCard.jsx had this
                      block built and nothing ever mounted that component.

                      Topics only, no counts and no scores -- a mention is not
                      a plan, and the one instruction above stays the only
                      thing anyone is asked to do. */}
                                    {/* The drill for the shape this player takes least often
                      (docs/pin_skewer_drill_scope.md). The reading behind it was
                      already computed and stored and reached no screen here.
                      Deliberately one quiet link and not a card: Home names ONE
                      thing to do today, and this is not it -- it is somewhere to
                      go when they want to practise. The backend omits the field
                      entirely when there is no supply, so this cannot render a
                      dead link. */}
                  {activeFocus?.tactic_practice?.href && (
                    <div className="mt-4">
                      <Link
                        to={activeFocus.tactic_practice.href}
                        data-testid="tactic-practice-link"
                        className="inline-flex items-center text-note font-medium text-emerald-700 dark:text-emerald-400 hover:underline"
                      >
                        {activeFocus.tactic_practice.label} &rarr;
                      </Link>
                      <p className="mt-1 text-meta leading-relaxed text-muted-foreground">
                        {activeFocus.tactic_practice.because}
                      </p>
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2 mt-4">
                    <button
                      onClick={() => {
                        track(ANALYTICS_EVENTS.PIC_NEXT_ACTION_CLICKED, { action: "practice" });
                        if (currentLearningDecision) {
                          trackCurriculum(ANALYTICS_EVENTS.CURRICULUM_PRIMARY_CLICKED, {
                            surface: "legacy_home",
                            ...currentLearningDecision,
                            origin: "recommendation",
                            is_recommended: true,
                          });
                        }
                        navigate("/training/pattern/piece_safety");
                      }}
                      className="cg-primary-action"
                    >
                      Practise this
                    </button>
                    {!pic.focus_game || ["cancelled", "completed"].includes(pic.focus_game.status) ? (
                      <button
                        disabled={focusGameBusy}
                        onClick={() => updateFocusGame("commit")}
                        className="h-9 px-4 rounded-lg border border-border text-note font-medium hover:bg-muted/50 disabled:opacity-50"
                      >
                        Make my next game a Focus Game
                      </button>
                    ) : pic.focus_game.status === "waiting" ? (
                      <>
                        <span className="h-9 px-3 inline-flex items-center text-note text-muted-foreground">
                          Committed — play on Chess.com or Lichess, then sync.
                        </span>
                        <button
                          disabled={focusGameBusy}
                          onClick={() => updateFocusGame("cancel")}
                          className="h-9 px-3 text-meta text-muted-foreground hover:text-foreground disabled:opacity-50"
                        >
                          Cancel
                        </button>
                      </>
                    ) : pic.focus_game.status === "claimed" ? (
                      <>
                        <span className="h-9 px-3 inline-flex items-center text-note text-muted-foreground">
                          I found the game. I’ll use it to see whether the new habit appeared.
                        </span>
                        <button
                          disabled={focusGameBusy}
                          onClick={() => updateFocusGame("correct", { game_id: pic.focus_game.game_id })}
                          className="h-9 px-3 text-meta text-muted-foreground hover:text-foreground disabled:opacity-50"
                        >
                          That was not my Focus Game
                        </button>
                      </>
                    ) : null}
                  </div>
                </div>
              ) : (
                <p className="text-body leading-relaxed text-foreground font-medium mb-6">
                  {coachConversation.one_action}
                </p>
              )}
              {/* What they do with the chances their opponent hands them.
                  Sits after the focus action and before the sign-off, as a
                  quieter second voice: the action above is what to work on
                  this week, this is a habit for every move of every game.
                  Deliberately carries no numbers -- the rate chooses the
                  sentence and never appears in it. */}
              {coachConversation?.punish_line?.text && (
                <p className="text-note leading-relaxed text-muted-foreground mb-4">
                  {coachConversation.punish_line.headline}{" "}
                  <span className="text-foreground">
                    {coachConversation.punish_line.habit}
                  </span>
                </p>
              )}
              {coachConversation?.encouragement && (
                <p className="text-note text-muted-foreground mb-2">
                  {coachConversation.encouragement}
                </p>
              )}
              {coachConversation?.closing_line && (
                <p className="text-note text-muted-foreground mb-8">
                  {coachConversation.closing_line}
                </p>
              )}
              {!canonicalContext && !pic && <button
                ref={conversationEndRef}
                onClick={() => {
                  track(ANALYTICS_EVENTS.FUNNEL_HOME_CTA_CLICKED, { cta: "play_with_coach", has_conversation: true });
                  navigate("/play-with-coach");
                }}
                className="cg-primary-action"
              >
                Play with Coach
                <ArrowRight className="h-4 w-4" strokeWidth={2} />
              </button>}
            </motion.section>
          ) : (
            // No coaching context and no conversation. The coaching context
            // is rolled out to admin roles only, so on 2026-11-12 this branch
            // could reach 75 of 78 players with analysed games, 58 of whom had
            // a focus. The player file still knows what to work on:
            // PreparedFocus below. Keep this minimal.
            <>
              {(() => {
                const shouldShow = diagnosticStatus && diagnosticStatus.status !== "complete" && diagnosticStatus.status !== "superseded";
                return shouldShow;
              })() && (
                <motion.section variants={fadeInUp} className="mb-12 md:mb-16">
                  <div className="cg-coach-card">
                    <div className="flex items-start justify-between">
                      <div>
                        <h3 className="text-lead font-heading font-semibold text-foreground mb-2">Let me learn how you see the board.</h3>
                        <p className="text-note text-foreground/85 mb-4">
                          {diagnosticStatus.status === "in_progress"
                            ? "We have already started. Let’s pick up where you left off."
                            : "A short set of positions will help me choose the right first lesson for you."}
                        </p>
                        <button
                          onClick={() => navigate("/diagnostic")}
                          className="cg-secondary-action"
                        >
                          {diagnosticStatus.status === "in_progress" ? "Continue with me" : "Show me how I think"}
                          <ArrowRight className="h-3.5 w-3.5" strokeWidth={2} />
                        </button>
                      </div>
                    </div>
                  </div>
                </motion.section>
              )}
              {/* No conversation can mean two very different things, and
                  saying the wrong one is how a player with 52 analysed games
                  got told to go and play a game or two. `hasGames` separates
                  them. */}
              {/* Mohit, 2026-11-12: "I have not settled on the one pattern"
                  "should never show, coach should be very well prepared".
                  With games, the coach says what it works on, from the
                  player file (PreparedFocus). A coach-pages player already
                  reads the same file in BetweenGamesPanel above. */}
              {hasGames ? (
                !user?.coach_pages && (
                  <motion.section variants={fadeInUp} className="mb-12 md:mb-16 max-w-[620px]">
                    <PreparedFocus />
                  </motion.section>
                )
              ) : (
              <motion.section variants={fadeInUp} className="mb-12 md:mb-16 max-w-[620px]">
                <p className="text-body leading-relaxed text-foreground mb-5">
                  I'm still learning how you play. Play a game or two and I'll start noticing your habits.
                </p>
                <button
                  onClick={() => {
                    track(ANALYTICS_EVENTS.FUNNEL_HOME_CTA_CLICKED, {
                      cta: "play_with_coach",
                      has_conversation: false,
                    });
                    navigate("/play-with-coach");
                  }}
                  className="cg-primary-action"
                >
                  Play with Coach
                  <ArrowRight className="h-4 w-4" strokeWidth={2} />
                </button>
              </motion.section>
              )}
            </>
          )}

          {/* Ask your coach (signed 17 Dec), under the coach conversation, for
              every student this branch reaches. The coach-pages branch has
              its own, inside the coach panel. */}
          <motion.div variants={fadeInUp} className="mb-12 md:mb-16 max-w-[720px]">
            <AskYourCoach />
          </motion.div>

          {/* The session card and the chances card used to sit here, below
              everything, each fetching /home/session for itself. Both are now
              inside the coaching session at the top of the page: the good move
              the session card celebrated is the board in movement one, and the
              chances reading is movement one's assessment slot.

              Their mounting note is kept because it is still the rule: both
              had been wired inside the `canonicalContext ? ... : pic ? ...`
              ternary, where 51 of 52 users take the other arm, so they rendered
              for almost nobody. Nothing on this page that does not depend on a
              player's focus shape may sit inside a test for one. */}

          {/* ─── NAVIGATION TILES ───
              Deliberately faded — utilities, not today's mission. Mohit,
              2026-07-31 §7: "Now I'm back inside software... I'd fade
              those into the background." */}
          <motion.section variants={fadeInUp} className="mt-20 pt-10 border-t border-border/30 opacity-70 hover:opacity-100 transition-opacity">
            <p className="text-meta uppercase tracking-[0.22em] text-muted-foreground/70 font-medium mb-4">
              Other ways to improve
            </p>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {NAV.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.id}
                    onClick={() => {
                      track(ANALYTICS_EVENTS.FUNNEL_HOME_NAV_TILE_CLICKED, { tile: item.id });
                      navigate(item.href);
                    }}
                    className="experience-utility group p-3 rounded-xl border border-border/40 hover:border-border/70 bg-transparent hover:bg-slate-50 dark:hover:bg-slate-900/60 transition-colors text-left"
                  >
                    <Icon className="w-4 h-4 text-muted-foreground/70 group-hover:text-foreground mb-2 transition-colors" strokeWidth={1.5} />
                    <p className="text-meta font-medium text-muted-foreground group-hover:text-foreground transition-colors">{item.label}</p>
                    <p className="text-meta text-muted-foreground/60 mt-0.5">{item.sub}</p>
                  </button>
                );
              })}
            </div>
          </motion.section>
          </>
          )}
        </motion.div>
      </motion.div>
    </Layout>
  );
}
