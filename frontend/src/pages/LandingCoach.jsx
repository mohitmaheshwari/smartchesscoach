import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Eye, GraduationCap, LineChart, Play, Swords } from "lucide-react";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import useLandingCta from "@/lib/landingCta";
import DemoMoment from "@/components/landing4/DemoMoment";
import {
  BoardPanel, LessonPanel, ProgressPanel, ReviewPanel,
} from "@/components/landing4/JourneyPanels";
import "@/styles/landing-coach.css";

/**
 * The public landing page: what somebody sees at / before they sign in.
 *
 * EVERY PROMISE ON THIS PAGE IS PROVED BY CODE. The table of claim -> file and
 * line lives in chessguru_tasks/LANDING/claims_table.md. Three things the
 * reference design asked for are deliberately NOT here:
 *
 *  - "how you think" -- no store was found that models that, as opposed to
 *    what a student played and where they go wrong.
 *  - a promised conversation with the coach -- it sits behind two switches
 *    (services/game_review_contracts.py coaching_conversation_enabled), and
 *    whether it is on for everyone on live was not checked.
 *  - anything that implies unlimited play -- the free plan gives one coaching
 *    game a day (subscription_service.py PLAN_LIMITS), so the FAQ says so.
 *
 * The look is cream, Fraunces, deep forest green, from the design Mohit chose.
 * All of it is scoped to .lc-page in styles/landing-coach.css, so the rest of
 * the app keeps its own dark look.
 *
 * No photograph from the reference design is used: their source and rights are
 * unknown. The two picture places hold a warm panel with our own pieces, and
 * chessguru_tasks/LANDING/photos_missing.md says what belongs there instead.
 */

const ease = [0.22, 1, 0.36, 1];

const scrollToId = (id) =>
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

function Reveal({ children, className = "", delay = 0 }) {
  const reduce = useReducedMotion();
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: 22 }}
      whileInView={reduce ? undefined : { opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-50px" }}
      transition={{ duration: 0.65, delay, ease }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

/* Where the design has a photograph we do not own. */
function PhotoSlot({ pieces, label, className = "" }) {
  return (
    <div role="img" aria-label={label}
         className={`lc-photo-slot flex items-center justify-center gap-5 overflow-hidden px-8 ${className}`}>
      {pieces.map((piece) => (
        <img key={piece} src={`/pieces/${piece}.svg`} alt="" aria-hidden="true" draggable="false"
             className="w-[34%] max-w-[190px] select-none"
             style={{ filter: "drop-shadow(0 16px 20px rgb(60 52 30 / 0.3))" }} />
      ))}
    </div>
  );
}

const TRUST = [
  { icon: Eye, title: "Built around your chess", line: "Your games, your level, your next step." },
  { icon: GraduationCap, title: "Evidence-led coaching", line: "The board settles the facts. The coach puts them in plain words." },
  { icon: LineChart, title: "Learning, not guessing", line: "Understand the idea, then practise it." },
];

const JOURNEY = [
  { Panel: ReviewPanel, title: "Watch with Coach", line: "Watch a game through with the coach and hear what they notice." },
  { Panel: LessonPanel, title: "Learn and develop", line: "Work on the idea behind your mistake, not a puzzle picked at random." },
  { Panel: BoardPanel, title: "Play a coaching game", line: "Play, and the coach watches how you handle the position." },
  { Panel: ProgressPanel, title: "Follow your progress", line: "See whether the thing you were working on has stopped happening." },
];

const AUDIENCE = [
  { title: "For the ambitious player", line: "You already know your rating. The coach tells you what is holding it there." },
  { title: "For the learning child", line: "Lessons in plain words, built from the games they actually played." },
  { title: "For the involved parent", line: "A report you can open from a link we send you, so you can see what your child is learning." },
];

const FAQ = [
  {
    q: "Is ChessGuru just another chess analysis tool?",
    a: "No. Analysis tells you the better move. The coach tells you why your move went wrong, teaches the idea behind it, and later checks whether it has stopped happening.",
  },
  {
    q: "How is the coaching personalised?",
    a: "It reads your own games. The board settles every chess fact first, and then the coach writes about those facts in plain words, so the words are about your game and not a general lesson.",
  },
  {
    q: "Can I learn new ideas, rather than just fix mistakes?",
    a: "Yes. There are openings and lessons to work through as well as the ones your own games point to.",
  },
  {
    q: "Does ChessGuru replace a human chess coach?",
    a: "No. A good human coach knows you as a person. ChessGuru is for the days in between, when nobody else is watching your games.",
  },
  {
    q: "Where can I see available plans and get started?",
    a: "You can start free today. On the free plan the coach reads some of your games each month, and you get a coaching game each day. Pro is not open yet, and you can ask us to tell you when it opens.",
  },
];

export default function LandingCoach() {
  const navigate = useNavigate();
  const { startPlan, startAcademy } = useLandingCta();
  const [openFaq, setOpenFaq] = useState(null);

  useEffect(() => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_VIEWED);
  }, []);

  return (
    <div className="lc-page min-h-screen">
      {/* ---------------------------------------------------------- nav --- */}
      <header className="sticky top-0 z-40"
              style={{ background: "rgb(247 245 239 / 0.92)", backdropFilter: "blur(8px)", borderBottom: "1px solid var(--lc-line)" }}>
        <nav className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3">
          <span className="flex items-center gap-2">
            <img src="/pieces/white-knight.svg" alt="" aria-hidden="true" className="lc-mark h-5 w-5" />
            <span className="lc-display text-lg font-semibold">ChessGuru</span>
          </span>
          <div className="hidden items-center gap-7 md:flex">
            {[["How it works", "how-it-works"], ["Experience the coach", "try-the-coach"],
              ["For parents", "for-parents"], ["FAQs", "faqs"]].map(([label, id]) => (
              <button key={id} type="button" onClick={() => scrollToId(id)}
                      className="lc-quiet">
                {label}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <button type="button" data-testid="signin-link"
                    onClick={() => navigate(`/login?redirect_to=${encodeURIComponent("/home")}`)}
                    className="lc-quiet whitespace-nowrap px-2 font-medium">
              Sign in
            </button>
            <button type="button" data-testid="nav-get-started"
                    onClick={() => startPlan("nav")} className="lc-btn lc-btn--primary">
              Get started
            </button>
          </div>
        </nav>
      </header>

      <main className="mx-auto max-w-6xl px-5">
        {/* ------------------------------------------------------ hero --- */}
        <Reveal className="pt-6">
          <section className="lc-card overflow-hidden" style={{ background: "var(--lc-card-soft)" }}>
            <div className="grid items-stretch lg:grid-cols-[1.02fr_0.98fr]">
              <div className="px-7 py-12 sm:px-11 sm:py-16">
                <p className="lc-eyebrow lc-eyebrow--rule">Your personal chess coach</p>
                <h1 className="lc-display lc-h1 mt-6">
                  A chess coach who knows <em>your game.</em>
                </h1>
                <p className="lc-lede mt-6 max-w-md text-body">
                  Not just the move you played. Where you go wrong, why it keeps
                  happening, and what to practise next. Your own games become
                  your lessons.
                </p>
                <div className="mt-9 flex flex-wrap gap-3">
                  <button type="button" data-testid="hero-meet-coach"
                          onClick={() => startPlan("hero")} className="lc-btn lc-btn--primary">
                    Meet your coach
                  </button>
                  <button type="button" data-testid="hero-try-moment"
                          onClick={() => scrollToId("try-the-coach")} className="lc-btn lc-btn--ghost">
                    <Play className="h-3.5 w-3.5" aria-hidden="true" /> Try a coaching moment
                  </button>
                </div>
              </div>
              <PhotoSlot pieces={["white-knight", "white-rook"]}
                         label="A knight and a rook"
                         className="min-h-[260px] rounded-none border-0 lg:min-h-full" />
            </div>
          </section>
        </Reveal>

        {/* ----------------------------------------------- trust strip --- */}
        <section className="grid gap-7 py-10 sm:grid-cols-3"
                 style={{ borderBottom: "1px solid var(--lc-line)" }}>
          {TRUST.map((item, i) => (
            <Reveal key={item.title} delay={i * 0.06}>
              <div className="flex gap-3">
                <span aria-hidden="true" className="grid h-9 w-9 shrink-0 place-items-center rounded-[7px]"
                      style={{ background: "var(--lc-card)", border: "1px solid var(--lc-line)" }}>
                  <item.icon className="h-4 w-4" style={{ color: "var(--lc-accent)" }} />
                </span>
                <span>
                  <span className="block text-note font-bold">{item.title}</span>
                  <span className="lc-lede block text-note">{item.line}</span>
                </span>
              </div>
            </Reveal>
          ))}
        </section>

        {/* ------------------------------------------- the difference --- */}
        <section id="how-it-works" style={{ scrollMarginTop: "80px" }} className="py-20 sm:py-24">
          <Reveal>
            <p className="lc-eyebrow">The difference</p>
            <div className="mt-5 gap-10 lg:flex lg:items-end lg:justify-between">
              <h2 className="lc-display lc-h2 max-w-2xl">
                Knowing the best move isn&rsquo;t the same as <em>knowing why.</em>
              </h2>
              <p className="lc-lede mt-5 max-w-sm text-note lg:mt-0">
                Most chess tools tell you what went wrong. A coach helps you
                understand what happened, what you need to learn, and how to
                make a better decision next time.
              </p>
            </div>
          </Reveal>

          <div className="mt-10 grid gap-5 md:grid-cols-2">
            {[
              {
                head: "Game analysis",
                soft: true,
                rows: [
                  ["That was a mistake.", "Here is the better move."],
                  ["Try more tactics.", "Move on to another puzzle."],
                ],
                foot: "Useful information. But not an education by itself.",
              },
              {
                head: "Coaching with ChessGuru",
                soft: false,
                rows: [
                  ["Here is why that move went wrong for you.", "Understand your decision, not only the mistake."],
                  ["Let's practise the skill behind it.", "Choose an activity that fits what you need."],
                ],
                foot: "A lesson and a next step, not just a verdict.",
              },
            ].map((card, i) => (
              <Reveal key={card.head} delay={i * 0.08}>
                <article className={`lc-card h-full p-6 ${card.soft ? "" : "lc-card--good"}`}
                         style={card.soft ? { background: "var(--lc-card-soft)" } : undefined}>
                  <h3 className="lc-display lc-h4 flex items-center gap-2.5 pb-4"
                      style={{ borderBottom: "1px solid var(--lc-line)" }}>
                    <img src="/pieces/white-knight.svg" alt="" aria-hidden="true"
                         className="lc-mark h-4 w-4" style={{ opacity: card.soft ? 0.45 : 1 }} />
                    {card.head}
                  </h3>
                  <ul className="mt-4 space-y-4">
                    {card.rows.map(([strong, soft]) => (
                      <li key={strong}>
                        <p className="text-note font-bold">{strong}</p>
                        <p className="lc-lede text-note">{soft}</p>
                      </li>
                    ))}
                  </ul>
                  <p className="lc-lede mt-6 text-meta">{card.foot}</p>
                </article>
              </Reveal>
            ))}
          </div>
        </section>
      </main>

      {/* ------------------------------------------- the demo, on green --- */}
      <section id="try-the-coach" className="lc-band" style={{ scrollMarginTop: "80px" }}>
        <div className="mx-auto grid max-w-6xl items-center gap-12 px-5 py-20 sm:py-24 lg:grid-cols-[0.85fr_1.15fr]">
          <Reveal>
            <p className="lc-eyebrow">A moment with your coach</p>
            <h2 className="lc-display lc-h2 mt-5">
              Don&rsquo;t just follow the arrow. <em>Think it through.</em>
            </h2>
            <p className="lc-lede mt-5 max-w-sm text-note">
              Try a short example of a coaching moment. Here is a real position,
              with a real threat. Your answer decides what the coach says next.
            </p>
            <p className="lc-eyebrow mt-7">&bull; Interactive sample &middot; real position</p>
          </Reveal>
          <Reveal delay={0.08}>
            <DemoMoment />
          </Reveal>
        </div>
      </section>

      <main className="mx-auto max-w-6xl px-5">
        {/* --------------------------------------------- the journey --- */}
        <section className="py-20 text-center sm:py-24">
          <Reveal>
            <p className="lc-eyebrow">Your learning journey</p>
            <h2 className="lc-display lc-h2 mx-auto mt-5 max-w-2xl">
              Better chess, <em>one step at a time.</em>
            </h2>
            <p className="lc-lede mx-auto mt-5 max-w-md text-note">
              From understanding your games to putting new ideas to work at the
              board.
            </p>
          </Reveal>
          <div className="mt-12 grid gap-5 text-left sm:grid-cols-2 lg:grid-cols-4">
            {JOURNEY.map((step, i) => (
              <Reveal key={step.title} delay={i * 0.06}>
                <article>
                  <step.Panel />
                  <h3 className="lc-display lc-h4 mt-4">{step.title}</h3>
                  <p className="lc-lede mt-1.5 text-note">{step.line}</p>
                </article>
              </Reveal>
            ))}
          </div>
          <Reveal>
            <p className="lc-lede mt-9 text-meta">
              Illustrative learning journey. What you do next depends on your own
              games and the lessons that fit them.
            </p>
          </Reveal>
        </section>

        {/* --------------------------------------- more than a rating --- */}
        <section id="for-parents" style={{ scrollMarginTop: "80px" }} className="pb-20 sm:pb-24">
          <Reveal>
            <div className="lc-card grid items-center gap-10 p-6 sm:p-9 lg:grid-cols-[0.85fr_1.15fr]">
              <PhotoSlot pieces={["white-king", "white-pawn"]} label="A king and a pawn"
                         className="min-h-[280px] lg:min-h-[360px]" />
              <div>
                <p className="lc-eyebrow">For players and parents</p>
                <h2 className="lc-display lc-h2 mt-5">
                  More than <em>a rating.</em>
                </h2>
                <p className="lc-lede mt-5 max-w-lg text-note">
                  A chess journey is about building lasting skills, not just
                  collecting wins. Give every game a purpose.
                </p>
                <ul className="mt-7 space-y-5">
                  {AUDIENCE.map((item) => (
                    <li key={item.title} className="flex gap-3">
                      <span aria-hidden="true" className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-[5px] text-meta"
                            style={{ background: "var(--lc-good-tick)", color: "var(--lc-green)" }}>{"\u2713"}</span>
                      <span>
                        <span className="block text-note font-bold">{item.title}</span>
                        <span className="lc-lede block max-w-lg text-note">{item.line}</span>
                      </span>
                    </li>
                  ))}
                </ul>
                <div className="mt-9 flex flex-wrap items-center gap-x-6 gap-y-3">
                  <button type="button" data-testid="audience-explore"
                          onClick={() => startPlan("audience")} className="lc-btn lc-btn--primary">
                    Explore ChessGuru
                  </button>
                  <button type="button" data-testid="academy-link"
                          onClick={() => startAcademy("families_parent")}
                          className="lc-link">
                    Running an academy, or coaching your own child?
                  </button>
                </div>
              </div>
            </div>
          </Reveal>
        </section>

        {/* --------------------------------------------------- faq --- */}
        <section id="faqs" style={{ scrollMarginTop: "80px" }} className="pb-20 sm:pb-24">
          <div className="grid gap-10 lg:grid-cols-[0.8fr_1.2fr]">
            <Reveal>
              <p className="lc-eyebrow">A few questions</p>
              <h2 className="lc-display lc-h2 mt-5">
                Before your <em>first move.</em>
              </h2>
              <p className="lc-lede mt-5 text-note">Get to know the ChessGuru approach.</p>
              <button type="button" data-testid="faq-pricing-link" onClick={() => navigate("/pricing")}
                      className="lc-link mt-7 inline-flex items-center gap-2">
                See what is open today <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </Reveal>
            <Reveal delay={0.08}>
              <div style={{ borderTop: "1px solid var(--lc-line)" }}>
                {FAQ.map((item, i) => (
                  <div key={item.q}>
                    <button type="button" data-testid={`faq-${i}`} aria-expanded={openFaq === i}
                            onClick={() => setOpenFaq(openFaq === i ? null : i)} className="lc-faq-row">
                      <span className="font-medium">{item.q}</span>
                      <span aria-hidden="true" className="lc-faq-sign">{openFaq === i ? "\u2212" : "+"}</span>
                    </button>
                    {openFaq === i && <p className="lc-faq-answer">{item.a}</p>}
                  </div>
                ))}
              </div>
            </Reveal>
          </div>
        </section>

        {/* -------------------------------------------- last call --- */}
        <section className="pb-20 sm:pb-24">
          <Reveal>
            <div className="lc-band overflow-hidden rounded-[14px]">
              <div className="grid items-center lg:grid-cols-[1.1fr_0.9fr]">
                <div className="px-7 py-14 sm:px-11">
                  <p className="lc-eyebrow">Make your next move count</p>
                  <h2 className="lc-display lc-h2 mt-5">
                    Become a more <em>thoughtful chess player.</em>
                  </h2>
                  <p className="lc-lede mt-5 max-w-sm text-note">
                    Your games are the starting point. Your learning journey
                    comes next.
                  </p>
                  <button type="button" data-testid="footer-meet-coach"
                          onClick={() => startPlan("last_call")} className="lc-btn lc-btn--primary mt-8">
                    Meet your coach
                  </button>
                </div>
                <div aria-hidden="true" className="hidden min-h-[260px] items-center justify-center gap-5 px-8 lg:flex">
                  {["white-bishop", "white-queen"].map((piece) => (
                    <img key={piece} src={`/pieces/${piece}.svg`} alt="" draggable="false"
                         className="w-[32%] max-w-[150px] select-none opacity-90"
                         style={{ filter: "drop-shadow(0 16px 22px rgb(0 0 0 / 0.45))" }} />
                  ))}
                </div>
              </div>
            </div>
          </Reveal>
        </section>
      </main>

      {/* ------------------------------------------------------ footer --- */}
      <footer style={{ borderTop: "1px solid var(--lc-line)" }}>
        <div className="lc-lede mx-auto flex max-w-6xl flex-col gap-4 px-5 py-8 text-meta sm:flex-row sm:items-center sm:justify-between">
          <span className="flex items-center gap-2">
            <img src="/pieces/white-knight.svg" alt="" aria-hidden="true" className="h-4 w-4"
                 />
            <span className="lc-display text-sm font-semibold" style={{ color: "var(--lc-ink)" }}>ChessGuru</span>
          </span>
          <span>Personal chess coaching, built around you.</span>
          <span className="flex flex-wrap gap-5">
            <button type="button" onClick={() => scrollToId("how-it-works")} className="lc-quiet text-meta">How it works</button>
            <button type="button" onClick={() => scrollToId("try-the-coach")} className="lc-quiet text-meta">Try the example</button>
            <button type="button" onClick={() => navigate("/pricing")} className="lc-quiet text-meta">Plans</button>
            <span className="inline-flex min-h-[44px] items-center">ChessGuru.ai</span>
          </span>
        </div>
      </footer>
    </div>
  );
}
