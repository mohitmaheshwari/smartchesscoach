import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import {
  ArrowRight, ChevronDown, Eye, GraduationCap, LineChart, Swords,
} from "lucide-react";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import useLandingCta from "@/lib/landingCta";
import DemoMoment from "@/components/landing4/DemoMoment";

/**
 * The public landing page: what somebody sees at / before they sign in.
 *
 * EVERY PROMISE ON THIS PAGE IS PROVED BY CODE. The table of claim -> file and
 * line lives in chessguru_tasks/LANDING/claims_table.md and was written against
 * this branch's head. Three things the design asked for are deliberately NOT
 * here, because they could not be proved:
 *
 *  - "how you think" -- no store was found that models that, as opposed to what
 *    a student played and where they go wrong.
 *  - a promised conversation with the coach -- it sits behind two switches
 *    (services/game_review_contracts.py coaching_conversation_enabled), and
 *    whether it is on for everyone on live was not checked.
 *  - anything that implies unlimited play -- the free plan gives one coaching
 *    game a day (subscription_service.py PLAN_LIMITS), so the FAQ says so.
 *
 * No photograph from the reference design is used: their source and rights are
 * unknown. The visuals here are our own piece SVGs from /public/pieces.
 */

const ease = [0.22, 1, 0.36, 1];
const ACCENT = "#7EE7C2";

const scrollToId = (id) =>
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

function Reveal({ children, className = "", delay = 0 }) {
  const reduce = useReducedMotion();
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: 26 }}
      whileInView={reduce ? undefined : { opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-60px" }}
      transition={{ duration: 0.7, delay, ease }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

/* A visual made from pieces we own, standing in for the design's photograph.
   Listed as a missing asset in the report so Mohit can put a real photo here. */
function PieceVisual({ pieces, className = "", label }) {
  const reduce = useReducedMotion();
  return (
    <div
      role="img"
      aria-label={label}
      className={`relative flex items-center justify-center gap-4 overflow-hidden rounded-[24px] px-8 ${className}`}
      style={{
        background:
          "radial-gradient(120% 90% at 50% 0%, rgb(126 231 194 / 0.16), rgb(7 20 17 / 0) 70%), linear-gradient(180deg, rgb(12 32 26), rgb(7 20 17))",
        border: "1px solid rgb(255 255 255 / 0.08)",
      }}
    >
      {pieces.map((piece, i) => (
        <motion.img
          key={piece}
          src={`/pieces/${piece}.svg`}
          alt=""
          aria-hidden="true"
          draggable="false"
          initial={reduce ? false : { opacity: 0, y: 22 }}
          whileInView={reduce ? undefined : { opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.7, delay: 0.1 + i * 0.12, ease }}
          className="w-[42%] max-w-[230px] select-none"
          style={{ filter: "drop-shadow(0 18px 24px rgb(0 0 0 / 0.55))" }}
        />
      ))}
    </div>
  );
}

const STRIPS = [
  { title: "Built around your chess", line: "Your games, your level, your next step." },
  { title: "Evidence-led coaching", line: "The board settles the facts. The coach puts them in plain words." },
  { title: "Learning, not guessing", line: "Understand the idea, then practise it." },
];

const JOURNEY = [
  { icon: Eye, title: "Watch with Coach", line: "Watch a game through with the coach and hear what they notice." },
  { icon: GraduationCap, title: "Learn and develop", line: "Work on the idea behind your mistake, not a puzzle picked at random." },
  { icon: Swords, title: "Play a coaching game", line: "Play, and the coach watches how you handle the position." },
  { icon: LineChart, title: "Follow your progress", line: "See whether the thing you were working on has stopped happening." },
];

const AUDIENCE = [
  { title: "For the ambitious player", line: "You already know your rating. The coach tells you what is holding it there." },
  { title: "For the learning child", line: "Lessons in plain words, built from the games they actually played." },
  { title: "For the involved parent", line: "A report you can open from a link we send you, so you can see what your child is learning." },
];

const FAQ = [
  {
    q: "Is ChessGuru just another analysis tool?",
    a: "No. Analysis tells you the better move. The coach tells you why your move went wrong, teaches the idea behind it, and later checks whether it has stopped happening.",
  },
  {
    q: "How is the coaching personal?",
    a: "It reads your own games. The board settles every chess fact first, and then the coach writes about those facts in plain words, so the words are about your game and not a general lesson.",
  },
  {
    q: "Can I learn new ideas, rather than only fix mistakes?",
    a: "Yes. There are openings and lessons to work through as well as the ones your own games point to.",
  },
  {
    q: "Does ChessGuru replace a human chess coach?",
    a: "No. A good human coach knows you as a person. ChessGuru is for the days in between, when nobody else is watching your games.",
  },
  {
    q: "What does it cost, and how do I start?",
    a: "You can start free today. On the free plan the coach reads some of your games each month, and you get a coaching game each day. Pro is not open yet, and you can ask us to tell you when it opens.",
  },
];

function FaqRow({ item, open, onToggle, index }) {
  return (
    <div className="border-b border-white/10">
      <button
        type="button"
        data-testid={`faq-${index}`}
        aria-expanded={open}
        onClick={onToggle}
        className="flex min-h-[56px] w-full items-center justify-between gap-4 py-5 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-[#7EE7C2]"
      >
        <span className="text-base font-semibold text-white sm:text-lg">{item.q}</span>
        <ChevronDown
          aria-hidden="true"
          className={`h-5 w-5 shrink-0 text-white/50 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>
      {open && (
        <p className="pb-5 pr-8 text-sm leading-relaxed text-white/65 sm:text-base">{item.a}</p>
      )}
    </div>
  );
}

export default function LandingCoach() {
  const navigate = useNavigate();
  const { startPlan, startAcademy } = useLandingCta();
  const [openFaq, setOpenFaq] = useState(null);

  useEffect(() => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_VIEWED);
  }, []);

  return (
    <div className="experience-page experience-landing-page min-h-screen bg-[#071411] text-white">
      {/* ---------------------------------------------------------- nav --- */}
      <header className="sticky top-0 z-40 border-b border-white/5 bg-[#071411]/85 backdrop-blur">
        <nav className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-4">
          <span className="text-base font-extrabold tracking-tight">ChessGuru</span>
          <div className="hidden items-center gap-7 md:flex">
            {[
              ["How it works", "how-it-works"],
              ["Try the coach", "try-the-coach"],
              ["For parents", "for-parents"],
              ["FAQs", "faqs"],
            ].map(([label, id]) => (
              <button
                key={id}
                type="button"
                onClick={() => scrollToId(id)}
                className="min-h-[44px] text-sm text-white/60 transition-colors hover:text-white"
              >
                {label}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="signin-link"
              onClick={() => navigate(`/login?redirect_to=${encodeURIComponent("/home")}`)}
              className="min-h-[44px] whitespace-nowrap px-2 text-sm font-medium text-white/80 transition-colors hover:text-white"
            >
              Sign in
            </button>
            <button
              type="button"
              data-testid="nav-get-started"
              onClick={() => startPlan("nav")}
              className="min-h-[44px] whitespace-nowrap rounded-full px-5 text-sm font-bold text-[#071411]"
              style={{ background: ACCENT }}
            >
              Get started
            </button>
          </div>
        </nav>
      </header>

      {/* -------------------------------------------------------- hero --- */}
      <section className="mx-auto max-w-6xl px-5 pb-16 pt-14 sm:pt-20">
        <div className="grid items-center gap-12 lg:grid-cols-[1.05fr_0.95fr]">
          <Reveal>
            <h1 className="text-4xl font-extrabold leading-[1.05] tracking-tight sm:text-5xl lg:text-6xl">
              A chess coach who knows{" "}
              <span style={{ color: ACCENT }}>your game</span>.
            </h1>
            <p className="mt-6 max-w-xl text-base leading-relaxed text-white/65 sm:text-lg">
              Not just the move you played. Where you go wrong, why it keeps
              happening, and what to practise next. Your own games become your
              lessons.
            </p>
            <div className="mt-9 flex flex-wrap gap-3">
              <button
                type="button"
                data-testid="hero-meet-coach"
                onClick={() => startPlan("hero")}
                className="inline-flex min-h-[52px] items-center gap-2 rounded-full px-7 text-base font-bold text-[#071411]"
                style={{ background: ACCENT }}
              >
                Meet your coach <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                data-testid="hero-try-moment"
                onClick={() => scrollToId("try-the-coach")}
                className="inline-flex min-h-[52px] items-center rounded-full border border-white/20 px-7 text-base font-semibold text-white/90 transition-colors hover:border-white/40"
              >
                Try a coaching moment
              </button>
            </div>
          </Reveal>
          <Reveal delay={0.1}>
            <PieceVisual
              pieces={["white-knight", "white-rook"]}
              label="A knight and a rook"
              className="h-[280px] sm:h-[360px]"
            />
          </Reveal>
        </div>
      </section>

      {/* ------------------------------------------------------ strips --- */}
      <section className="border-y border-white/5 bg-white/[0.02]">
        <div className="mx-auto grid max-w-6xl gap-8 px-5 py-12 sm:grid-cols-3">
          {STRIPS.map((strip, i) => (
            <Reveal key={strip.title} delay={i * 0.08}>
              <h2 className="text-sm font-bold uppercase tracking-[0.16em]" style={{ color: ACCENT }}>
                {strip.title}
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-white/60">{strip.line}</p>
            </Reveal>
          ))}
        </div>
      </section>

      {/* --------------------------------------------- knowing vs why --- */}
      <section id="how-it-works" style={{ scrollMarginTop: "88px" }} className="mx-auto max-w-6xl px-5 py-20 sm:py-24">
        <Reveal>
          <h2 className="max-w-3xl text-3xl font-extrabold leading-tight tracking-tight sm:text-4xl lg:text-5xl">
            Knowing the best move isn&rsquo;t the same as{" "}
            <span style={{ color: ACCENT }}>knowing why</span>.
          </h2>
        </Reveal>
        <div className="mt-12 grid gap-5 md:grid-cols-2">
          <Reveal>
            <article className="h-full rounded-[22px] border border-white/10 p-7">
              <h3 className="text-xs font-bold uppercase tracking-[0.18em] text-white/40">
                Game analysis
              </h3>
              <p className="mt-5 text-lg leading-snug text-white/75">
                &ldquo;That was a mistake. Here is the better move.&rdquo;
              </p>
              <p className="mt-4 text-lg leading-snug text-white/75">
                &ldquo;Try more tactics. On to the next puzzle.&rdquo;
              </p>
              <p className="mt-7 border-t border-white/10 pt-5 text-sm text-white/45">
                Useful information. But not an education by itself.
              </p>
            </article>
          </Reveal>
          <Reveal delay={0.1}>
            <article
              className="h-full rounded-[22px] p-7"
              style={{ background: "rgb(126 231 194 / 0.07)", border: `1px solid rgb(126 231 194 / 0.3)` }}
            >
              <h3 className="text-xs font-bold uppercase tracking-[0.18em]" style={{ color: ACCENT }}>
                Coaching with ChessGuru
              </h3>
              <p className="mt-5 text-lg font-medium leading-snug text-white">
                &ldquo;Here is why that move went wrong for you.&rdquo;
              </p>
              <p className="mt-4 text-lg font-medium leading-snug text-white">
                &ldquo;Let&rsquo;s practise the skill behind it.&rdquo;
              </p>
              <p className="mt-7 border-t border-white/10 pt-5 text-sm text-white/55">
                A lesson and a next step, not just a verdict.
              </p>
            </article>
          </Reveal>
        </div>
      </section>

      {/* -------------------------------------------------- the demo --- */}
      <section
        id="try-the-coach"
        className="border-y border-white/5 px-5 py-20 sm:py-24"
        style={{
          scrollMarginTop: "88px",
          background: "linear-gradient(180deg, rgb(8 26 21), rgb(7 20 17))",
        }}
      >
        <div className="mx-auto grid max-w-6xl items-center gap-12 lg:grid-cols-2">
          <Reveal>
            <h2 className="text-3xl font-extrabold leading-tight tracking-tight sm:text-4xl lg:text-5xl">
              Don&rsquo;t just follow the arrow.{" "}
              <span style={{ color: ACCENT }}>Think it through</span>.
            </h2>
            <p className="mt-6 max-w-md text-base leading-relaxed text-white/65">
              An engine hands you the answer. A coach asks you to find it. Here
              is a real position, with a real threat. Have a look before you
              pick.
            </p>
          </Reveal>
          <Reveal delay={0.1}>
            <DemoMoment />
          </Reveal>
        </div>
      </section>

      {/* ----------------------------------------------- the journey --- */}
      <section className="mx-auto max-w-6xl px-5 py-20 sm:py-24">
        <Reveal>
          <h2 className="max-w-3xl text-3xl font-extrabold leading-tight tracking-tight sm:text-4xl lg:text-5xl">
            Better chess, <span style={{ color: ACCENT }}>one step at a time</span>.
          </h2>
        </Reveal>
        <div className="mt-12 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {JOURNEY.map((step, i) => (
            <Reveal key={step.title} delay={i * 0.07}>
              <article className="h-full rounded-[20px] border border-white/10 bg-white/[0.02] p-6">
                <step.icon aria-hidden="true" className="h-6 w-6" style={{ color: ACCENT }} />
                <h3 className="mt-4 text-base font-bold text-white">{step.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-white/60">{step.line}</p>
              </article>
            </Reveal>
          ))}
        </div>
        <Reveal>
          <p className="mt-8 text-xs leading-relaxed text-white/35">
            What you do next depends on your own games and the lessons that fit
            them.
          </p>
        </Reveal>
      </section>

      {/* ---------------------------------------------- more than a rating --- */}
      <section id="for-parents" style={{ scrollMarginTop: "88px" }} className="border-t border-white/5 bg-white/[0.02]">
        <div className="mx-auto grid max-w-6xl items-center gap-12 px-5 py-20 sm:py-24 lg:grid-cols-[0.9fr_1.1fr]">
          <Reveal>
            <PieceVisual
              // A black king on a near-black panel cannot be seen. Both light.
              pieces={["white-king", "white-pawn"]}
              label="A king and a pawn"
              className="h-[260px] sm:h-[320px]"
            />
          </Reveal>
          <Reveal delay={0.1}>
            <h2 className="text-3xl font-extrabold leading-tight tracking-tight sm:text-4xl lg:text-5xl">
              More than <span style={{ color: ACCENT }}>a rating</span>.
            </h2>
            <ul className="mt-9 space-y-7">
              {AUDIENCE.map((item) => (
                <li key={item.title}>
                  <h3 className="text-base font-bold text-white">{item.title}</h3>
                  <p className="mt-1 max-w-lg text-sm leading-relaxed text-white/60">{item.line}</p>
                </li>
              ))}
            </ul>
            <div className="mt-10 flex flex-wrap items-center gap-x-6 gap-y-3">
              <button
                type="button"
                data-testid="audience-explore"
                onClick={() => startPlan("audience")}
                className="inline-flex min-h-[52px] items-center gap-2 rounded-full px-7 text-base font-bold text-[#071411]"
                style={{ background: ACCENT }}
              >
                Explore ChessGuru <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                data-testid="academy-link"
                onClick={() => startAcademy("families_parent")}
                className="min-h-[44px] text-sm font-semibold text-white/70 underline decoration-white/30 underline-offset-4 transition-colors hover:text-white"
              >
                Running an academy, or coaching your own child?
              </button>
            </div>
          </Reveal>
        </div>
      </section>

      {/* --------------------------------------------------------- faq --- */}
      <section id="faqs" style={{ scrollMarginTop: "88px" }} className="mx-auto max-w-3xl px-5 py-20 sm:py-24">
        <Reveal>
          <h2 className="text-3xl font-extrabold leading-tight tracking-tight sm:text-4xl">
            Before your <span style={{ color: ACCENT }}>first move</span>.
          </h2>
        </Reveal>
        <div className="mt-10">
          {FAQ.map((item, i) => (
            <FaqRow
              key={item.q}
              item={item}
              index={i}
              open={openFaq === i}
              onToggle={() => setOpenFaq(openFaq === i ? null : i)}
            />
          ))}
        </div>
        <Reveal>
          <button
            type="button"
            data-testid="faq-pricing-link"
            onClick={() => navigate("/pricing")}
            className="mt-8 inline-flex min-h-[44px] items-center gap-2 text-sm font-bold"
            style={{ color: ACCENT }}
          >
            See what is open today <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </Reveal>
      </section>

      {/* ---------------------------------------------------- last call --- */}
      <section className="border-t border-white/5 px-5 py-20 text-center sm:py-28">
        <Reveal>
          <h2 className="mx-auto max-w-2xl text-3xl font-extrabold leading-tight tracking-tight sm:text-4xl lg:text-5xl">
            Become a more{" "}
            <span style={{ color: ACCENT }}>thoughtful chess player</span>.
          </h2>
          <button
            type="button"
            data-testid="footer-meet-coach"
            onClick={() => startPlan("last_call")}
            className="mt-9 inline-flex min-h-[52px] items-center gap-2 rounded-full px-8 text-base font-bold text-[#071411]"
            style={{ background: ACCENT }}
          >
            Meet your coach <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </Reveal>
      </section>

      {/* ------------------------------------------------------ footer --- */}
      <footer className="border-t border-white/5 px-5 py-10">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 text-sm text-white/40 sm:flex-row sm:items-center sm:justify-between">
          <p>Personal chess coaching, built around you.</p>
          <div className="flex flex-wrap gap-6">
            <button type="button" onClick={() => scrollToId("how-it-works")} className="min-h-[44px] transition-colors hover:text-white/70">
              How it works
            </button>
            <button type="button" onClick={() => scrollToId("try-the-coach")} className="min-h-[44px] transition-colors hover:text-white/70">
              Try the coach
            </button>
            <button type="button" onClick={() => navigate("/pricing")} className="min-h-[44px] transition-colors hover:text-white/70">
              Plans
            </button>
            <span className="inline-flex min-h-[44px] items-center">ChessGuru.ai</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
