// Funnel analytics (2026-07-14, path_to_10 Phase 5.2).
// PostHog is loaded via the index.html snippet (autocapture only until now —
// zero custom events meant the funnel was unmeasurable). This is the ONE
// place custom events go through: guarded so a blocked/missing PostHog can
// never break the app.
//
// Funnel vocabulary (keep names stable — dashboards key on them):
//   funnel_landing_viewed      — public landing page rendered
//   funnel_landing_cta_clicked — public landing CTA clicked; props: { source }
//   funnel_activation_cta      — welcome page primary action clicked
//   funnel_diagnostic_done     — diagnostic puzzles completed
//   funnel_import_done         — platform account linked / games synced
//   funnel_review_opened       — a game review (decryption) opened
//   funnel_training_solve      — a training puzzle attempted
//   funnel_pwc_started         — a Play-with-Coach session started
//   funnel_paywall_viewed      — pricing/paywall seen
//   funnel_payment_success     — Razorpay payment verified
//   funnel_home_viewed         — Home page load, any branch (onboarding /
//                                no-focus-yet / full conversation)
//   funnel_home_mirror_read    — "Since you last played" scrolled into view
//   funnel_home_conversation_scrolled — reached the end of the coach
//                                conversation (its main CTA button)
//   funnel_home_cta_clicked    — any primary Home CTA clicked; props:
//                                { cta: "play_with_coach"|"review_this_game",
//                                  has_conversation?: bool }
//   funnel_home_nav_tile_clicked — a faded nav tile clicked; props: { tile }
//   (Experiment 0, 2026-08-05 — Home had zero instrumentation before this.
//   "Return within 24h" is deliberately NOT its own event — compute it
//   downstream from repeat funnel_home_viewed timestamps.)
//
//   Diagnostic (Session 2 residency, 2026-08-05 — also had zero events
//   despite funnel_diagnostic_done being documented above and never
//   fired; superseded by this list, built around "where does commitment
//   break," not grading every answer):
//   diagnostic_started          — a genuinely new session (puzzle 1)
//   diagnostic_resumed          — returned to an already-in-progress
//                                 session; props: { puzzle_number }
//   diagnostic_first_answer     — first attempt submitted this session
//   diagnostic_puzzle_completed — any attempt submitted; props:
//                                 { puzzle_number } only — no verdict/
//                                 correctness, this is a funnel-position
//                                 signal, not a grading log
//   diagnostic_pause            — tab backgrounded mid-puzzle (unanswered
//                                 puzzle on screen); props: { puzzle_number }
//   diagnostic_exit_intent_shown — the exit-confirm modal opened; props:
//                                 { puzzle_number }
//   diagnostic_abandoned        — "Exit anyway" actually clicked; props:
//                                 { puzzle_number }
//   diagnostic_completed        — a diagnosis was produced, full run or
//                                 early exit; props: { exited_early, puzzle_count }
//   diagnostic_training_started — "Start training" clicked from the
//                                 results screen; props: { headline_gap }
//
//   insight_shown (2026-08-05, added per Mohit's activation-timeline
//   review — the timeline had no server-side event for "a personal
//   insight was delivered" at all; Signal A had been PostHog-only by
//   default). Deliberately minimal, source-agnostic: props:
//   { insight_id, source, version }. Wired ONLY into the diagnostic
//   results screen for now (source: "diagnostic") — Home and Game
//   Review are NOT wired yet. Not an oversight: which surface actually
//   delivers "the first undeniable proof ChessGuru understands me" is
//   an open question per the 5-user watch, and hardcoding "home"/
//   "review" as sources before that answer exists would smuggle an
//   unverified assumption into the instrumentation itself. Add those
//   once the qualitative study says where the real moment is.
//
//   pwc_insight_shown (Sprint 1, 2026-08-07 — PWC's own first-insight
//   funnel, distinct from the diagnostic's `insight_shown` above).
//   Fired from PostGameReflection.jsx when the postgame screen renders
//   a real `pattern_verdict` (Case A/B/C from pattern_memory_service's
//   decay model) — the signal a PWC player actually sees on the
//   in-session postgame card. Props: { session_id, type [failed/
//   partial/success], pattern, occurrences, move_number, is_first_pwc_
//   game, games_together, instruction_id, is_carried_forward }. The
//   last two (Sprint 2, docs/one_surviving_instruction_scope.md)
//   are non-null/true ONLY for rollout-gate-eligible users
//   (admin/super_admin, PWC_SURVIVING_INSTRUCTION_ENABLED) with a real
//   active user_active_focus — null/false for everyone else, which is
//   the right audit granularity (ineligible vs. no-active-focus both
//   mean "no canonical instruction this session"). Deliberately ONE
//   event covering what the
//   original Sprint 1 spec listed as 4 separate events (shown/seconds/
//   move_number/type) — they're all just props on one occurrence.
//   `pwc_completed_after_insight` and `pwc_returned_after_insight` from
//   that same spec are NOT separate emitted events: join this event's
//   (session_id, timestamp) against coach_sessions/postgame_analyses
//   downstream, same as the established "don't emit a return event,
//   compute it from repeat views" pattern used for Home's 24h-return
//   signal above. See docs/product_residency_notes.md Session 3 for
//   why `pattern_verdict`, not `coach_prescription`, is the real
//   signal here — the latter is written to postgame_analyses but only
//   ever read by Home's next-session narrative, never by this screen.
//
//   Personal Curriculum baseline (2026-08-28). These events observe the
//   unchanged legacy learning surfaces before the flag-protected /learn A/B.
//   They carry canonical content IDs and coarse funnel state only; no moves,
//   positions, player text, usernames, or database IDs.
//   curriculum_decision_shown / curriculum_primary_clicked /
//   curriculum_review_clicked — recommendation impression and choice
//   learn_viewed / progress_viewed / explore_opened — surface exposure
//   lesson_started / explanation_completed — lesson entry and transition
//   guided_attempt / independent_attempt / review_attempt — real attempts
//   back_to_plan — lesson return to the future coach-owned plan
//
//   Unified Play with Coach V1 (2026-09-14). These events contain only
//   coarse journey state; moves, FENs, captions, focus labels and session ids
//   remain server-side. Server session evidence owns chess truth and transfer.
//   pwc_unified_setup_viewed / pwc_unified_mode_selected /
//   pwc_unified_session_started / pwc_unified_first_move /
//   pwc_unified_help_requested / pwc_unified_session_resumed /
//   pwc_unified_postgame_action

// Canonical event IDs. Emitters import this object instead of repeating raw
// strings, so a rename cannot silently split one funnel into two event names.
export const ANALYTICS_EVENTS = Object.freeze({
  FUNNEL_LANDING_VIEWED: "funnel_landing_viewed",
  FUNNEL_LANDING_CTA_CLICKED: "funnel_landing_cta_clicked",
  FUNNEL_ACTIVATION_CTA: "funnel_activation_cta",
  FUNNEL_DIAGNOSTIC_DONE: "funnel_diagnostic_done",
  FUNNEL_IMPORT_DONE: "funnel_import_done",
  FUNNEL_REVIEW_OPENED: "funnel_review_opened",
  FUNNEL_TRAINING_SOLVE: "funnel_training_solve",
  FUNNEL_PWC_STARTED: "funnel_pwc_started",
  PWC_UNIFIED_SETUP_VIEWED: "pwc_unified_setup_viewed",
  PWC_UNIFIED_MODE_SELECTED: "pwc_unified_mode_selected",
  PWC_UNIFIED_SESSION_STARTED: "pwc_unified_session_started",
  PWC_UNIFIED_FIRST_MOVE: "pwc_unified_first_move",
  PWC_UNIFIED_HELP_REQUESTED: "pwc_unified_help_requested",
  PWC_UNIFIED_SESSION_RESUMED: "pwc_unified_session_resumed",
  PWC_UNIFIED_POSTGAME_ACTION: "pwc_unified_postgame_action",
  FUNNEL_PAYWALL_VIEWED: "funnel_paywall_viewed",
  FUNNEL_PAYMENT_ATTEMPTED: "funnel_payment_attempted",
  FUNNEL_PAYMENT_SUCCESS: "funnel_payment_success",
  FUNNEL_HOME_VIEWED: "funnel_home_viewed",
  FUNNEL_HOME_MIRROR_READ: "funnel_home_mirror_read",
  FUNNEL_HOME_CONVERSATION_SCROLLED: "funnel_home_conversation_scrolled",
  FUNNEL_HOME_CTA_CLICKED: "funnel_home_cta_clicked",
  FUNNEL_HOME_NAV_TILE_CLICKED: "funnel_home_nav_tile_clicked",
  FUNNEL_FIRST_AHA: "funnel_first_aha",
  ONBOARDING_STARTED: "onboarding_started",
  ONBOARDING_ACCOUNT_CONNECTED: "onboarding_account_connected",
  ONBOARDING_INTRO_COMPLETED: "onboarding_intro_completed",
  ONBOARDING_INTRO_SKIPPED: "onboarding_intro_skipped",
  ONBOARDING_RETURN_VISIT: "onboarding_return_visit",
  // The two ends of the wait on "Show me what you found". Neither end was
  // recorded, so how long a student sits in front of that button had to be
  // reconstructed from two collections and was never better than six
  // seconds. Both carry waited_ms by the student's own clock, so the two
  // numbers are differences on one clock and there is no skew to argue over.
  ONBOARDING_FIRST_GAME_OFFERED: "onboarding_first_game_offered",
  ONBOARDING_FIRST_GAME_OPENED: "onboarding_first_game_opened",
  ONBOARDING_DISCOVERY_VIEWED: "onboarding_discovery_viewed",
  ONBOARDING_COACHING_INTERACTION_COMPLETED: "onboarding_coaching_interaction_completed",
  ONBOARDING_OBJECTIVE_OPENED: "onboarding_objective_opened",
  ONBOARDING_LEVEL_CHOSEN: "onboarding_level_chosen",
  ONBOARDING_FIRST_STEPS_CLASS_DONE: "onboarding_first_steps_class_done",
  DIAGNOSTIC_STARTED: "diagnostic_started",
  DIAGNOSTIC_RESUMED: "diagnostic_resumed",
  DIAGNOSTIC_FIRST_ANSWER: "diagnostic_first_answer",
  DIAGNOSTIC_PUZZLE_COMPLETED: "diagnostic_puzzle_completed",
  DIAGNOSTIC_PAUSE: "diagnostic_pause",
  DIAGNOSTIC_EXIT_INTENT_SHOWN: "diagnostic_exit_intent_shown",
  DIAGNOSTIC_ABANDONED: "diagnostic_abandoned",
  DIAGNOSTIC_COMPLETED: "diagnostic_completed",
  DIAGNOSTIC_TRAINING_STARTED: "diagnostic_training_started",
  INSIGHT_SHOWN: "insight_shown",
  PWC_INSIGHT_SHOWN: "pwc_insight_shown",
  PIC_LESSON_STARTED: "pic_lesson_started",
  PIC_LESSON_MOVE_CHECKED: "pic_lesson_move_checked",
  PIC_FOCUS_GAME_UPDATED: "pic_focus_game_updated",
  PIC_NEXT_ACTION_CLICKED: "pic_next_action_clicked",
  CURRICULUM_DECISION_SHOWN: "curriculum_decision_shown",
  CURRICULUM_PRIMARY_CLICKED: "curriculum_primary_clicked",
  CURRICULUM_REVIEW_CLICKED: "curriculum_review_clicked",
  LEARN_VIEWED: "learn_viewed",
  PROGRESS_VIEWED: "progress_viewed",
  EXPLORE_OPENED: "explore_opened",
  LESSON_STARTED: "lesson_started",
  EXPLANATION_COMPLETED: "explanation_completed",
  GUIDED_ATTEMPT: "guided_attempt",
  INDEPENDENT_ATTEMPT: "independent_attempt",
  REVIEW_ATTEMPT: "review_attempt",
  BACK_TO_PLAN: "back_to_plan",
  HOME_DIAGNOSTIC_SHOWN: "home_diagnostic_shown",
  HOME_DIAGNOSTIC_STARTED: "home_diagnostic_started",
  HOME_DIAGNOSTIC_MOVE_STAGED: "home_diagnostic_move_staged",
  HOME_DIAGNOSTIC_REASON_SUBMITTED: "home_diagnostic_reason_submitted",
  HOME_DIAGNOSTIC_COMPONENT_SUBMITTED: "home_diagnostic_component_submitted",
  HOME_DIAGNOSTIC_TRANSFER_STARTED: "home_diagnostic_transfer_started",
  HOME_DIAGNOSTIC_NEXT_ACTION_STARTED: "home_diagnostic_next_action_started",
  HOME_DIAGNOSTIC_HELP_REQUESTED: "home_diagnostic_help_requested",
  HOME_DIAGNOSTIC_COMPLETED: "home_diagnostic_completed",
  HOME_DIAGNOSTIC_PAUSED: "home_diagnostic_paused",
  REVIEW_COACH_STARTED: "review_coach_started",
  REVIEW_COACH_REFLECTION_SUBMITTED: "review_coach_reflection_submitted",
  REVIEW_COACH_VISUAL_SHOWN: "review_coach_visual_shown",
  REVIEW_COACH_COMPARISON_OPENED: "review_coach_comparison_opened",
  REVIEW_COACH_COMPLETED: "review_coach_completed",
  REVIEW_COACH_NEXT_ACTION_STARTED: "review_coach_next_action_started",
  GAME_REVIEW_PRESCRIPTION_SERVED: "game_review_prescription_served",
  GAME_REVIEW_PRESCRIPTION_STARTED: "game_review_prescription_started",
  GAME_REVIEW_PRESCRIPTION_RESUMED: "game_review_prescription_resumed",
  GAME_REVIEW_PRESCRIPTION_DISMISSED: "game_review_prescription_dismissed",
  GAME_REVIEW_PRESCRIPTION_COMPLETED: "game_review_prescription_completed",
  GAME_REVIEW_NO_ELIGIBLE_GAME: "game_review_no_eligible_game",
  GAME_REVIEW_FALLBACK_OFFERED: "game_review_fallback_offered",
  GAME_STORY_LINE_OPENED: "game_story_line_opened",
  GAME_REVIEW_NEXT_PRESCRIPTION_SERVED: "game_review_next_prescription_served",
  REVIEW_VALIDATION_MODE_CHANGED: "review_validation_mode_changed",
  REVIEW_VALIDATION_SUBMITTED: "review_validation_submitted",
  // Coach pages exposure and action (docs/coaching_intelligence_scope.md, 1a).
  // Coarse only: no game ids, positions or text.
  COACH_PLAN_VIEWED: "coach_plan_viewed",
  PLAN_WORK_OPENED: "plan_work_opened",
  DAY_CARD_VIEWED: "day_card_viewed",
  DAY_TASK_OPENED: "day_task_opened",
  DAY_SIZE_CHANGED: "day_size_changed",
  STUDY_GAME_VIEWED: "study_game_viewed",
  STUDY_GAME_ANSWERED: "study_game_answered",
  THEME_SET_COMPLETED: "theme_set_completed",
  // Watch with coach (docs/coach_session_engine_scope.md). Stop positions only.
  WATCH_STARTED: "watch_started",
  WATCH_STOP_REACHED: "watch_stop_reached",
  WATCH_STOP_ANSWERED: "watch_stop_answered",
  WATCH_FINISHED: "watch_finished",
  WATCH_CLOSED: "watch_closed",
  WATCH_TRAP_LINE_SHOWN: "watch_trap_line_shown",
  WATCH_SAME_IDEA_SHOWN: "watch_same_idea_shown",
  WATCH_SAME_IDEA_OPENED: "watch_same_idea_opened",
  // Which page a student opened (2026-12-10). Only the browser can witness
  // this, so it has to be a client event. Props: { path }, and the path is
  // always a route PATTERN, never what is in the address bar -- see
  // pageOpened() below for why that matters.
  PAGE_OPENED: "page_opened",
});

const KNOWN_EVENT_IDS = new Set(Object.values(ANALYTICS_EVENTS));

export const CURRICULUM_ANALYTICS_VERSION = "personal_curriculum.baseline.v1";
export const REVIEW_VALIDATION_ANALYTICS_VERSION = "personalized_game_review.validation.v1";
export const ANALYTICS_CONTEXT_VERSION = "acquisition_readiness.phase0.v1";

const ANONYMOUS_ANALYTICS_CONTEXT = Object.freeze({
  analytics_context_version: ANALYTICS_CONTEXT_VERSION,
  actor_type: "anonymous",
  metrics_eligible: false,
});

let analyticsContext = { ...ANONYMOUS_ANALYTICS_CONTEXT };
let identifiedUserId = null;

const CURRICULUM_EVENT_IDS = new Set([
  ANALYTICS_EVENTS.CURRICULUM_DECISION_SHOWN,
  ANALYTICS_EVENTS.CURRICULUM_PRIMARY_CLICKED,
  ANALYTICS_EVENTS.CURRICULUM_REVIEW_CLICKED,
  ANALYTICS_EVENTS.LEARN_VIEWED,
  ANALYTICS_EVENTS.PROGRESS_VIEWED,
  ANALYTICS_EVENTS.EXPLORE_OPENED,
  ANALYTICS_EVENTS.LESSON_STARTED,
  ANALYTICS_EVENTS.EXPLANATION_COMPLETED,
  ANALYTICS_EVENTS.GUIDED_ATTEMPT,
  ANALYTICS_EVENTS.INDEPENDENT_ATTEMPT,
  ANALYTICS_EVENTS.REVIEW_ATTEMPT,
  ANALYTICS_EVENTS.BACK_TO_PLAN,
]);

const REVIEW_VALIDATION_EVENT_IDS = new Set([
  ANALYTICS_EVENTS.REVIEW_VALIDATION_MODE_CHANGED,
  ANALYTICS_EVENTS.REVIEW_VALIDATION_SUBMITTED,
]);

const HOME_DIAGNOSTIC_EVENT_IDS = new Set([
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_SHOWN,
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_STARTED,
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_MOVE_STAGED,
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_REASON_SUBMITTED,
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_COMPONENT_SUBMITTED,
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_TRANSFER_STARTED,
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_NEXT_ACTION_STARTED,
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_HELP_REQUESTED,
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_COMPLETED,
  ANALYTICS_EVENTS.HOME_DIAGNOSTIC_PAUSED,
]);

const HOME_DIAGNOSTIC_ALLOWED_PROP_KEYS = new Set([
  "surface",
  "state",
  "position_index",
  "help_action",
  "conclusion",
  "separate_soundness_issue",
  "question_index",
  "question_total",
  "next_action",
]);

// Privacy and schema boundary for the Personal Curriculum run-in. Emitters
// may supply only these coarse, stable dimensions. Everything else is dropped
// before it can reach PostHog.
const CURRICULUM_ALLOWED_PROP_KEYS = new Set([
  "surface",
  "decision_id",
  "decision_source",
  "recommendation_kind",
  "content_type",
  "content_id",
  "origin",
  "rating_band",
  "flag_state",
  "support_level",
  "outcome",
  "position_index",
  "attempt_number",
  "explore_level",
  "tab",
  "is_recommended",
]);

const safeCurriculumValue = (value) => {
  if (typeof value === "string") return value.slice(0, 120);
  if (typeof value === "boolean") return value;
  if (typeof value === "number" && Number.isFinite(value)) return value;
  return undefined;
};

const REVIEW_VALIDATION_ALLOWED_PROP_KEYS = new Set([
  "presentation_variant",
  "critical_truth_failure",
]);

// One fail-closed boundary for every explicit event. Specialized helpers keep
// their narrower schemas; this outer allowlist prevents a future generic
// track() caller from leaking a FEN, caption, game/session id, email, or free
// text to PostHog.
const ANALYTICS_ALLOWED_PROP_KEYS = new Set([
  "stop_count",
  "stop_index",
  "action",
  "action_kind",
  "action_type",
  "attempt_number",
  "chapter_count",
  "chapter_index",
  "chapter_role",
  "conclusion",
  "content_id",
  "content_kind",
  "content_type",
  "critical_truth_failure",
  "cta",
  "decision_id",
  "decision_source",
  "exited_early",
  "experience_version",
  "explore_level",
  "flag_state",
  "games_together",
  "game_mode",
  "has_conversation",
  "has_selected_opening",
  "help_action",
  "insight_id",
  "entry_source",
  "instrumentation_version",
  "is_recommended",
  "move_number",
  "next_action",
  "occurrences",
  "origin",
  "outcome",
  "path",
  "position_index",
  "presentation_variant",
  "puzzle_count",
  "puzzle_number",
  "question_index",
  "question_total",
  "rating_band",
  "recommendation_kind",
  "resumed",
  "schema_version",
  "separate_soundness_issue",
  "source",
  "state",
  "status",
  "support_level",
  "surface",
  "tab",
  "tile",
  "total_items",
  "type",
  "version",
  "was_loss",
  // Milliseconds, by the student's own clock, between two moments in one
  // sitting. Never a wall-clock time and never anything of theirs.
  "waited_ms",
]);

const safeAnalyticsValue = (value) => {
  if (typeof value === "string") return value.slice(0, 120);
  if (typeof value === "boolean") return value;
  if (typeof value === "number" && Number.isFinite(value)) return value;
  return undefined;
};

const safeInternalUserId = (value) => {
  if (typeof value !== "string") return null;
  const normalized = value.trim();
  return /^[A-Za-z0-9_-]{1,128}$/.test(normalized) ? normalized : null;
};

export function analyticsActorType(user, { demoMode = false } = {}) {
  if (!user || !safeInternalUserId(user.user_id)) return "excluded";
  if (user.analytics_excluded === true) return "excluded";
  if (demoMode || user.is_demo === true || user.user_id === "dev_user_local") return "demo";
  if (user.role === "admin" || user.role === "super_admin") return "staff";
  if (user.is_reviewer === true) return "reviewer";
  return "player";
}

export function configureAnalyticsContext(user, options = {}) {
  const internalUserId = safeInternalUserId(user?.user_id);
  const actorType = analyticsActorType(user, options);
  analyticsContext = {
    analytics_context_version: ANALYTICS_CONTEXT_VERSION,
    actor_type: actorType,
    metrics_eligible: actorType === "player",
  };

  try {
    if (typeof window === "undefined" || !window.posthog) return analyticsContext;
    if (identifiedUserId && (actorType !== "player" || internalUserId !== identifiedUserId)) {
      if (typeof window.posthog.reset === "function") window.posthog.reset();
      identifiedUserId = null;
    }
    if (
      actorType === "player" &&
      internalUserId &&
      internalUserId !== identifiedUserId &&
      typeof window.posthog.identify === "function"
    ) {
      // The opaque internal id is the only identity sent. Never add email,
      // name, platform username, rating, or chess-derived profile properties.
      window.posthog.identify(internalUserId);
      identifiedUserId = internalUserId;
    }
    if (typeof window.posthog.register === "function") {
      window.posthog.register(analyticsContext);
    }
  } catch (_e) {
    /* analytics must never break authentication or navigation */
  }
  return analyticsContext;
}

export function resetAnalyticsContext() {
  analyticsContext = { ...ANONYMOUS_ANALYTICS_CONTEXT };
  identifiedUserId = null;
  try {
    if (typeof window === "undefined" || !window.posthog) return;
    if (typeof window.posthog.reset === "function") window.posthog.reset();
    if (typeof window.posthog.register === "function") {
      window.posthog.register(analyticsContext);
    }
  } catch (_e) {
    /* analytics must never break logout */
  }
}

// ── Our own sink ───────────────────────────────────────────────────────
// Batched so a burst of events is one request, flushed on the way out with
// keepalive so leaving the page does not lose the most interesting event in
// the funnel -- the one just before someone left.
const PRODUCT_EVENT_ENDPOINT = "/api/analytics/events";
const PRODUCT_EVENT_FLUSH_MS = 4000;
const PRODUCT_EVENT_MAX_BATCH = 50;

let productEventQueue = [];
let productEventTimer = null;

function postProductEvents(events, { keepalive = false } = {}) {
  if (!events.length) return;
  try {
    fetch(PRODUCT_EVENT_ENDPOINT, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      keepalive,
      body: JSON.stringify({ events }),
    }).catch(() => {});
  } catch (_e) {
    /* analytics must never break the product */
  }
}

export function flushProductEvents({ keepalive = false } = {}) {
  if (productEventTimer) {
    clearTimeout(productEventTimer);
    productEventTimer = null;
  }
  const batch = productEventQueue;
  productEventQueue = [];
  postProductEvents(batch, { keepalive });
}

function enqueueProductEvent(event, props) {
  try {
    if (typeof window === "undefined") return;
    productEventQueue.push({ event, props });
    if (productEventQueue.length >= PRODUCT_EVENT_MAX_BATCH) {
      flushProductEvents();
      return;
    }
    if (!productEventTimer) {
      productEventTimer = setTimeout(
        () => flushProductEvents(),
        PRODUCT_EVENT_FLUSH_MS
      );
    }
  } catch (_e) {
    /* never break the product */
  }
}

if (typeof window !== "undefined" && !window.__cgProductEventsBound) {
  window.__cgProductEventsBound = true;
  window.addEventListener("pagehide", () =>
    flushProductEvents({ keepalive: true })
  );
}


export function track(event, props = {}) {
  try {
    if (!KNOWN_EVENT_IDS.has(event)) {
      if (process.env.NODE_ENV !== "production") {
        console.warn(`[analytics] ignored unknown event: ${event}`);
      }
      return;
    }
    const safeProps = {};
    for (const [key, value] of Object.entries(props || {})) {
      if (!ANALYTICS_ALLOWED_PROP_KEYS.has(key)) continue;
      const safeValue = safeAnalyticsValue(value);
      if (safeValue !== undefined) safeProps[key] = safeValue;
    }
    if (typeof window !== "undefined" && window.posthog && typeof window.posthog.capture === "function") {
      window.posthog.capture(event, { ...safeProps, ...analyticsContext });
    }
    // posthog is never initialised -- no init call, no project key, no env --
    // so the line above has always been dead and nothing a player did was
    // ever recorded. Everything we know about behaviour has had to be
    // reconstructed from database side-effects. Queue to our own collection
    // instead; it costs one request every few seconds and answers the
    // questions we actually have.
    enqueueProductEvent(event, { ...safeProps, ...analyticsContext });
  } catch (_e) {
    /* analytics must never break the product */
  }
}

// ── Which page a student opened ────────────────────────────────────────
// Every segment of the app's own route table, taken from App.js. Anything
// else is an id, a token or a name, and becomes ":id".
//
// An allow-list and not a pattern match on purpose. A path can carry a game
// id, a class invitation token or a username, and a regular expression that
// tries to spot those is one new route away from storing one. Here the worst a
// missing segment can do is put ":id" in a report; it can never leak.
const KNOWN_PATH_SEGMENTS = new Set(
  ("academy academy2 admin apply authoring authoring-review batch calculation-test captions " +
   "challenge class coach coach2 consent contact daily-fix dashboard detector-review detectors " +
   "diagnostic drafts drill endgames find focus game game-old games geometry geometry-gaps home " +
   "home-v2 homework import instrument interactive-moment invite journey lab learn llm-cost lobby2 " +
   "login maia-review mission model moments motif my-class onboarding opening-walkthrough openings " +
   "openings-overview pattern plan-outcomes plateau-breaker play play-with-coach positional-reasons " +
   "prescribed pricing privacy probe progress prototype quiz r reason-judge reasoning-trace recover " +
   "reflect refund replay reply-check reset-password result2 review safety settings shell2 skill " +
   "start student study terms theme theme2 today training traps v2 waitlist watch weaknesses welcome " +
   "why-queue").split(" ")
);

/** A route pattern for a pathname: known segments kept, everything else ":id".
 *  The query string and the hash are dropped whole -- a password-reset token
 *  and a class invitation both live there. */
export function routePattern(pathname) {
  const path = String(pathname || "").split("?")[0].split("#")[0];
  const parts = path.split("/").filter(Boolean);
  if (!parts.length) return "/";
  return "/" + parts.map((p) => (KNOWN_PATH_SEGMENTS.has(p) ? p : ":id")).join("/");
}

let lastPagePath = null;

/** Record that a page was opened. Safe to call on every render: the same path
 *  twice in a row is not a new page view, which is what React Router's repeat
 *  renders would otherwise produce. */
export function pageOpened(pathname) {
  const path = routePattern(pathname);
  if (path === lastPagePath) return;
  lastPagePath = path;
  track(ANALYTICS_EVENTS.PAGE_OPENED, { path });
}

/** For tests, and for a sign-out: the next page is a new one. */
export function resetPageOpened() {
  lastPagePath = null;
}

export function trackReviewValidation(event, props = {}) {
  if (!REVIEW_VALIDATION_EVENT_IDS.has(event)) {
    if (process.env.NODE_ENV !== "production") {
      console.warn(`[analytics] ignored non-review-validation event: ${event}`);
    }
    return;
  }
  const safeProps = {
    instrumentation_version: REVIEW_VALIDATION_ANALYTICS_VERSION,
  };
  for (const key of REVIEW_VALIDATION_ALLOWED_PROP_KEYS) {
    const safeValue = safeCurriculumValue(props[key]);
    if (safeValue !== undefined) safeProps[key] = safeValue;
  }
  track(event, safeProps);
}

export function trackHomeDiagnostic(event, props = {}) {
  if (!HOME_DIAGNOSTIC_EVENT_IDS.has(event)) return;
  const safeProps = {};
  for (const [key, value] of Object.entries(props)) {
    if (!HOME_DIAGNOSTIC_ALLOWED_PROP_KEYS.has(key)) continue;
    const safe = safeCurriculumValue(value);
    if (safe !== undefined) safeProps[key] = safe;
  }
  track(event, safeProps);
}

export function trackCurriculum(event, props = {}) {
  if (!CURRICULUM_EVENT_IDS.has(event)) {
    if (process.env.NODE_ENV !== "production") {
      console.warn(`[analytics] ignored non-curriculum event: ${event}`);
    }
    return;
  }

  const safeProps = {
    instrumentation_version: CURRICULUM_ANALYTICS_VERSION,
    flag_state: "legacy_control",
  };
  for (const [key, value] of Object.entries(props || {})) {
    if (!CURRICULUM_ALLOWED_PROP_KEYS.has(key)) continue;
    const safeValue = safeCurriculumValue(value);
    if (safeValue !== undefined) safeProps[key] = safeValue;
  }
  track(event, safeProps);
}
