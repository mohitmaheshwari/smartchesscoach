import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Check, ChevronRight, LockKeyhole } from "lucide-react";
import { API } from "@/App";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { Capacitor } from "@capacitor/core";
import { Browser } from "@capacitor/browser";
import HeroBoard from "@/components/brand/HeroBoard";
import PressButton from "@/components/brand/PressButton";

/**
 * Landing, second pass.
 *
 * What the first one did wrong, and what changed here:
 *
 *  - It had NO imagery. The "product shot" was a fake UI built from divs, and
 *    public/ held four logos and nothing else. A page made only of type and
 *    CSS is the house style of generated design. This one leads with a real
 *    board carrying real piece artwork and a real position.
 *  - Blur-blob gradients and a faint grid overlay behind the hero: the two
 *    most recognisable AI-page tells. Both gone; the ground is solid.
 *  - The h1 was clamped up to 6.8rem. Confident product pages do not shout.
 *  - Buttons were flat pills. They are physical controls now (PressButton).
 *
 * Every auth handler below is copied verbatim from Landing.jsx so the
 * invite-only gate, the Google flow and the academy routing behave
 * identically. Presentation changed; nothing in the funnel did.
 */

const ease = [0.22, 1, 0.36, 1];
const scrollToId = (id) =>
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

const STEPS = [
  {
    piece: "white-pawn",
    kicker: "One",
    title: "It reads your games",
    body: "Connect Chess.com or Lichess. Every game you play is read move by move — what was available, what you chose, and what it cost.",
  },
  {
    piece: "white-knight",
    kicker: "Two",
    title: "It names the one habit",
    body: "Not a list of forty mistakes. The single thing costing you the most points right now, in words you can act on in your next game.",
  },
  {
    piece: "white-queen",
    kicker: "Three",
    title: "It checks whether it went away",
    body: "The habit is measured in your real games afterwards. When it stops happening, the coach moves on. That is the whole loop.",
  },
];

function Section({ id, children, className = "", style }) {
  return (
    <section id={id} className={`scroll-mt-20 ${className}`} style={style}>
      <div className="mx-auto w-full max-w-[1200px] px-5 sm:px-8">{children}</div>
    </section>
  );
}

function Reveal({ children, delay = 0, className = "" }) {
  const reduce = useReducedMotion();
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: 22 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.25 }}
      transition={{ duration: 0.6, delay, ease }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

export default function LandingV2() {
  const navigate = useNavigate();
  const [devMode, setDevMode] = useState(false);
  const [signupsOpen, setSignupsOpen] = useState(false);
  const [devLoading, setDevLoading] = useState(false);

  useEffect(() => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_VIEWED);
    fetch(`${API}/auth/status`).then((r) => r.json()).then((d) => setDevMode(d.dev_mode === true)).catch(() => {});
    fetch(`${API}/signup-status`).then((r) => r.json()).then((d) => setSignupsOpen(d.signups_open === true)).catch(() => {});
  }, []);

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

  return (
    <div className="experience-page experience-landing-page min-h-screen bg-[#071411] text-white">

      {/* ---------- header ---------- */}
      <header className="sticky top-0 z-50 border-b border-white/[0.07] bg-[#071411]/90 backdrop-blur-xl">
        <div className="mx-auto flex h-[70px] max-w-[1200px] items-center justify-between px-5 sm:px-8">
          <button
            type="button"
            onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
            className="flex min-h-[44px] items-center gap-2.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#7FB069]"
          >
            <img src="/chessguru-logo.svg" alt="" className="h-8 w-8" />
            <span className="font-heading text-body font-bold tracking-tight">ChessGuru</span>
          </button>

          <nav aria-label="Main navigation" className="hidden items-center gap-8 lg:flex">
            <button type="button" onClick={() => scrollToId("how")} className="min-h-[44px] text-note font-medium text-white/60 transition-colors hover:text-white">How it works</button>
            <button type="button" onClick={() => scrollToId("families")} className="min-h-[44px] text-note font-medium text-white/60 transition-colors hover:text-white">For parents</button>
            <button type="button" onClick={() => navigate("/pricing")} className="min-h-[44px] text-note font-medium text-white/60 transition-colors hover:text-white">Pricing</button>
          </nav>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => navigate(`/login?redirect_to=${encodeURIComponent("/home")}`)}
              data-testid="signin-link"
              className="hidden min-h-[44px] items-center px-2 text-note font-medium text-white/60 transition-colors hover:text-white sm:inline-flex"
            >
              Sign in
            </button>
            <PressButton size="md" onClick={() => startPlan("header")} testId="header-cta-button">
              Start free
            </PressButton>
          </div>
        </div>
      </header>

      {/* ---------- hero ---------- */}
      <Section className="pb-32 pt-14 sm:pt-20 lg:pb-36">
        <div className="grid grid-cols-1 items-center gap-16 lg:grid-cols-[1fr_1fr] lg:gap-20">
          <div>
            <motion.p
              initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.5, ease }}
              className="mb-6 inline-flex items-center gap-2 rounded-full border border-[#7EE7C2]/25 bg-[#7EE7C2]/[0.07] px-3.5 py-1.5 text-meta font-bold uppercase tracking-[0.16em] text-[#7EE7C2]"
            >
              <img src="/pieces/white-pawn.svg" alt="" aria-hidden="true" className="h-4 w-4" />
              For players rated 600–1500
            </motion.p>

            <motion.h1
              initial={{ opacity: 0, y: 22 }} animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.7, delay: 0.06, ease }}
              className="font-heading text-[clamp(2rem,5vw,3.6rem)] font-bold leading-[1.02] tracking-[-0.035em] text-[#F4EFE4]"
            >
              A coach who has actually
              <br className="hidden sm:block" /> read <span className="text-[#7FB069]">your games.</span>
            </motion.h1>

            <motion.p
              initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.65, delay: 0.14, ease }}
              className="mt-6 max-w-[520px] text-body leading-[1.65] text-white/65"
            >
              Not another puzzle app. ChessGuru reads every game you play, names
              the one habit costing you points, and tells you when it has stopped
              happening.
            </motion.p>

            <motion.div
              initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.6, delay: 0.22, ease }}
              className="mt-9 flex flex-col gap-3 sm:flex-row sm:items-center"
            >
              <PressButton onClick={() => startPlan("hero")} testId="hero-cta-button">
                Read my games free <ArrowRight className="h-[18px] w-[18px]" />
              </PressButton>
              <PressButton tone="quiet" onClick={() => scrollToId("how")} testId="learn-more-button">
                See how it works
              </PressButton>
            </motion.div>

            <motion.ul
              initial={{ opacity: 0 }} animate={{ opacity: 1 }}
              transition={{ delay: 0.4, duration: 0.7 }}
              className="mt-8 flex flex-wrap gap-x-6 gap-y-2.5 text-note text-white/45"
            >
              <li className="flex items-center gap-2"><Check className="h-4 w-4 text-[#7EE7C2]" /> Chess.com + Lichess</li>
              <li className="flex items-center gap-2"><Check className="h-4 w-4 text-[#7EE7C2]" /> Free to start</li>
              <li className="flex items-center gap-2"><LockKeyhole className="h-4 w-4 text-[#7EE7C2]" /> No card needed</li>
            </motion.ul>
          </div>

          <HeroBoard className="mx-auto w-full max-w-[520px]" />
        </div>
      </Section>

      {/* ---------- proof band ---------- */}
      <section className="border-y border-white/[0.07] bg-[#0A1B16] py-5">
        <div className="mx-auto flex max-w-[1200px] flex-wrap items-center justify-center gap-x-9 gap-y-3 px-5 text-meta font-bold uppercase tracking-[0.15em] text-white/40 sm:px-8">
          <span className="text-[#7FB069]">Not another analysis tool</span>
          <span aria-hidden="true" className="hidden h-1 w-1 rounded-full bg-white/20 sm:block" />
          <span>One personal focus</span>
          <span aria-hidden="true" className="hidden h-1 w-1 rounded-full bg-white/20 sm:block" />
          <span>Taught, not just shown</span>
          <span aria-hidden="true" className="hidden h-1 w-1 rounded-full bg-white/20 sm:block" />
          <span>Measured in future games</span>
        </div>
      </section>

      {/* ---------- how it works ---------- */}
      <Section id="how" className="py-24 sm:py-32">
        <Reveal>
          <p className="text-meta font-bold uppercase tracking-[0.2em] text-[#7FB069]">How it works</p>
          <h2 className="mt-4 max-w-[680px] font-heading text-[clamp(2rem,4vw,3.35rem)] font-bold leading-[1.06] tracking-[-0.035em] text-[#F4EFE4]">
            Three steps, and the third is the one nobody else does.
          </h2>
        </Reveal>

        <div className="mt-14 grid grid-cols-1 gap-5 md:grid-cols-3">
          {STEPS.map((step, i) => (
            <Reveal key={step.title} delay={i * 0.09}>
              <article
                className="flex h-full flex-col rounded-[18px] p-7"
                style={{
                  background: "rgb(255 255 255 / 0.035)",
                  border: "1px solid rgb(255 255 255 / 0.08)",
                  boxShadow: "inset 0 1px 0 rgb(255 255 255 / 0.06)",
                }}
              >
                <img src={`/pieces/${step.piece}.svg`} alt="" aria-hidden="true" className="h-14 w-14" style={{ filter: "drop-shadow(0 4px 8px rgb(0 0 0 / 0.5))" }} />
                <p className="mt-6 text-meta font-bold uppercase tracking-[0.18em] text-white/35">{step.kicker}</p>
                <h3 className="mt-2 font-heading text-lead font-bold tracking-[-0.02em] text-[#F4EFE4]">{step.title}</h3>
                <p className="mt-3 text-note leading-[1.65] text-white/55">{step.body}</p>
              </article>
            </Reveal>
          ))}
        </div>
      </Section>

      {/* ---------- the read ---------- */}
      <section className="bg-[#0A1B16] py-24 sm:py-32">
        <div className="mx-auto grid w-full max-w-[1200px] grid-cols-1 items-center gap-16 px-5 sm:px-8 lg:grid-cols-[1fr_1fr] lg:gap-20">
          <Reveal>
            <p className="text-meta font-bold uppercase tracking-[0.2em] text-[#7FB069]">What a read looks like</p>
            <h2 className="mt-4 font-heading text-[clamp(2rem,4vw,3.35rem)] font-bold leading-[1.06] tracking-[-0.035em] text-[#F4EFE4]">
              One moment, not forty.
            </h2>
            <p className="mt-6 max-w-[500px] text-body leading-[1.68] text-white/60">
              Most tools hand you a graph and a list of every inaccuracy. A coach
              finds the move the game turned on and explains what you were
              thinking when you played it.
            </p>
            <ul className="mt-8 space-y-4">
              {[
                "The position, with the move you actually played.",
                "Why it looked right at the time — not just that it was wrong.",
                "The habit underneath it, and whether it shows up in other games.",
              ].map((t) => (
                <li key={t} className="flex gap-3 text-body leading-[1.6] text-white/70">
                  <Check className="mt-0.5 h-5 w-5 shrink-0 text-[#7FB069]" /> {t}
                </li>
              ))}
            </ul>
            <div className="mt-9">
              <PressButton onClick={() => startPlan("read_section")}>
                Read my last game <ArrowRight className="h-[18px] w-[18px]" />
              </PressButton>
            </div>
          </Reveal>

          <Reveal delay={0.1}>
            <HeroBoard
              className="mx-auto w-full max-w-[480px]"
              fen="r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQ1RK1"
              from="c4"
              to="f7"
              moveLabel="Move 8"
              caption="You went for Bxf7+ here."
              line="It wins a pawn, and the king simply takes the bishop. The check was the attraction."
            />
          </Reveal>
        </div>
      </section>

      {/* ---------- families ---------- */}
      <Section id="families" className="py-24 text-[#071411] sm:py-32" style={{ background: "#DDE9DF" }}>
        <div className="grid grid-cols-1 items-start gap-14 lg:grid-cols-[1.1fr_.9fr]">
          <Reveal>
            <p className="text-meta font-bold uppercase tracking-[0.2em] text-[#28745D]">For parents and academies</p>
            <h2 className="mt-4 font-heading text-[clamp(2rem,4vw,3.35rem)] font-bold leading-[1.04] tracking-[-0.04em]">
              You can see whether the lessons are working.
            </h2>
            <p className="mt-6 max-w-[560px] text-body leading-[1.68] text-[#071411]/70">
              Every week, in plain English: what your child is getting better at,
              what still costs them games, and what they worked on. No jargon, and
              no rating chart pretending to be progress.
            </p>
            <div className="mt-9 flex flex-col gap-3 sm:flex-row">
              <PressButton onClick={() => startAcademy("families_parent")} testId="families-parent-cta">
                I am a parent
              </PressButton>
              <button
                type="button"
                onClick={() => startAcademy("families_coach")}
                data-testid="families-coach-cta"
                className="inline-flex min-h-[56px] items-center justify-center gap-2 rounded-[14px] border-2 border-[#071411]/15 px-7 text-body font-bold text-[#071411] transition-colors hover:border-[#071411]/35 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#28745D]"
              >
                I run an academy <ChevronRight className="h-[18px] w-[18px]" />
              </button>
            </div>
          </Reveal>

          <Reveal delay={0.1}>
            <div className="rounded-[18px] bg-white p-7" style={{ boxShadow: "0 24px 50px -24px rgb(7 20 17 / 0.3)" }}>
              <div className="flex items-center gap-3 border-b border-[#071411]/10 pb-4">
                <img src="/pieces/black-king.svg" alt="" aria-hidden="true" className="h-9 w-9" />
                <div>
                  <p className="text-meta font-bold uppercase tracking-[0.16em] text-[#28745D]">This week</p>
                  <p className="text-body font-bold">What changed</p>
                </div>
              </div>
              <dl className="mt-5 space-y-4 text-note">
                {[
                  ["Games read", "Every one they played"],
                  ["Working on", "Checking what a piece defends"],
                  ["Last week's habit", "No longer showing up"],
                ].map(([k, v]) => (
                  <div key={k} className="flex items-baseline justify-between gap-4">
                    <dt className="text-[#071411]/55">{k}</dt>
                    <dd className="text-right font-semibold">{v}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </Reveal>
        </div>
      </Section>

      {/* ---------- closing ---------- */}
      <Section className="py-24 text-center sm:py-32">
        <Reveal>
          <div className="mx-auto flex max-w-[160px] justify-center gap-1">
            {["white-pawn", "white-knight", "white-bishop", "white-rook", "white-queen"].map((p) => (
              <img key={p} src={`/pieces/${p}.svg`} alt="" aria-hidden="true" className="h-9 w-9 opacity-60" />
            ))}
          </div>
          <h2 className="mx-auto mt-8 max-w-[760px] font-heading text-[clamp(2rem,4vw,3.35rem)] font-bold leading-[1.05] tracking-[-0.04em] text-[#F4EFE4]">
            Your next game is the lesson.
          </h2>
          <p className="mx-auto mt-5 max-w-[520px] text-body leading-[1.68] text-white/60">
            Connect an account and the coach starts reading. You will have your
            first habit named before you play again.
          </p>
          <div className="mt-10 flex justify-center">
            <PressButton onClick={() => startPlan("footer")} testId="footer-cta-button">
              Start free <ArrowRight className="h-[18px] w-[18px]" />
            </PressButton>
          </div>

          {devMode && (
            <button
              type="button"
              onClick={handleDevLogin}
              disabled={devLoading}
              className="mt-8 min-h-[44px] text-note text-white/30 underline underline-offset-4 hover:text-white/60"
            >
              {devLoading ? "Signing in…" : "Dev login"}
            </button>
          )}
        </Reveal>
      </Section>

      <footer className="border-t border-white/[0.07] py-9">
        <div className="mx-auto flex max-w-[1200px] flex-col items-center justify-between gap-4 px-5 text-note text-white/35 sm:flex-row sm:px-8">
          <div className="flex items-center gap-2.5">
            <img src="/chessguru-logo.svg" alt="" className="h-6 w-6 opacity-70" />
            <span>ChessGuru</span>
          </div>
          <button type="button" onClick={() => navigate("/pricing")} className="min-h-[44px] hover:text-white/70">Pricing</button>
        </div>
      </footer>
    </div>
  );
}
