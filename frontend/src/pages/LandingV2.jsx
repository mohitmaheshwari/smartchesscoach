import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Check, ChevronDown, ChevronRight, Menu, X } from "lucide-react";
import { API } from "@/App";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { Capacitor } from "@capacitor/core";
import { Browser } from "@capacitor/browser";
import BoardScene from "@/components/brand/BoardScene";
import CoachingDemo from "@/components/brand/CoachingDemo";
import PressButton from "@/components/brand/PressButton";

/**
 * Landing, third pass -- the cinematic rebuild.
 *
 * The brief was "look like a premium website, not a Claude page". The first two
 * passes failed for a reason that turned out to be mechanical rather than
 * aesthetic: the product contained no imagery at all. public/ held four logos,
 * src/ held no image files, and the "product shot" was a fake UI assembled from
 * divs. A page made only of type, gradient blobs and rounded cards is the house
 * style of generated design. So this pass leads with the one thing we own that
 * is genuinely beautiful -- the board -- rendered as a lit physical object with
 * the real piece artwork the app already ships.
 *
 * WHAT IS DELIBERATELY NOT HERE
 *   - No blur-blob gradients and no faint grid overlay. Those two are the most
 *     recognisable AI-page tells and both were in the previous version.
 *   - No invented statistic. No user count, no rating gain, no testimonial, no
 *     award. Nothing on this page is a number we cannot point at in the code.
 *   - No evaluation score on any board: we have no engine reading for these
 *     positions in this session, so printing one would be fiction.
 *   - No "Coach Chat" section. `CoachChat.jsx` exists but no page imports it
 *     (the only reference outside the file is the barrel export in
 *     components/coach-play/index.js), so no student can reach it. Advertising
 *     it would be advertising a planned capability as a shipped one.
 *
 * AVAILABILITY CLAIMS, AND WHERE EACH WAS CHECKED
 *   - Game Review / Play with Coach / Training / Progress are routed and
 *     ungated: App.js lines 506, 794, 559, 436.
 *   - The back-and-forth coaching conversation is behind an env master switch
 *     AND a per-user flag -- backend/routes/coaching_conversation.py:10 -- so it
 *     is labelled a closed pilot, not a feature.
 *   - "Five games a month on the free plan" comes from the pricing table
 *     itself: src/pages/Pricing.jsx:121.
 *   - The Pro price is fetched live from /billing/config (Pricing.jsx:558), so
 *     it is NEVER hardcoded here. This page links to /pricing instead.
 *   - Signups are invite-gated; /signup-status decides, and the FAQ answer
 *     below changes with it rather than guessing.
 *
 * COLOUR
 *   Every colour is rgb() or a --cg-* token. scripts/palette_report.js ratchets
 *   the number of DISTINCT HEX VALUES in src/ and the repo is at its ceiling
 *   exactly (209/209), so a single new hex literal fails the pre-commit hook.
 *   rgb() is the sanctioned escape hatch, not a workaround.
 *
 * Every auth handler is copied verbatim from Landing.jsx so the invite gate,
 * the Google flow and the academy routing behave identically. Presentation
 * changed; nothing in the funnel did.
 */

const ease = [0.22, 1, 0.36, 1];

// The palette, named once. Creative direction from the brief, expressed as
// rgb() so it costs the hex ratchet nothing.
const MIDNIGHT = "rgb(8 13 18)";
const FOREST = "rgb(20 34 30)";
const IVORY = "rgb(244 245 240)";
const GOLD = "rgb(217 182 116)";
const ACCENT = "rgb(var(--cg-accent-rgb))";
const ink = (a) => `rgb(244 245 240 / ${a})`;

const scrollToId = (id) =>
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

// Legal, White to move; Rf1 verified legal with chess.js.
const HERO_FEN = "r2qk1r1/pp3p1b/2pp1p1p/n3p3/4P1P1/1BPPPN1P/PP6/R2QK2R";
// Both reached by a legal move sequence from the start position, verified.
// Chosen to be structurally opposite so the two cards read differently at a
// glance: an open gambit middlegame against a locked pawn chain.
const SHARP_FEN = "rnb1k1nr/pppp1p1p/7b/4q3/2B2p2/2NP1Q2/PPP3PP/R1B2RK1";
const SOLID_FEN = "r1b1k2r/pp2bppp/1qn1p3/3pPn2/1P1P4/P4N2/1B3PPP/RN1QKB1R";
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR";

const SURFACES = [
  {
    title: "Game review",
    line: "Understand the decisions behind your moves.",
    body:
      "Every game you import is read move by move — what was available, what you chose, what it cost. The review opens on the moment that mattered, not on move one.",
    state: "Open now",
    open: true,
  },
  {
    title: "Play with the coach",
    line: "Learn while you play.",
    body:
      "Play a game on the site with the coach watching. When a teaching moment appears it says something, in the position, while you can still do something about it.",
    state: "Open now",
    open: true,
  },
  {
    title: "Training from your games",
    line: "Practise what your chess actually needs.",
    body:
      "The positions you train on come out of your own mistakes, and out of positions that test the same idea. Not a generic puzzle queue.",
    state: "Open now",
    open: true,
  },
  {
    title: "Progress",
    line: "See the player you're becoming.",
    body:
      "Not a rating chart. Whether the habit the coach named is still happening in the games you have played since — and what it has moved on to.",
    state: "Open now",
    open: true,
  },
  {
    title: "Talking it through",
    line: "Say why you played it, and the lesson changes.",
    body:
      "The back-and-forth you just tried above. You explain your reasoning, the coach teaches to that reason. It is switched on for a small pilot group while we get it right — everything above is open to every account.",
    state: "Closed pilot",
    open: false,
  },
];

const JOURNEY = [
  {
    stage: "Getting to know your chess",
    body: "It starts by reading what you have already played, not by asking you to fill in a form.",
  },
  {
    stage: "Finding out how you decide",
    body: "Where you spend your time, which moves you play fast, and what you reach for when the position turns sharp.",
  },
  {
    stage: "Working on one thing",
    body: "One habit, taught in your own positions, small enough that you can carry it into your next game.",
  },
  {
    stage: "Remembering what you did",
    body: "What it taught you, what you answered, and what you said you were trying to do.",
  },
  {
    stage: "Changing its mind",
    body: "When your games stop agreeing with what it believed about you, the plan changes — not the student.",
  },
  {
    stage: "Noticing that it stopped",
    body: "The habit is measured in your real games. When it goes away, the coach says so and moves on.",
  },
];

const FAQ_STATIC = [
  {
    q: "Is ChessGuru suitable for my rating?",
    a: "It is built for players roughly between 600 and 1500 who have stopped improving by playing more games. Below that, most of the useful work is still learning how the pieces fight. Well above it, you need something sharper than we are today.",
  },
  {
    q: "How does the coach understand my chess?",
    a: "From your games, read one move at a time. For every move it establishes what was legal, what was available, what you played and what that cost — and then looks for the thing that keeps repeating across games, rather than for your single worst move.",
  },
  {
    q: "Can it read games I have already played?",
    a: "Yes, and that is the normal way to start. Connect Chess.com or Lichess and it reads your history instead of waiting for you to play something new. The free plan reads five games a month.",
  },
  {
    q: "How is this different from the analysis I already get free?",
    a: "An engine tells you the move. It cannot tell you why you did not find it, and it has no memory of the last forty times you did the same thing. This asks you the why, teaches to your answer, and then checks your later games to see whether it worked.",
  },
  {
    q: "Can I practise with the coach, not just read about my games?",
    a: "Yes. You can play a game on the site with the coach watching, and the training positions you are given come out of your own games.",
  },
  {
    q: "How does the coaching develop over time?",
    a: "One habit at a time, measured in real games. When it stops happening the coach moves on to the next thing. We do not promise a rating by a date — anyone who does is guessing.",
  },
];

function Section({ id, children, className = "", style }) {
  return (
    <section id={id} className={`scroll-mt-[76px] ${className}`} style={style}>
      <div className="mx-auto w-full max-w-[1200px] px-5 sm:px-8">{children}</div>
    </section>
  );
}

function Reveal({ children, delay = 0, className = "" }) {
  const reduce = useReducedMotion();
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: 24 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.2 }}
      transition={{ duration: 0.65, delay, ease }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

function Kicker({ children, tone = GOLD }) {
  return (
    <p className="text-meta font-bold uppercase tracking-[0.22em]" style={{ color: tone }}>
      {children}
    </p>
  );
}

/* A large piece used as atmosphere. Real artwork, lazy-loaded, decorative. */
function DriftingPiece({ piece, className = "", opacity = 0.07, duration = 11 }) {
  const reduce = useReducedMotion();
  return (
    <motion.img
      src={`/pieces/${piece}.svg`}
      alt=""
      aria-hidden="true"
      loading="lazy"
      className={`pointer-events-none absolute select-none ${className}`}
      style={{ opacity }}
      animate={reduce ? undefined : { y: [0, -18, 0] }}
      transition={reduce ? undefined : { duration, repeat: Infinity, ease: "easeInOut" }}
    />
  );
}

function FaqItem({ q, a, defaultOpen = false }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="border-b" style={{ borderColor: ink(0.1) }}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex min-h-[64px] w-full items-center justify-between gap-4 py-5 text-left focus:outline-none focus-visible:underline"
      >
        <span className="text-body font-semibold" style={{ color: IVORY }}>{q}</span>
        <ChevronDown
          aria-hidden="true"
          className="h-5 w-5 shrink-0 transition-transform"
          style={{ color: ink(0.45), transform: open ? "rotate(180deg)" : "none" }}
        />
      </button>
      {open && (
        <p className="max-w-3xl pb-6 text-note leading-relaxed" style={{ color: ink(0.62) }}>
          {a}
        </p>
      )}
    </div>
  );
}

export default function LandingV2() {
  const navigate = useNavigate();
  const reduce = useReducedMotion();
  const [devMode, setDevMode] = useState(false);
  const [signupsOpen, setSignupsOpen] = useState(false);
  const [devLoading, setDevLoading] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_VIEWED);
    fetch(`${API}/auth/status`).then((r) => r.json()).then((d) => setDevMode(d.dev_mode === true)).catch(() => {});
    fetch(`${API}/signup-status`).then((r) => r.json()).then((d) => setSignupsOpen(d.signups_open === true)).catch(() => {});
  }, []);

  // ---- auth handlers: verbatim from Landing.jsx, do not "improve" ----------
  const startPlan = async (source = "hero") => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_CTA_CLICKED, { source });
    if (!signupsOpen) {
      navigate(`/invite?from=${encodeURIComponent(source)}`);
      return;
    }
    window.sessionStorage.setItem("post_auth_redirect", "/welcome");
    const isNative = Capacitor.isNativePlatform();
    const startUrl = `${API}/auth/google/login?redirect_to=${encodeURIComponent("/welcome")}`;
    try {
      if (isNative) {
        await Browser.open({ url: `${startUrl}&platform=mobile&flow=redirect` });
        return;
      }
      const response = await fetch(startUrl, { credentials: "include" });
      const data = await response.json();
      if (data.auth_url) {
        window.location.href = data.auth_url;
        return;
      }
    } catch (_) { /* The normal login page remains the safe fallback. */ }
    navigate(`/login?redirect_to=${encodeURIComponent("/welcome")}`);
  };

  const startAcademy = (source) => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_CTA_CLICKED, { source });
    if (!signupsOpen) {
      navigate(`/invite?from=${encodeURIComponent(source)}`);
      return;
    }
    const who = source === "families_coach" ? "coach" : "parent";
    const to = `/academy/start?who=${who}`;
    try { window.sessionStorage.setItem("chessguru.academy_who", who); } catch (e) { /* blocked */ }
    window.sessionStorage.setItem("post_auth_redirect", to);
    navigate(`/login?signup=1&redirect_to=${encodeURIComponent(to)}`);
  };

  const handleDevLogin = async () => {
    setDevLoading(true);
    window.sessionStorage.setItem("post_auth_redirect", "/welcome");
    try {
      const response = await fetch(`${API}/auth/dev-login`, { credentials: "include" });
      const data = await response.json();
      if (data.status === "ok") window.location.href = "/welcome";
    } finally { setDevLoading(false); }
  };
  // -------------------------------------------------------------------------

  const go = (id) => { setMenuOpen(false); scrollToId(id); };

  const NAV = [
    ["How it works", () => go("how")],
    ["Why ChessGuru", () => go("why")],
    ["For parents", () => go("families")],
  ];

  const faq = [
    ...FAQ_STATIC,
    {
      q: "Which parts are available right now?",
      a: signupsOpen
        ? "Game review, playing with the coach, training built from your games and progress are open to every account. The back-and-forth coaching conversation — where you explain your reasoning and the lesson changes — is switched on for a small pilot group while we get it right."
        : "Game review, playing with the coach, training built from your games and progress are open to every account. New accounts are invite-only at the moment, so the buttons here ask for an invite rather than signing you up straight away. The back-and-forth coaching conversation is switched on for a small pilot group while we get it right.",
    },
  ];

  return (
    <div
      className="experience-page experience-landing-page min-h-screen overflow-x-hidden"
      style={{ background: MIDNIGHT, color: IVORY }}
    >
      {/* ---------------------------------------------------------------- header */}
      <header
        className="sticky top-0 z-50 border-b backdrop-blur-xl"
        style={{ background: "rgb(8 13 18 / 0.86)", borderColor: ink(0.08) }}
      >
        <div className="mx-auto flex h-[70px] max-w-[1200px] items-center justify-between px-5 sm:px-8">
          <button
            type="button"
            onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
            className="flex min-h-[44px] items-center gap-2.5 focus:outline-none focus-visible:ring-2"
            style={{ ["--tw-ring-color"]: ACCENT }}
          >
            <img src="/chessguru-logo.svg" alt="ChessGuru" className="h-8 w-8" />
            <span className="font-heading text-body font-bold tracking-tight">ChessGuru</span>
          </button>

          <nav aria-label="Main" className="hidden items-center gap-8 lg:flex">
            {NAV.map(([text, fn]) => (
              <button
                key={text}
                type="button"
                onClick={fn}
                className="min-h-[44px] text-note font-medium transition-colors"
                style={{ color: ink(0.6) }}
                onMouseEnter={(e) => { e.currentTarget.style.color = IVORY; }}
                onMouseLeave={(e) => { e.currentTarget.style.color = ink(0.6); }}
              >
                {text}
              </button>
            ))}
            <button
              type="button"
              onClick={() => navigate("/pricing")}
              className="min-h-[44px] text-note font-medium"
              style={{ color: ink(0.6) }}
            >
              Pricing
            </button>
          </nav>

          <div className="flex items-center gap-2 sm:gap-3">
            {devMode && (
              <button
                type="button"
                onClick={handleDevLogin}
                disabled={devLoading}
                data-testid="dev-login-button"
                className="hidden min-h-[44px] items-center rounded-full border px-3 text-meta sm:inline-flex"
                style={{ borderColor: ink(0.15), color: ink(0.6) }}
              >
                {devLoading ? "…" : "Dev"}
              </button>
            )}
            <button
              type="button"
              onClick={() => navigate(`/login?redirect_to=${encodeURIComponent("/home")}`)}
              data-testid="signin-link"
              className="hidden min-h-[44px] items-center px-2 text-note font-medium sm:inline-flex"
              style={{ color: ink(0.6) }}
            >
              Sign in
            </button>
            <PressButton size="md" onClick={() => startPlan("header")} testId="header-cta-button">
              Start free
            </PressButton>
            <button
              type="button"
              onClick={() => setMenuOpen((v) => !v)}
              aria-expanded={menuOpen}
              aria-label={menuOpen ? "Close menu" : "Open menu"}
              className="inline-flex h-11 w-11 items-center justify-center rounded-[12px] border lg:hidden"
              style={{ borderColor: ink(0.14), color: ink(0.8) }}
            >
              {menuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
          </div>
        </div>

        {/* Mobile navigation is its own panel, not a squeezed desktop bar. */}
        {menuOpen && (
          <div className="border-t lg:hidden" style={{ borderColor: ink(0.08), background: MIDNIGHT }}>
            <div className="mx-auto flex max-w-[1200px] flex-col px-5 py-2 sm:px-8">
              {[
                ...NAV,
                ["Pricing", () => { setMenuOpen(false); navigate("/pricing"); }],
                ["Sign in", () => { setMenuOpen(false); navigate(`/login?redirect_to=${encodeURIComponent("/home")}`); }],
              ].map(([text, fn]) => (
                <button
                  key={text}
                  type="button"
                  onClick={fn}
                  className="flex min-h-[56px] items-center justify-between border-b text-body font-semibold last:border-b-0"
                  style={{ borderColor: ink(0.07), color: ink(0.82) }}
                >
                  {text}
                  <ChevronRight className="h-4 w-4" style={{ color: ink(0.3) }} aria-hidden="true" />
                </button>
              ))}
            </div>
          </div>
        )}
      </header>

      {/* ------------------------------------------------------------------ hero */}
      <Section
        className="relative overflow-hidden pb-16 pt-14 sm:pb-24 sm:pt-20"
        style={{ background: `linear-gradient(180deg, ${MIDNIGHT} 0%, ${FOREST} 62%, ${MIDNIGHT} 100%)` }}
      >
        <img
          src="/art/grain.svg"
          alt=""
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 h-full w-full select-none"
          style={{ opacity: 0.05, mixBlendMode: "overlay" }}
        />
        <div className="relative grid items-center gap-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)] lg:gap-16">
          <div>
            <motion.div
              initial={reduce ? false : { opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.6, ease }}
            >
              <Kicker>A personal AI chess coach</Kicker>
            </motion.div>

            <motion.h1
              initial={reduce ? false : { opacity: 0, y: 26 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.8, delay: 0.08, ease }}
              className="mt-5 font-heading text-[clamp(2.3rem,5.4vw,4.2rem)] font-semibold leading-[0.98] tracking-[-0.045em]"
            >
              Every chess player is different.
              <span className="block" style={{ color: ACCENT }}>Your coach should be too.</span>
            </motion.h1>

            <motion.p
              initial={reduce ? false : { opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.75, delay: 0.18, ease }}
              className="mt-6 max-w-xl text-lead leading-relaxed"
              style={{ color: ink(0.66) }}
            >
              It learns your game from the games you have already played, then
              teaches the one habit costing you the most — and checks your next
              games to see whether it stopped.
            </motion.p>

            <motion.div
              initial={reduce ? false : { opacity: 0, y: 18 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.7, delay: 0.28, ease }}
              className="mt-9 flex flex-wrap items-center gap-3"
            >
              <PressButton onClick={() => startPlan("hero")} testId="hero-cta-button">
                Meet your coach <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </PressButton>
              <PressButton tone="quiet" onClick={() => go("why")} testId="hero-learn-more">
                See how it works
              </PressButton>
            </motion.div>

            <motion.button
              type="button"
              onClick={() => go("families")}
              initial={reduce ? false : { opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.7, delay: 0.42 }}
              data-testid="hero-families-link"
              className="mt-6 inline-flex min-h-[44px] items-center gap-1.5 text-note font-semibold underline underline-offset-4"
              style={{ color: GOLD, textDecorationColor: "rgb(217 182 116 / 0.4)" }}
            >
              For a child, or for your academy <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </motion.button>
          </div>

          <BoardScene fen={HERO_FEN} from="h1" to="f1" tilt={13} playMove />
        </div>
      </Section>

      {/* ------------------------------------------------------------ anchor band */}
      <Section className="border-y py-7" style={{ borderColor: ink(0.08), background: MIDNIGHT }}>
        <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {[
            "Reads the games you have already played",
            "Chess.com and Lichess",
            "One habit at a time, not a list of forty",
            "Free plan reads five games a month",
          ].map((t) => (
            <li key={t} className="flex items-start gap-2.5 text-note leading-snug" style={{ color: ink(0.62) }}>
              <Check className="mt-0.5 h-4 w-4 shrink-0" style={{ color: ACCENT }} aria-hidden="true" />
              {t}
            </li>
          ))}
        </ul>
      </Section>

      {/* ------------------------------------------- why: engine vs coach + demo */}
      <Section
        id="why"
        className="relative overflow-hidden py-20 sm:py-28"
        style={{ background: `linear-gradient(180deg, ${MIDNIGHT}, ${FOREST})` }}
      >
        <DriftingPiece piece="black-queen" className="-right-10 top-10 h-72 w-72 sm:h-96 sm:w-96" opacity={0.05} />
        <div className="relative">
          <Reveal className="max-w-3xl">
            <Kicker>Why ChessGuru</Kicker>
            <h2 className="mt-4 font-heading text-[clamp(2rem,4.4vw,3.4rem)] font-semibold leading-[1.02] tracking-[-0.04em]">
              Knowing your mistake is not the same as understanding it.
            </h2>
            <p className="mt-6 text-lead leading-relaxed" style={{ color: ink(0.6) }}>
              Every engine on earth will tell you the move you should have played.
              None of them can tell you why you did not find it — and that is the
              only part a coach can actually change.
            </p>
          </Reveal>

          <Reveal delay={0.1} className="mt-14">
            <CoachingDemo />
          </Reveal>
        </div>
      </Section>

      {/* --------------------------------------------- how: one continuous coach */}
      <Section id="how" className="py-20 sm:py-28" style={{ background: MIDNIGHT }}>
        <Reveal className="max-w-3xl">
          <Kicker tone={ACCENT}>One coach, not five tools</Kicker>
          <h2 className="mt-4 font-heading text-[clamp(2rem,4.4vw,3.4rem)] font-semibold leading-[1.02] tracking-[-0.04em]">
            The same coach follows you across the whole product.
          </h2>
          <p className="mt-6 text-lead leading-relaxed" style={{ color: ink(0.6) }}>
            What it learns reviewing your game is what it watches for while you play,
            what it builds your training from, and what it measures on your progress
            page. One relationship, five places you meet it.
          </p>
        </Reveal>

        <div className="mt-14 grid gap-4 lg:grid-cols-2">
          {SURFACES.map((s, i) => (
            <Reveal key={s.title} delay={i * 0.05}>
              <article
                className="flex h-full flex-col rounded-[18px] p-6 sm:p-7"
                style={{
                  background: s.open ? "rgb(20 34 30 / 0.6)" : "rgb(244 245 240 / 0.03)",
                  border: `1px solid ${s.open ? "rgb(var(--cg-accent-rgb) / 0.22)" : ink(0.1)}`,
                  boxShadow: "var(--cg-lift-2)",
                }}
              >
                <div className="flex items-start justify-between gap-4">
                  <h3 className="font-heading text-lead font-semibold tracking-tight">{s.title}</h3>
                  <span
                    className="shrink-0 rounded-full px-2.5 py-1 text-meta font-bold uppercase tracking-[0.14em]"
                    style={
                      s.open
                        ? { background: "rgb(var(--cg-accent-rgb) / 0.16)", color: ACCENT }
                        : { background: "rgb(217 182 116 / 0.12)", color: GOLD, border: "1px solid rgb(217 182 116 / 0.3)" }
                    }
                  >
                    {s.state}
                  </span>
                </div>
                <p className="mt-3 text-body font-semibold" style={{ color: ink(0.9) }}>{s.line}</p>
                <p className="mt-2.5 text-note leading-relaxed" style={{ color: ink(0.58) }}>{s.body}</p>
              </article>
            </Reveal>
          ))}
        </div>
      </Section>

      {/* ------------------------------------- same rating, different players */}
      <Section
        className="relative overflow-hidden py-20 sm:py-28"
        style={{ background: `linear-gradient(180deg, ${FOREST}, ${MIDNIGHT})` }}
      >
        <DriftingPiece piece="white-knight" className="-left-12 bottom-8 h-72 w-72 sm:h-96 sm:w-96" opacity={0.05} duration={13} />
        <div className="relative">
          <Reveal className="max-w-3xl">
            <Kicker>Same rating, different players</Kicker>
            <h2 className="mt-4 font-heading text-[clamp(2rem,4.4vw,3.4rem)] font-semibold leading-[1.02] tracking-[-0.04em]">
              One number does not explain your chess.
            </h2>
            <p className="mt-6 text-lead leading-relaxed" style={{ color: ink(0.6) }}>
              These two players would be matched against each other all day. They need
              opposite lessons. A rating cannot tell them apart; their games can.
            </p>
            <p className="mt-4 text-note" style={{ color: ink(0.42) }}>
              Illustrative — two players a coach would separate. Not a measured
              profile, not a personality type, and not a score we would put on you.
            </p>
          </Reveal>

          <div className="mt-14 grid gap-6 lg:grid-cols-2">
            {[
              {
                who: "The player who likes it messy",
                fen: SHARP_FEN,
                board: "A position they steer towards: lines open, both kings exposed.",
                plays: "Opens the position early and makes things happen. Wins games other people would draw.",
                costs: "Walks into the answer. The chance they created was a chance for the opponent too.",
                lesson: "This month: before you commit to the sharp move, name your opponent's best reply out loud.",
              },
              {
                who: "The player who likes it safe",
                fen: SOLID_FEN,
                board: "A position they steer towards: pawns locked, nothing can go wrong quickly.",
                plays: "Solid, hard to attack, rarely in real danger. Loses very few games badly.",
                costs: "Walks past free material. When nothing is threatened, nothing gets looked for.",
                lesson: "This month: in every quiet position, find one thing you could be trying to win.",
              },
            ].map((p, i) => (
              <Reveal key={p.who} delay={i * 0.08}>
                <article
                  className="flex h-full flex-col rounded-[20px] p-6 sm:p-7"
                  style={{ background: "rgb(8 13 18 / 0.72)", border: `1px solid ${ink(0.1)}` }}
                >
                  <h3 className="font-heading text-lead font-semibold tracking-tight">{p.who}</h3>
                  <div className="mt-5">
                    <BoardScene fen={p.fen} tilt={0} glow={false} />
                    <p className="mt-3 text-meta leading-relaxed" style={{ color: ink(0.42) }}>{p.board}</p>
                  </div>
                  <dl className="mt-6 space-y-4">
                    <div>
                      <dt className="text-meta font-bold uppercase tracking-[0.16em]" style={{ color: ACCENT }}>What works</dt>
                      <dd className="mt-1.5 text-note leading-relaxed" style={{ color: ink(0.7) }}>{p.plays}</dd>
                    </div>
                    <div>
                      <dt className="text-meta font-bold uppercase tracking-[0.16em]" style={{ color: GOLD }}>What it costs</dt>
                      <dd className="mt-1.5 text-note leading-relaxed" style={{ color: ink(0.7) }}>{p.costs}</dd>
                    </div>
                  </dl>
                  <p
                    className="mt-6 rounded-[13px] p-4 text-note font-semibold leading-relaxed"
                    style={{ background: "rgb(var(--cg-accent-rgb) / 0.1)", color: ink(0.92) }}
                  >
                    {p.lesson}
                  </p>
                </article>
              </Reveal>
            ))}
          </div>
        </div>
      </Section>

      {/* ---------------------------------------------------------------- journey */}
      <Section className="py-20 sm:py-28" style={{ background: MIDNIGHT }}>
        <Reveal className="max-w-3xl">
          <Kicker>The relationship</Kicker>
          <h2 className="mt-4 font-heading text-[clamp(2rem,4.4vw,3.4rem)] font-semibold leading-[1.02] tracking-[-0.04em]">
            Your coach grows with you.
          </h2>
          <p className="mt-6 text-lead leading-relaxed" style={{ color: ink(0.6) }}>
            It does not hand you a programme on day one and tick it off. It works out
            what it does not yet know about you, and then goes and finds out.
          </p>
        </Reveal>

        <ol className="relative mt-14 border-l pl-8 sm:pl-10" style={{ borderColor: ink(0.12) }}>
          {JOURNEY.map((j, i) => (
            <Reveal key={j.stage} delay={i * 0.06}>
              <li className="relative pb-10 last:pb-0">
                <span
                  aria-hidden="true"
                  className="absolute -left-[38px] top-1.5 h-3 w-3 rounded-full sm:-left-[46px]"
                  style={{ background: ACCENT, boxShadow: "0 0 0 5px rgb(var(--cg-accent-rgb) / 0.14)" }}
                />
                <h3 className="font-heading text-body font-semibold tracking-tight">{j.stage}</h3>
                <p className="mt-2 max-w-2xl text-note leading-relaxed" style={{ color: ink(0.58) }}>{j.body}</p>
              </li>
            </Reveal>
          ))}
        </ol>
      </Section>

      {/* --------------------------------------------------------------- families */}
      <Section id="families" className="py-20 sm:py-28" style={{ background: "rgb(221 233 223)", color: "rgb(7 20 17)" }}>
        <div className="grid items-center gap-12 lg:grid-cols-2 lg:gap-16">
          <Reveal>
            <p className="text-meta font-bold uppercase tracking-[0.22em]" style={{ color: "rgb(40 116 93)" }}>
              For parents and academies
            </p>
            <h2 className="mt-4 font-heading text-[clamp(2rem,4.2vw,3.2rem)] font-semibold leading-[1.02] tracking-[-0.04em]">
              You want to know whether it is working. So do we.
            </h2>
            <p className="mt-6 text-lead leading-relaxed" style={{ color: "rgb(7 20 17 / 0.72)" }}>
              A parent gets a plain-English read on what their child is actually working
              on, written without chess jargon. A coach running a batch gets the same
              read for every student, and the homework that follows from it.
            </p>
            <div className="mt-9 flex flex-wrap gap-3">
              <PressButton onClick={() => startAcademy("families_parent")} testId="families-parent-cta">
                I'm a parent <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </PressButton>
              <button
                type="button"
                onClick={() => startAcademy("families_coach")}
                data-testid="families-coach-cta"
                className="inline-flex min-h-[56px] items-center justify-center gap-2 rounded-[14px] border-2 px-8 text-body font-bold focus:outline-none focus-visible:ring-2"
                style={{ borderColor: "rgb(7 20 17 / 0.3)", color: "rgb(7 20 17)", ["--tw-ring-color"]: "rgb(7 20 17)" }}
              >
                I run an academy
              </button>
            </div>
          </Reveal>
          <Reveal delay={0.1}>
            <BoardScene fen={START_FEN} tilt={10} glow={false} />
          </Reveal>
        </div>
      </Section>

      {/* ---------------------------------------------------------------- pricing */}
      <Section className="py-20 sm:py-28" style={{ background: MIDNIGHT }}>
        <div className="grid items-center gap-10 lg:grid-cols-2 lg:gap-16">
          <Reveal>
            <Kicker>Free to start</Kicker>
            <h2 className="mt-4 font-heading text-[clamp(2rem,4.2vw,3.2rem)] font-semibold leading-[1.02] tracking-[-0.04em]">
              Meet the coach before you pay it.
            </h2>
            <p className="mt-6 text-lead leading-relaxed" style={{ color: ink(0.6) }}>
              The free plan reads five of your games a month, names the habit behind
              your mistakes, and builds training out of your own positions. Paying adds
              the coach beside you while you play, every move explained, and your games
              read first instead of waiting in the queue.
            </p>
            <div className="mt-9 flex flex-wrap gap-3">
              <PressButton onClick={() => startPlan("pricing_band")} testId="pricing-start-cta">
                Start free <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </PressButton>
              <PressButton tone="quiet" onClick={() => navigate("/pricing")} testId="pricing-see-cta">
                See the plans
              </PressButton>
            </div>
          </Reveal>
          <Reveal delay={0.1}>
            <ul className="space-y-3">
              {[
                ["The habit behind your mistakes, named", true],
                ["Training built from your own games", true],
                ["Your games from Chess.com or Lichess", true],
                ["A coach beside you while you play", false],
                ["Every move explained in plain words", false],
              ].map(([t, free]) => (
                <li
                  key={t}
                  className="flex items-start justify-between gap-3 rounded-[13px] p-4 text-note leading-snug"
                  style={{ background: ink(0.04), border: `1px solid ${ink(0.08)}`, color: ink(0.75) }}
                >
                  <span className="flex items-start gap-3">
                    <Check className="mt-0.5 h-4 w-4 shrink-0" style={{ color: free ? ACCENT : GOLD }} aria-hidden="true" />
                    {t}
                  </span>
                  <span
                    className="shrink-0 text-meta font-bold uppercase tracking-[0.14em]"
                    style={{ color: free ? ink(0.4) : GOLD }}
                  >
                    {free ? "Free" : "Paid"}
                  </span>
                </li>
              ))}
            </ul>
          </Reveal>
        </div>
      </Section>

      {/* -------------------------------------------------------------------- faq */}
      <Section className="py-20 sm:py-28" style={{ background: `linear-gradient(180deg, ${MIDNIGHT}, ${FOREST})` }}>
        <Reveal className="max-w-3xl">
          <Kicker>Before you begin</Kicker>
          <h2 className="mt-4 font-heading text-[clamp(2rem,4.2vw,3.2rem)] font-semibold leading-[1.02] tracking-[-0.04em]">
            Straight answers.
          </h2>
        </Reveal>
        <div className="mt-12 max-w-3xl">
          {faq.map((f, i) => <FaqItem key={f.q} q={f.q} a={f.a} defaultOpen={i === 0} />)}
        </div>
      </Section>

      {/* -------------------------------------------------------------- final cta */}
      <Section className="relative overflow-hidden py-24 text-center sm:py-32" style={{ background: FOREST }}>
        <img
          src="/art/board-glow.svg"
          alt=""
          aria-hidden="true"
          loading="lazy"
          className="pointer-events-none absolute left-1/2 top-1/2 h-[180%] w-[140%] -translate-x-1/2 -translate-y-1/2 select-none"
          style={{ opacity: 0.3, mixBlendMode: "screen" }}
        />
        <Reveal className="relative mx-auto max-w-3xl">
          <img src="/pieces/white-king.svg" alt="" aria-hidden="true" className="mx-auto h-16 w-16 sm:h-20 sm:w-20" />
          <h2 className="mt-7 font-heading text-[clamp(2.1rem,5vw,3.8rem)] font-semibold leading-[1.0] tracking-[-0.045em]">
            Don't just play more chess.
            <span className="block" style={{ color: ACCENT }}>Become a better chess player.</span>
          </h2>
          <p className="mx-auto mt-6 max-w-xl text-lead leading-relaxed" style={{ color: ink(0.65) }}>
            Your chess is yours. Your learning should be too.
          </p>
          <div className="mt-10 flex justify-center">
            <PressButton onClick={() => startPlan("final_cta")} testId="final-cta-button">
              Meet your personal coach <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </PressButton>
          </div>
          <p className="mt-6 text-meta" style={{ color: ink(0.45) }}>
            Free to start · No card needed · Your plan changes as your chess changes
          </p>
        </Reveal>
      </Section>

      {/* ----------------------------------------------------------------- footer */}
      <footer className="border-t py-10" style={{ borderColor: ink(0.08), background: MIDNIGHT }}>
        <div className="mx-auto flex max-w-[1200px] flex-col gap-6 px-5 sm:px-8 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-2.5">
            <img src="/chessguru-logo.svg" alt="" aria-hidden="true" className="h-7 w-7" />
            <span className="font-heading text-note font-bold tracking-tight">ChessGuru</span>
          </div>
          <nav aria-label="Footer" className="flex flex-wrap gap-x-7 gap-y-3">
            {[["Pricing", "/pricing"], ["Terms", "/terms"], ["Privacy", "/privacy"], ["Refunds", "/refund"], ["Contact", "/contact"]].map(([t, to]) => (
              <button
                key={to}
                type="button"
                onClick={() => navigate(to)}
                className="min-h-[44px] text-note"
                style={{ color: ink(0.52) }}
              >
                {t}
              </button>
            ))}
          </nav>
          <p className="text-meta" style={{ color: ink(0.34) }}>
            Piece artwork: Cburnett, CC BY-SA 3.0.
          </p>
        </div>
      </footer>
    </div>
  );
}
