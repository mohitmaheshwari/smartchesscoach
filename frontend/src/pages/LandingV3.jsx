/* ChessGuru landing page, V3 — "The Modern Chess Academy".
 *
 * ────────────────────────────────────────────────────────────────────────
 * WHAT THIS PAGE CLAIMS, AND WHERE EACH CLAIM WAS CHECKED (2026-12-09)
 * ────────────────────────────────────────────────────────────────────────
 *  Game Review is live, with tabs "The game" / "Carry forward"
 *      -> src/pages/LabV2.jsx:1351-1352, routed at /game/:gameId in App.js:506
 *  Play With Coach is live             -> /play-with-coach in App.js
 *  Progress page exists                -> /progress in App.js:436
 *  Watch With Coach exists, gated      -> /watch in App.js:441
 *  Free tier is zero                   -> src/pages/Pricing.jsx:496 renders Rs 0
 *  Paid price is NOT printed here      -> Pricing.jsx:558 reads it from
 *                                         /billing/config at runtime, so any
 *                                         number hardcoded on this page would
 *                                         be able to go stale and lie.
 *  Invite-only signups                 -> /signup-status, same as Landing.jsx
 *
 *  DELIBERATELY ABSENT, because the code does not support them:
 *    - Coach Chat. components/coach-play/CoachChat.jsx exists but the only
 *      reference to it anywhere is the barrel re-export at
 *      components/coach-play/index.js:10. No page imports it. The brief lists
 *      it under product breadth; it is not in the index on this page.
 *    - Any engine evaluation number, any rating gain, any user count, any
 *      testimonial, any award, any named endorsement.
 *    - Thinking-time coaching: the data exists but reaches no reader.
 *
 * The auth handlers below are copied verbatim from pages/Landing.jsx and must
 * stay that way. Invite gating, the Capacitor native branch and the academy
 * who=parent|coach split are all live behaviour, not decoration.
 */
import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Capacitor } from "@capacitor/core";
import { Browser } from "@capacitor/browser";
import { API } from "@/App";
import { track, ANALYTICS_EVENTS } from "@/lib/analytics";
import { Band, Hold, MaskedLines, Mark, PieceSilhouette, Rise, Tag } from "@/components/landing3/v3shared";
import HeroV3 from "@/components/landing3/HeroV3";
import ReasonsExplorer from "@/components/landing3/ReasonsExplorer";
import ReviewStoryV3 from "@/components/landing3/ReviewStoryV3";
import WatchCinemaV3 from "@/components/landing3/WatchCinemaV3";
import { PlayLesson, BeyondPuzzles } from "@/components/landing3/CoachingLoop";
import { MistakesReturn, PlayerBehind, TwoStudents, JourneyV3, ProductIndex } from "@/components/landing3/EditorialSections";
import "@/styles/landing-v3.css";

const NAV = [
  ["Why ChessGuru", "why"],
  ["How it works", "review"],
  ["Explore coaching", "behaviour"],
  ["Pricing", "pricing"],
];

const FAQS = [
  ["How is this different from running my game through an engine?",
   "An engine tells you the move was bad and what the better move was. It cannot tell you why you did not play the better move, and that is the part that repeats. ChessGuru starts from your decision rather than from the evaluation."],
  ["What does “personalised coaching” actually mean here?",
   "It means the next thing you are asked to work on comes out of your own games, in the order that is costing you most, and it changes when your games change. It does not mean a longer list of puzzles."],
  ["What do you do with my old games?",
   "They are read. Every game you have already played on Chess.com or Lichess is material the coach can learn from, so you do not have to play anything new before it has something useful to say."],
  ["Can a website really change a habit?",
   "Only partly, and only slowly. What it can do is notice the same decision going wrong across many games, put the shape in front of you again later, and tell the difference between you finding it because you were asked and finding it on your own."],
  ["I already know my tactics. Is this for me?",
   "Probably yes, and for the reason you just gave. Knowing a pattern and spotting it in a live game under a clock are different skills; the gap between them is what this is built for."],
  ["What can I use today?",
   "Game Review, Play With Coach, practice positions taken from your own games, opening lessons and a Progress page. Watch With Coach and the written coaching conversation are switched on account by account and are not open to everyone yet."],
  ["What is still a preview?",
   "Anything on this page marked as one. We would rather under-claim here than have you sign up for something that is not there."],
];

export default function LandingV3() {
  const navigate = useNavigate();
  const [signupsOpen, setSignupsOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [openFaq, setOpenFaq] = useState(0);

  useEffect(() => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_VIEWED);
    fetch(`${API}/signup-status`).then((r) => r.json()).then((d) => setSignupsOpen(d.signups_open === true)).catch(() => {});
  }, []);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  /* ── verbatim from pages/Landing.jsx ── */
  const startPlan = async (source = "hero") => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_CTA_CLICKED, { source });
    if (!signupsOpen) { navigate(`/invite?from=${encodeURIComponent(source)}`); return; }
    window.sessionStorage.setItem("post_auth_redirect", "/welcome");
    const isNative = Capacitor.isNativePlatform();
    const startUrl = `${API}/auth/google/login?redirect_to=${encodeURIComponent("/welcome")}`;
    try {
      if (isNative) { await Browser.open({ url: `${startUrl}&platform=mobile&flow=redirect` }); return; }
      const response = await fetch(startUrl, { credentials: "include" });
      const data = await response.json();
      if (data.auth_url) { window.location.href = data.auth_url; return; }
    } catch (_) { /* The normal login page remains the safe fallback. */ }
    navigate(`/login?redirect_to=${encodeURIComponent("/welcome")}`);
  };

  const goTo = (id) => {
    setMenuOpen(false);
    const node = document.getElementById(id);
    if (node) node.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const structured = {
    "@context": "https://schema.org",
    "@graph": [
      { "@type": "WebSite", name: "ChessGuru", url: "https://chessguru.ai/" },
      {
        "@type": "FAQPage",
        mainEntity: FAQS.map(([question, answer]) => ({
          "@type": "Question", name: question,
          acceptedAnswer: { "@type": "Answer", text: answer },
        })),
      },
    ],
  };

  return (
    /* overflow-x-CLIP, never hidden. `hidden` makes this element a scroll
       container, and every position:sticky inside it then pins to a box that
       never scrolls -- which silently killed the Game Review board on the
       previous build, at every width including desktop. `clip` trims the same
       overflow without that side effect. */
    <div className="v3 experience-page experience-landing-page min-h-screen overflow-x-clip">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(structured) }} />

      {/* ══ §04 navigation ══ */}
      <nav
        className="fixed inset-x-0 top-0 z-50 transition-all"
        style={{
          height: 76,
          background: scrolled ? "rgb(246 243 236 / 0.86)" : "rgb(246 243 236 / 0)",
          backdropFilter: scrolled ? "saturate(150%) blur(14px)" : "none",
          WebkitBackdropFilter: scrolled ? "saturate(150%) blur(14px)" : "none",
          borderBottom: `1px solid ${scrolled ? "var(--v3-border)" : "rgb(216 211 201 / 0)"}`,
          transitionDuration: "var(--motion-normal)",
        }}
      >
        <Hold className="flex h-[76px] items-center justify-between">
          <button type="button" onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
                  className="flex min-h-[48px] items-center gap-2.5">
            <img src="/chessguru-logo.svg" alt="" aria-hidden="true" className="h-7 w-7" />
            <span className="v3-display v3-wordmark font-semibold" style={{ color: "var(--v3-ink)" }}>ChessGuru</span>
          </button>

          <div className="hidden items-center gap-8 lg:flex">
            {NAV.map(([label, id]) => (
              <button key={id} type="button" onClick={() => goTo(id)} className="v3-ui min-h-[44px] font-medium transition-colors"
                      style={{ color: "var(--v3-body)" }}>
                {label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2">
            <button type="button" onClick={() => startPlan("nav_signin")}
                    className="v3-ui hidden min-h-[48px] px-3 font-semibold sm:inline-flex sm:items-center"
                    style={{ color: "var(--v3-ink)" }}>
              Sign in
            </button>
            <button type="button" onClick={() => startPlan("nav")} data-testid="login-button"
                    className="v3-btn inline-flex v3-btn-primary hidden sm:inline-flex">
              Meet your coach
            </button>
            <button type="button" onClick={() => setMenuOpen((v) => !v)} aria-expanded={menuOpen}
                    aria-label={menuOpen ? "Close menu" : "Open menu"} data-testid="nav-menu"
                    className="v3-btn inline-flex v3-btn-ghost px-4 lg:hidden">
              {menuOpen ? "Close" : "Menu"}
            </button>
          </div>
        </Hold>

        {menuOpen && (
          <div className="lg:hidden" style={{ background: "var(--v3-ivory)", borderBottom: "1px solid var(--v3-border)" }}>
            <Hold className="py-4">
              {NAV.map(([label, id]) => (
                <button key={id} type="button" onClick={() => goTo(id)}
                        className="v3-lead block w-full border-b py-4 text-left"
                        style={{ color: "var(--v3-ink)", borderColor: "var(--v3-border)" }}>
                  {label}
                </button>
              ))}
              <button type="button" onClick={() => { setMenuOpen(false); startPlan("nav_mobile"); }}
                      className="v3-btn inline-flex v3-btn-primary mt-5 w-full">
                Meet your coach
              </button>
            </Hold>
          </div>
        )}
      </nav>

      {/* ══ the page ══ */}
      <main>
        <HeroV3 onPrimary={() => startPlan("hero")} onSecondary={() => goTo("behaviour")} />
        <MistakesReturn />
        <ReasonsExplorer />
        <PlayerBehind />
        <ReviewStoryV3 />
        <WatchCinemaV3 />
        <PlayLesson />
        <BeyondPuzzles />
        <TwoStudents />
        <JourneyV3 />
        <ProductIndex />

        {/* ══ §16 pricing and trust ══ */}
        <Band tone="ivory" id="pricing" className="py-20 sm:py-28 lg:py-32">
          <Hold>
            <div className="lg:grid lg:grid-cols-[minmax(0,40%)_minmax(0,1fr)] lg:gap-20">
              <div>
                <Mark>Pricing</Mark>
                <MaskedLines className="v3-section-h mt-6" style={{ color: "var(--v3-ink)" }}
                             lines={["Start free.", "Stay if it helps."]} />
                <p className="v3-text v3-measure mt-6" style={{ color: "var(--v3-body)" }}>
                  There is no trial countdown and no card needed to begin. The
                  current paid price is shown on the pricing page, where it is
                  read live from billing — we do not print it here, because a
                  number copied onto a marketing page is a number that can go
                  out of date without anyone noticing.
                </p>
                <div className="mt-8 flex flex-col gap-3 sm:flex-row">
                  <button type="button" onClick={() => startPlan("pricing")} className="v3-btn inline-flex v3-btn-primary">
                    Meet your coach
                  </button>
                  <button type="button" onClick={() => navigate("/pricing")} className="v3-btn inline-flex v3-btn-ghost">
                    See the plans
                  </button>
                </div>
                <p className="v3-cap mt-5" style={{ color: "var(--v3-muted)" }}>
                  {signupsOpen
                    ? "Sign up with Google. Your games stay yours."
                    : "Signups are invite-only right now, so the buttons here ask for an invite."}
                </p>
              </div>

              <div className="mt-14 lg:mt-0">
                <h3 className="v3-mark" style={{ color: "var(--v3-muted)" }}>Questions people actually ask</h3>
                <dl className="mt-5">
                  {FAQS.map(([q, a], i) => {
                    const open = openFaq === i;
                    return (
                      <div key={q} className="v3-rule">
                        <dt>
                          <button type="button" aria-expanded={open} data-testid={`faq-${i}`}
                                  onClick={() => setOpenFaq(open ? -1 : i)}
                                  className="flex w-full items-start justify-between gap-6 py-5 text-left">
                            <span className="v3-lead font-medium" style={{ color: "var(--v3-ink)" }}>{q}</span>
                            <span aria-hidden="true" className="v3-lead mt-0.5 shrink-0"
                                  style={{ color: "var(--v3-cobalt)" }}>{open ? "–" : "+"}</span>
                          </button>
                        </dt>
                        {open && (
                          <dd className="v3-text v3-measure pb-6" style={{ color: "var(--v3-body)" }}>{a}</dd>
                        )}
                      </div>
                    );
                  })}
                </dl>
              </div>
            </div>
          </Hold>
        </Band>

        {/* ══ §17 closing invitation ══ */}
        <Band tone="cobalt" id="start" className="relative overflow-hidden py-24 sm:py-32 lg:py-40">
          {/* board pattern, architectural light, cast shadow */}
          <span aria-hidden="true" className="pointer-events-none absolute inset-0 opacity-[0.07]"
                style={{
                  backgroundImage:
                    "repeating-conic-gradient(rgb(246 243 236) 0% 25%, rgb(38 60 219 / 0) 0% 50%)",
                  backgroundSize: "132px 132px",
                  maskImage: "radial-gradient(76% 70% at 50% 40%, rgb(0 0 0) 20%, rgb(0 0 0 / 0) 78%)",
                  WebkitMaskImage: "radial-gradient(76% 70% at 50% 40%, rgb(0 0 0) 20%, rgb(0 0 0 / 0) 78%)",
                }} />
          <span aria-hidden="true" className="pointer-events-none absolute inset-0"
                style={{ background: "radial-gradient(72% 60% at 70% 6%, rgb(255 255 255 / 0.2), rgb(38 60 219 / 0) 62%)" }} />

          <Hold className="relative">
            <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,330px)] lg:items-center lg:gap-16">
              <div>
                <MaskedLines className="v3-major" style={{ color: "var(--v3-ivory)" }}
                             lines={["Your next move matters."]} />
                <MaskedLines className="v3-major italic" delay={0.1} style={{ color: "rgb(217 226 255)" }}
                             lines={["The way you choose it", "matters more."]} />
                <p className="v3-lead v3-measure mt-8" style={{ color: "rgb(246 243 236 / 0.86)" }}>
                  Understand your game. Develop better habits. Become the chess
                  player you want to be.
                </p>
                <button type="button" onClick={() => startPlan("final_cta")} data-testid="final-cta"
                        className="v3-btn inline-flex v3-btn-ivory mt-9">
                  Meet your personal coach
                </button>
                <p className="v3-cap mt-5" style={{ color: "rgb(246 243 236 / 0.7)" }}>
                  Free to start. No card. Nothing on this page is a promise about your rating.
                </p>
              </div>

              <div className="relative mt-16 lg:mt-0">
                <span aria-hidden="true" className="absolute inset-x-6 bottom-6 h-14 rounded-[50%]"
                      style={{ background: "rgb(8 14 60 / 0.6)", filter: "blur(30px)" }} />
                <PieceSilhouette piece="white-knight" tone="ivory"
                                 className="relative mx-auto w-[220px] sm:w-[280px] lg:w-full" />
              </div>
            </div>
          </Hold>
        </Band>
      </main>

      {/* ══ footer ══ */}
      <footer style={{ background: "var(--v3-navy)" }} className="v3-dark py-12">
        <Hold>
          <div className="sm:flex sm:items-start sm:justify-between sm:gap-10">
            <div>
              <div className="flex items-center gap-2.5">
                <img src="/chessguru-logo.svg" alt="" aria-hidden="true" className="h-6 w-6" />
                <span className="v3-display v3-wordmark-sm font-semibold" style={{ color: "var(--v3-navy-text)" }}>ChessGuru</span>
              </div>
              <p className="v3-cap v3-measure-tight mt-4" style={{ color: "var(--v3-navy-muted)" }}>
                A personal chess coach that reads your games and works on the
                decisions behind them.
              </p>
            </div>
            <div className="mt-8 flex flex-wrap gap-x-8 gap-y-3 sm:mt-0">
              {[["Pricing", "/pricing"], ["Sign in", "/login"]].map(([label, href]) => (
                <button key={href} type="button" onClick={() => navigate(href)} className="v3-ui min-h-[44px]"
                        style={{ color: "var(--v3-navy-muted)" }}>
                  {label}
                </button>
              ))}
            </div>
          </div>
          <div className="v3-rule mt-10 pt-6" style={{ borderTopColor: "var(--v3-navy-border)" }}>
            <div className="flex flex-wrap items-center gap-3">
              <Tag kind="illustration" />
              <p className="v3-cap v3-measure" style={{ color: "var(--v3-navy-muted)" }}>
                Every board on this page is a real, legal position played through the
                product's own board component. Coaching text shown beside them is
                written to demonstrate how the coaching differs, not generated live,
                and anything not open to everyone today is labelled where it appears.
              </p>
            </div>
          </div>
        </Hold>
      </footer>
    </div>
  );
}
