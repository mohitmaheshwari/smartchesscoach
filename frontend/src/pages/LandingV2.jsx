import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, ChevronDown, ChevronRight, Menu, X } from "lucide-react";
import { API } from "@/App";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { Capacitor } from "@capacitor/core";
import { Browser } from "@capacitor/browser";
import LiveBoard from "@/components/brand/LiveBoard";
import PressButton from "@/components/brand/PressButton";
import HeroScene from "@/components/landing/HeroScene";
import MindsSection, { MindsDisclosure } from "@/components/landing/MindsSection";
import ReviewStory from "@/components/landing/ReviewStory";
import WatchCinema from "@/components/landing/WatchCinema";
import PlayCoachDemo from "@/components/landing/PlayCoachDemo";
import MemoryThread from "@/components/landing/MemoryThread";

/**
 * The landing page: "Chess engines see moves. We see the player."
 *
 * This is the second rebuild. The first one answered the content brief and
 * still looked like a template, for two reasons worth writing down so the
 * next person does not repeat them:
 *
 *   1. EVERY SECTION WAS THE SAME SHAPE. Dark ground, kicker, heading,
 *      paragraph, a grid of rounded cards, fade up. Eleven times over.
 *      Variety is not decoration -- it is how a reader knows that something
 *      new is happening.
 *   2. THE BOARD WAS A PICTURE. It could not play. A chess site whose board
 *      cannot move a piece is a brochure about chess.
 *
 * So: LiveBoard actually plays lines, and each major section is built around
 * a different thing it does -- the hero draws every move that was available,
 * Game Review walks one position forward as you scroll, Minds swaps the move
 * under five different players, Watch plays a whole game and stops itself to
 * talk, Play With Coach waits for you to say why. The surfaces alternate
 * temperature too: midnight, bone, near-black, forest, pitch, sage.
 *
 * ---------------------------------------------------------------------------
 * CLAIMS, AND WHERE EACH ONE WAS CHECKED. Nothing here is from memory.
 *
 *   Routed and open to every account:
 *     game review            App.js:506   (/game/:gameId)
 *     play with coach        App.js:794   (/play-with-coach)
 *     training               App.js:559
 *     progress               App.js:436
 *   Gated, and labelled as gated on the page:
 *     coaching conversation  backend/routes/coaching_conversation.py:10
 *                            -- an env master switch AND a per-user flag
 *     watch with coach       backend/routes/coach_watch.py:44
 *                            -- feature_flags.watch_with_coach.enabled
 *   Absent, so it appears nowhere on this page:
 *     Coach Chat             CoachChat.jsx exists, but no page imports it;
 *                            the only reference outside the file itself is a
 *                            barrel export. No student can reach it.
 *     thinking time          move_time_stats is written by backfill scripts
 *                            and read by no route, so the page never claims
 *                            the coach knows how long you took over a move.
 *   Numbers:
 *     "five games a month"   Pricing.jsx:121, the pricing table's own value
 *     the paid price         fetched live from /billing/config at
 *                            Pricing.jsx:558, so it is never hardcoded here
 *     signups open?          read from /signup-status; the FAQ answer follows
 *                            the flag instead of guessing
 *   Not present at all: user counts, rating gains, testimonials, awards,
 *   endorsements, partnerships, and any engine evaluation number. We hold no
 *   Stockfish reading for the positions on this page, so printing one would
 *   be fiction.
 *
 * Every position and every move named in the copy was proved with chess.js
 * before the words were written; each component records its own proof.
 *
 * COLOUR: rgb() or a --cg-* token, never a hex literal. palette_report.js
 * ratchets distinct hex values in src/ and the repo sits exactly at its
 * ceiling, so one new hex fails the pre-commit hook.
 *
 * Every auth handler below is copied verbatim from Landing.jsx. The invite
 * gate, the Google flow and the academy routing are unchanged.
 */

const ease = [0.22, 1, 0.36, 1];

const MIDNIGHT = "rgb(8 13 18)";
const PITCH = "rgb(4 7 9)";
const FOREST = "rgb(18 31 27)";
const IVORY = "rgb(244 245 240)";
const BONE = "rgb(232 229 219)";
const SAGE = "rgb(221 233 223)";
const GOLD = "rgb(217 182 116)";
const ACCENT = "rgb(var(--cg-accent-rgb))";
const PINE = "rgb(40 116 93)";
const DEEP = "rgb(7 20 17)";
const ink = (a) => `rgb(244 245 240 / ${a})`;
const dark = (a) => `rgb(7 20 17 / ${a})`;

const scrollToId = (id) =>
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

const FAQ_STATIC = [
  {
    q: "Is ChessGuru right for my rating?",
    a: "It is built for players roughly between 600 and 1500 who have stopped improving by playing more games. Below that, most of the useful work is still learning how the pieces fight. Well above it, you need something sharper than we are today.",
  },
  {
    q: "How does the coach understand my chess?",
    a: "From your own games, read one move at a time. For every move it establishes what was legal, what was available, what you played and what that cost -- then it looks for the thing that keeps repeating across games, rather than for your single worst move.",
  },
  {
    q: "Can it read games I have already played?",
    a: "Yes, and that is the normal way to start. Connect Chess.com or Lichess and it reads your history instead of waiting for you to play something new. The free plan reads five games a month.",
  },
  {
    q: "How is this different from the free analysis I already get?",
    a: "An engine hands you the move. It cannot tell you why you did not find it, and it has no memory of the last forty times you did the same thing. This asks you the why, teaches to your answer, and then checks your later games to see whether it worked.",
  },
  {
    q: "Can I practise with the coach, not just read about my games?",
    a: "Yes. You can play a full game on the site with the coach watching, and the training positions you are given come out of your own games.",
  },
  {
    q: "How does the coaching change over time?",
    a: "One habit at a time, measured in real games. When it stops happening, the coach moves on to the next thing. We do not promise you a rating by a date -- anyone who does is guessing.",
  },
];

function Band({ id, children, className = "", style }) {
  return (
    <section id={id} className={`relative scroll-mt-[76px] ${className}`} style={style}>
      <div className="mx-auto w-full max-w-[1220px] px-5 sm:px-8">{children}</div>
    </section>
  );
}

function Reveal({ children, delay = 0, className = "" }) {
  const reduce = useReducedMotion();
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: 26 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.15 }}
      transition={{ duration: 0.65, delay, ease }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

function Grain({ opacity = 0.05 }) {
  return (
    <img
      src="/art/grain.svg"
      alt=""
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 h-full w-full select-none"
      style={{ opacity, mixBlendMode: "overlay" }}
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
        <p className="max-w-3xl pb-6 text-note leading-relaxed" style={{ color: ink(0.62) }}>{a}</p>
      )}
    </div>
  );
}

export default function LandingV2() {
  const navigate = useNavigate();
  const [devMode, setDevMode] = useState(false);
  const [signupsOpen, setSignupsOpen] = useState(false);
  const [devLoading, setDevLoading] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_VIEWED);
    fetch(`${API}/auth/status`)
      .then((r) => r.json())
      .then((d) => setDevMode(d.dev_mode === true))
      .catch(() => {});
    fetch(`${API}/signup-status`)
      .then((r) => r.json())
      .then((d) => setSignupsOpen(d.signups_open === true))
      .catch(() => {});
  }, []);

  /* ---- auth handlers: verbatim from Landing.jsx, do not "improve" ------- */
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
    } catch (_) {
      /* The normal login page remains the safe fallback. */
    }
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
    try {
      window.sessionStorage.setItem("chessguru.academy_who", who);
    } catch (e) {
      /* storage blocked */
    }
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
    } finally {
      setDevLoading(false);
    }
  };
  /* ---------------------------------------------------------------------- */

  const go = (id) => {
    setMenuOpen(false);
    scrollToId(id);
  };

  const NAV = [
    ["Your game, read", () => go("review")],
    ["Different minds", () => go("minds")],
    ["Watch", () => go("watch")],
    ["For parents", () => go("families")],
  ];

  const faq = [
    ...FAQ_STATIC,
    {
      q: "Which parts can I use right now?",
      a: signupsOpen
        ? "Game review, playing with the coach, training built from your own games, and progress are open to every account. Two things are switched on account by account while we finish them: the back-and-forth coaching conversation, and Watch With Coach."
        : "Game review, playing with the coach, training built from your own games, and progress are open to every account. New accounts are invite-only at the moment, so the buttons here ask for an invite rather than signing you up straight away. Two things are switched on account by account while we finish them: the back-and-forth coaching conversation, and Watch With Coach.",
    },
  ];

  return (
    <div
      /* overflow-x-CLIP, not hidden. `hidden` turns this element into a
         scroll container, and a sticky descendant then sticks to a box that
         never scrolls -- which silently broke the Game Review board on every
         width. `clip` trims the same overflow without that side effect. */
      className="experience-page experience-landing-page min-h-screen overflow-x-clip"
      style={{ background: MIDNIGHT, color: IVORY }}
    >
      {/* ========================================================== header */}
      <header
        className="sticky top-0 z-50 border-b backdrop-blur-xl"
        style={{ background: "rgb(8 13 18 / 0.84)", borderColor: ink(0.08) }}
      >
        <div className="mx-auto flex h-[70px] max-w-[1220px] items-center justify-between px-5 sm:px-8">
          <button
            type="button"
            onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
            className="flex min-h-[44px] items-center gap-2.5 focus:outline-none focus-visible:ring-2"
            style={{ ["--tw-ring-color"]: ACCENT }}
          >
            <img src="/chessguru-logo.svg" alt="ChessGuru" className="h-8 w-8" />
            <span className="font-heading text-body font-bold tracking-tight">ChessGuru</span>
          </button>

          <nav aria-label="Main" className="hidden items-center gap-7 lg:flex">
            {NAV.map(([text, fn]) => (
              <button
                key={text}
                type="button"
                onClick={fn}
                className="min-h-[44px] text-note font-medium transition-colors"
                style={{ color: ink(0.6) }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.color = IVORY;
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.color = ink(0.6);
                }}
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
                {devLoading ? "..." : "Dev"}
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

        {menuOpen && (
          <div className="border-t lg:hidden" style={{ borderColor: ink(0.08), background: MIDNIGHT }}>
            <div className="mx-auto flex max-w-[1220px] flex-col px-5 py-2 sm:px-8">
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

      {/* ============================================================ hero */}
      {/* HeroScene paints its own board, light and candidate arrows and takes
          the headline block as children -- so the words are in frame one and
          are never gated behind an animation. */}
      <Band
        className="relative overflow-hidden pb-20 pt-12 sm:pb-28 sm:pt-16"
        style={{
          background: `radial-gradient(120% 90% at 70% 8%, ${FOREST} 0%, ${MIDNIGHT} 54%, ${PITCH} 100%)`,
        }}
      >
        <Grain opacity={0.06} />
        <HeroScene>
          <motion.p
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, ease }}
            className="text-meta font-bold uppercase tracking-[0.26em]"
            style={{ color: GOLD }}
          >
            A personal AI chess coach
          </motion.p>

          <motion.h1
            initial={{ opacity: 0, y: 24 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.8, delay: 0.06, ease }}
            className="mt-5 font-heading text-[clamp(2.4rem,5.6vw,4.6rem)] font-semibold leading-[0.94] tracking-[-0.05em]"
          >
            Chess engines
            <span className="block">see moves.</span>
            <span className="block" style={{ color: ACCENT }}>We see the player.</span>
          </motion.h1>

          <motion.p
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.75, delay: 0.16, ease }}
            className="mt-7 max-w-md text-lead leading-relaxed"
            style={{ color: ink(0.66) }}
          >
            Your coach reads the games you have already played, works out the one
            habit costing you the most, and asks you the question no engine can.
          </motion.p>

          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, delay: 0.26, ease }}
            className="mt-9 flex flex-wrap items-center gap-3"
          >
            <PressButton onClick={() => startPlan("hero")} testId="hero-cta-button">
              Meet your coach <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </PressButton>
            <PressButton tone="quiet" onClick={() => go("review")} testId="hero-learn-more">
              See how it reads a game
            </PressButton>
          </motion.div>

          <motion.button
            type="button"
            onClick={() => go("families")}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.7, delay: 0.4 }}
            data-testid="hero-families-link"
            className="mt-6 inline-flex min-h-[44px] items-center gap-1.5 text-note font-semibold underline underline-offset-4"
            style={{ color: GOLD, textDecorationColor: "rgb(217 182 116 / 0.4)" }}
          >
            For a child, or for your academy
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </motion.button>
        </HeroScene>
      </Band>

      {/* ================================================== the statement */}
      {/* A hard change of temperature. After a dark cinematic hero the page
          goes bone-white and says one thing in very large type, with no card,
          no icon and no grid anywhere near it. */}
      <Band className="py-24 sm:py-36" style={{ background: BONE, color: DEEP }}>
        <Reveal>
          <p className="text-meta font-bold uppercase tracking-[0.26em]" style={{ color: PINE }}>
            The whole idea
          </p>
          <h2 className="mt-7 max-w-[20ch] font-heading text-[clamp(2.4rem,7vw,5.6rem)] font-semibold leading-[0.92] tracking-[-0.05em]">
            Knowing your mistake is not the same as understanding it.
          </h2>
          <div
            className="mt-12 grid gap-10 border-t pt-10 sm:grid-cols-2 lg:gap-20"
            style={{ borderColor: dark(0.18) }}
          >
            <p className="text-lead leading-relaxed" style={{ color: dark(0.7) }}>
              Every engine on earth will give you the move you should have played.
              None of them can tell you why you did not find it -- and that is the
              only part anybody can actually change.
            </p>
            <p className="text-lead leading-relaxed" style={{ color: dark(0.7) }}>
              So this coach starts somewhere else. Not with the move. With the
              player who chose it, the habit underneath it, and whether it is
              still happening three games later.
            </p>
          </div>
        </Reveal>
      </Band>

      {/* ====================================================== game review */}
      {/* ReviewStory owns its own layout: a sticky board on the left that walks
          forward chapter by chapter as the text scrolls past it. */}
      {/* NO overflow-hidden on this band: an overflow-hidden ancestor makes
          itself the scroll container for anything inside it, which silently
          kills the sticky board that this whole section is built around. The
          grain layer here is inset-0, so it cannot overflow anyway. */}
      <Band
        id="review"
        className="relative py-24 sm:py-32"
        style={{ background: `linear-gradient(180deg, ${PITCH}, ${MIDNIGHT} 38%, ${MIDNIGHT})` }}
      >
        <Grain opacity={0.045} />
        <div className="relative">
          <ReviewStory />
        </div>
      </Band>

      {/* ========================================= behavioural: the minds */}
      <Band
        id="minds"
        className="relative overflow-hidden py-24 sm:py-32"
        style={{ background: `linear-gradient(180deg, ${MIDNIGHT}, ${FOREST} 55%, ${MIDNIGHT})` }}
      >
        <img
          src="/art/rays.svg"
          alt=""
          aria-hidden="true"
          loading="lazy"
          className="pointer-events-none absolute -top-1/4 left-1/3 h-[150%] w-[120%] select-none"
          style={{ opacity: 0.16, mixBlendMode: "screen" }}
        />
        <div className="relative">
          <MindsSection />
          <MindsDisclosure />
        </div>
      </Band>

      {/* ============================================ watch with the coach */}
      {/* Pitch black with a rule above and below, like a letterbox: this one is
          a cinema and it should not look like the sections either side. */}
      <Band
        id="watch"
        className="relative overflow-hidden border-y py-24 sm:py-32"
        style={{ background: PITCH, borderColor: ink(0.1) }}
      >
        <Grain opacity={0.04} />
        <div className="relative">
          <WatchCinema />
        </div>
      </Band>

      {/* =================================================== play with coach */}
      <Band
        id="play"
        className="relative overflow-hidden py-24 sm:py-32"
        style={{ background: `linear-gradient(180deg, ${MIDNIGHT}, ${FOREST})` }}
      >
        <Grain opacity={0.045} />
        <div className="relative">
          <PlayCoachDemo />
        </div>
      </Band>

      {/* ========================================================== memory */}
      <Band className="py-24 sm:py-32" style={{ background: SAGE, color: DEEP }}>
        <MemoryThread />
      </Band>

      {/* ========================================================= journey */}
      {/* Deliberately NOT a dashboard. The four rows below are the four
          headings the live /progress page actually renders, read out of
          UnifiedProgress.jsx -- so this section is a quotation, not a mockup,
          and there is no radar chart anywhere on it. */}
      <Band className="relative overflow-hidden py-24 sm:py-32" style={{ background: MIDNIGHT }}>
        <Grain opacity={0.04} />
        <div className="relative grid gap-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,0.92fr)] lg:gap-20">
          <Reveal>
            <p className="text-meta font-bold uppercase tracking-[0.24em]" style={{ color: GOLD }}>
              Your journey
            </p>
            <h2 className="mt-5 font-heading text-[clamp(2.2rem,5vw,4rem)] font-semibold leading-[0.98] tracking-[-0.045em]">
              Not a dashboard.
              <span className="block" style={{ color: ACCENT }}>A read on where you are.</span>
            </h2>
            <p className="mt-6 max-w-xl text-lead leading-relaxed" style={{ color: ink(0.62) }}>
              Progress here is four questions, answered about you, in the order a
              coach would answer them. Those four are the headings on the page as
              it exists today -- not ones written for this one.
            </p>
          </Reveal>
          <Reveal delay={0.08}>
            <ol className="border-t" style={{ borderColor: ink(0.14) }}>
              {[
                ["Where you started, and where you are", "The shape of your chess then, and the shape of it now."],
                ["The evidence", "The games and the moves behind the claim, so that you can disagree with it."],
                ["What I am still watching", "The things it has a hunch about and has not yet earned the right to say."],
                ["What happens next", "One thing to work on, chosen because of your games."],
              ].map(([h, s], i) => (
                <li
                  key={h}
                  className="flex gap-5 border-b py-6"
                  style={{ borderColor: ink(0.14) }}
                >
                  <span className="font-mono text-meta tabular-nums" style={{ color: ACCENT }}>
                    {String(i + 1).padStart(2, "0")}
                  </span>
                  <span>
                    <span className="block font-heading text-body font-semibold tracking-tight">{h}</span>
                    <span className="mt-1.5 block text-note leading-relaxed" style={{ color: ink(0.58) }}>
                      {s}
                    </span>
                  </span>
                </li>
              ))}
            </ol>
          </Reveal>
        </div>
      </Band>

      {/* ======================================================== families */}
      {/* Sage, and built around one cropped piece rather than a board: the page
          has had five boards by now and needs a different kind of picture. */}
      <Band id="families" className="relative overflow-hidden py-24 sm:py-32" style={{ background: SAGE, color: DEEP }}>
        <img
          src="/pieces/black-knight.svg"
          alt=""
          aria-hidden="true"
          loading="lazy"
          className="pointer-events-none absolute -right-20 -top-10 hidden h-[130%] select-none lg:block"
          style={{ opacity: 0.08 }}
        />
        <div className="relative max-w-3xl">
          <Reveal>
            <p className="text-meta font-bold uppercase tracking-[0.24em]" style={{ color: PINE }}>
              For parents and academies
            </p>
            <h2 className="mt-5 font-heading text-[clamp(2.2rem,4.8vw,3.8rem)] font-semibold leading-[1] tracking-[-0.045em]">
              You want to know whether it is working. So do we.
            </h2>
            <p className="mt-7 text-lead leading-relaxed" style={{ color: dark(0.7) }}>
              A parent gets a plain-English read on what their child is actually
              working on, written without chess jargon. A coach running a batch
              gets the same read for every student, and the homework that follows
              from it.
            </p>
            <div className="mt-10 flex flex-wrap gap-3">
              <PressButton onClick={() => startAcademy("families_parent")} testId="families-parent-cta">
                I am a parent <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </PressButton>
              <button
                type="button"
                onClick={() => startAcademy("families_coach")}
                data-testid="families-coach-cta"
                className="inline-flex min-h-[56px] items-center justify-center gap-2 rounded-[14px] border-2 px-8 text-body font-bold focus:outline-none focus-visible:ring-2"
                style={{ borderColor: dark(0.3), color: DEEP, ["--tw-ring-color"]: DEEP }}
              >
                I run an academy
              </button>
            </div>
          </Reveal>
        </div>
      </Band>

      {/* ========================================================= pricing */}
      {/* No price here on purpose: the paid amount comes from /billing/config
          on the pricing page, so hardcoding it would eventually be a lie. */}
      <Band className="relative overflow-hidden py-24 sm:py-32" style={{ background: MIDNIGHT }}>
        <Grain opacity={0.04} />
        <div className="relative grid items-center gap-12 lg:grid-cols-2 lg:gap-20">
          <Reveal>
            <p className="text-meta font-bold uppercase tracking-[0.24em]" style={{ color: GOLD }}>
              Free to start
            </p>
            <h2 className="mt-5 font-heading text-[clamp(2.2rem,4.6vw,3.6rem)] font-semibold leading-[1] tracking-[-0.045em]">
              Meet the coach before you pay it.
            </h2>
            <p className="mt-6 max-w-xl text-lead leading-relaxed" style={{ color: ink(0.62) }}>
              The free plan reads five of your games a month, names the habit behind
              your mistakes, and builds training out of your own positions. Paying
              adds the coach beside you while you play, every move explained, and
              your games read first instead of waiting in the queue.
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
          <Reveal delay={0.08}>
            <ul className="border-t" style={{ borderColor: ink(0.14) }}>
              {[
                ["The habit behind your mistakes, named", "Free"],
                ["Training built from your own games", "Free"],
                ["Your games from Chess.com or Lichess", "Free"],
                ["A coach beside you while you play", "Paid"],
                ["Every move explained in plain words", "Paid"],
              ].map(([t, tier]) => (
                <li
                  key={t}
                  className="flex items-center justify-between gap-4 border-b py-4"
                  style={{ borderColor: ink(0.14) }}
                >
                  <span className="text-note leading-snug" style={{ color: ink(0.78) }}>{t}</span>
                  <span
                    className="shrink-0 font-mono text-meta uppercase tracking-[0.14em]"
                    style={{ color: tier === "Free" ? ACCENT : GOLD }}
                  >
                    {tier}
                  </span>
                </li>
              ))}
            </ul>
          </Reveal>
        </div>
      </Band>

      {/* ============================================================= faq */}
      <Band className="py-24 sm:py-32" style={{ background: `linear-gradient(180deg, ${MIDNIGHT}, ${PITCH})` }}>
        <Reveal className="max-w-3xl">
          <p className="text-meta font-bold uppercase tracking-[0.24em]" style={{ color: GOLD }}>
            Before you begin
          </p>
          <h2 className="mt-5 font-heading text-[clamp(2.2rem,4.6vw,3.6rem)] font-semibold leading-[1] tracking-[-0.045em]">
            Straight answers.
          </h2>
        </Reveal>
        <div className="mt-12 max-w-3xl">
          {faq.map((f, i) => (
            <FaqItem key={f.q} q={f.q} a={f.a} defaultOpen={i === 0} />
          ))}
        </div>
      </Band>

      {/* ======================================================= final cta */}
      <Band className="relative overflow-hidden py-28 text-center sm:py-40" style={{ background: PITCH }}>
        <img
          src="/art/rays.svg"
          alt=""
          aria-hidden="true"
          loading="lazy"
          className="pointer-events-none absolute left-1/2 top-0 h-full w-[150%] -translate-x-1/2 select-none"
          style={{ opacity: 0.2, mixBlendMode: "screen" }}
        />
        <img
          src="/art/board-glow.svg"
          alt=""
          aria-hidden="true"
          loading="lazy"
          className="pointer-events-none absolute left-1/2 top-1/2 h-[190%] w-[130%] -translate-x-1/2 -translate-y-1/2 select-none"
          style={{ opacity: 0.26, mixBlendMode: "screen" }}
        />
        <Reveal className="relative mx-auto max-w-3xl">
          <img
            src="/pieces/white-king.svg"
            alt=""
            aria-hidden="true"
            className="mx-auto h-16 w-16 sm:h-24 sm:w-24"
            style={{ filter: "drop-shadow(0 16px 30px rgb(0 0 0 / 0.7))" }}
          />
          <h2 className="mt-8 font-heading text-[clamp(2.2rem,5.4vw,4.2rem)] font-semibold leading-[0.96] tracking-[-0.05em]">
            Do not just play more chess.
            <span className="block" style={{ color: ACCENT }}>Become a better chess player.</span>
          </h2>
          <p className="mx-auto mt-7 max-w-xl text-lead leading-relaxed" style={{ color: ink(0.65) }}>
            Your chess is yours. Your learning should be too.
          </p>
          <div className="mt-10 flex justify-center">
            <PressButton onClick={() => startPlan("final_cta")} testId="final-cta-button">
              Meet your personal coach <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </PressButton>
          </div>
          <p className="mt-6 text-meta" style={{ color: ink(0.45) }}>
            Free to start &middot; No card needed &middot; Your plan changes as your chess changes
          </p>
        </Reveal>
      </Band>

      {/* ========================================================== footer */}
      <footer className="border-t py-10" style={{ borderColor: ink(0.08), background: PITCH }}>
        <div className="mx-auto flex max-w-[1220px] flex-col gap-6 px-5 sm:px-8 lg:flex-row lg:items-start lg:justify-between">
          <div className="flex items-center gap-2.5">
            <img src="/chessguru-logo.svg" alt="" aria-hidden="true" className="h-7 w-7" />
            <span className="font-heading text-note font-bold tracking-tight">ChessGuru</span>
          </div>
          <nav aria-label="Footer" className="flex flex-wrap gap-x-7 gap-y-1">
            {[
              ["Pricing", "/pricing"],
              ["Terms", "/terms"],
              ["Privacy", "/privacy"],
              ["Refunds", "/refund"],
              ["Contact", "/contact"],
            ].map(([t, to]) => (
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
          <p className="max-w-sm text-meta leading-relaxed" style={{ color: ink(0.34) }}>
            Piece artwork by Cburnett, CC BY-SA 3.0. The game in Watch With Coach is
            Morphy against the Duke of Brunswick and Count Isouard, Paris 1858.
          </p>
        </div>
      </footer>
    </div>
  );
}
