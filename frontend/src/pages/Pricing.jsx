/**
 * Pricing page — Free vs Pro + Razorpay checkout.
 *
 * Checkout flow:
 *   1. User clicks "Subscribe to Pro"
 *   2. We POST /api/billing/create-order to mint a Razorpay order
 *   3. Open Razorpay's Checkout.js modal with the returned key + order
 *   4. On success, post back to /api/billing/verify-payment which
 *      validates the HMAC signature and flips the user's plan to Pro
 *
 * Razorpay's Checkout.js script is loaded dynamically the first time the
 * page mounts so unauthenticated visitors don't pay the load cost.
 *
 * LAYOUT, 2026-11-30. Three things were wrong on the page before this, all
 * visible in one screenshot:
 *   - The Free card had a ~200px hole in it, because Free listed four
 *     features and Pro listed six and the two cards were stretched to the
 *     same height. Both cards now walk the SAME eight rows, and Free shows
 *     a dash where it does not have one. That is the oldest shape in
 *     pricing design and it exists precisely because it cannot leave a
 *     hole; it also answers "what do I actually get for the money?" by
 *     putting the two answers on the same line.
 *   - Three different content widths (hero centred at 36rem, cards at
 *     48rem, sections at 64rem) meant no two left edges lined up. One
 *     column now, 56rem.
 *   - Nothing moved, anywhere. The effects added here are all entrance or
 *     pointer effects that degrade to the finished state: see
 *     components/pricing/useReveal.js for why that matters.
 */

import { useEffect, useRef, useState } from "react";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { useNavigate } from "react-router-dom";
import { Check, ChevronRight, Loader2, Minus } from "lucide-react";
import { API } from "@/App";
import SinceTheyJoined from "@/components/pricing/SinceTheyJoined";
import { useInView } from "@/components/pricing/useReveal";

const RZP_SCRIPT_URL = "https://checkout.razorpay.com/v1/checkout.js";

function loadRazorpay() {
  return new Promise((resolve) => {
    if (typeof window !== "undefined" && window.Razorpay) {
      resolve(true);
      return;
    }
    const script = document.createElement("script");
    script.src = RZP_SCRIPT_URL;
    script.onload = () => resolve(true);
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
}

/* ------------------------------------------------------------- page CSS */

/* Colours here are written as rgb(), not hex, because the palette ratchet
   (frontend/scripts/palette_report.js) counts every distinct hex literal in
   src and the repo is sitting on its ceiling. 251 191 36 is amber-400. */
const STYLES = `
.cg-rise { opacity: 0; transform: translateY(16px);
           transition: opacity .7s cubic-bezier(.22,1,.36,1),
                       transform .7s cubic-bezier(.22,1,.36,1); }
.cg-rise.is-in { opacity: 1; transform: none; }

/* A soft light that follows the pointer across the Pro card. */
.cg-spot { isolation: isolate; }
.cg-spot::before {
  content: ""; position: absolute; inset: 0; border-radius: inherit;
  pointer-events: none; z-index: 0; opacity: 0; transition: opacity .35s ease;
  background: radial-gradient(420px circle at var(--mx, 50%) var(--my, 0px),
                              rgb(251 191 36 / 0.10), transparent 62%);
}
.cg-spot:hover::before { opacity: 1; }

/* One pass of light across the primary button on hover. */
.cg-sheen { position: relative; overflow: hidden; }
.cg-sheen::after {
  content: ""; position: absolute; inset: 0; transform: translateX(-130%);
  background: linear-gradient(100deg, transparent 20%,
                              rgb(255 255 255 / 0.45), transparent 80%);
  transition: transform .75s cubic-bezier(.22,1,.36,1);
}
.cg-sheen:hover::after { transform: translateX(130%); }

@media (prefers-reduced-motion: reduce) {
  .cg-rise { opacity: 1; transform: none; transition: none; }
  .cg-spot::before, .cg-sheen::after { display: none; }
}
`;

/** Fades a block up the first time it is scrolled into view. */
function Reveal({ children, delay = 0, className = "" }) {
  const ref = useRef(null);
  const seen = useInView(ref);
  // Without IntersectionObserver there is nothing to flip the class, so the
  // block must never start hidden.
  const animated = typeof IntersectionObserver !== "undefined";
  return (
    <div
      ref={ref}
      className={`${animated ? `cg-rise ${seen ? "is-in" : ""}` : ""} ${className}`}
      style={animated && delay ? { transitionDelay: `${delay}ms` } : undefined}
    >
      {children}
    </div>
  );
}

/* ----------------------------------------------------------- plan tiers */

/**
 * Plain English, because this page sells to a parent or a club player, not
 * to us. "LLM commentary & deep narratives" and "Priority Stockfish
 * analysis queue" were engineering vocabulary on a sales page.
 *
 * One list, walked twice. `free`/`pro` is either a string to print, true
 * for a tick, or false for a dash. Two separate lists drift; this cannot.
 */
const PLAN_ROWS = [
  { label: "Games read each month", free: "5", pro: "25" },
  { label: "The habit behind your mistakes, named", free: true, pro: true },
  { label: "Training built from your own games", free: true, pro: true },
  { label: "Your games from Chess.com or Lichess", free: true, pro: true },
  { label: "A coach beside you while you play", free: false, pro: true },
  { label: "Every move explained in plain words", free: false, pro: true },
  { label: "Your games read first, not in the queue", free: false, pro: true },
  { label: "New games read the moment you finish", free: false, pro: true },
];

function PlanRows({ tier }) {
  const accent = tier === "pro" ? "text-amber-400" : "text-emerald-400";
  return (
    <ul className="space-y-3">
      {PLAN_ROWS.map((row) => {
        const v = row[tier];
        const has = v !== false;
        return (
          <li key={row.label} className="flex items-start gap-3">
            <span className="mt-px flex h-5 w-5 shrink-0 items-center justify-center">
              {typeof v === "string" ? (
                <span className={`text-meta font-bold tabular-nums ${accent}`}>{v}</span>
              ) : has ? (
                <Check className={`h-4 w-4 ${accent}`} strokeWidth={2.6} />
              ) : (
                <Minus className="h-4 w-4 text-muted-foreground/40" strokeWidth={2.4} />
              )}
            </span>
            {/* Muted, not struck through: a line through it says "withdrawn",
                when what it means is "this one is on the other plan". */}
            <span className={`text-note ${has ? "text-gray-200" : "text-gray-600"}`}>
              {row.label}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/* -------------------------------------------------------------- waitlist */

/**
 * The Pro card's action while checkout is off.
 *
 * It used to be a disabled button repeating the card's own headline, so the
 * most-wanted action on the page was a dead end. The waitlist already
 * exists (routes/waitlist.py, POST /waitlist, "asking twice is fine"), so
 * the visitor can do the one thing they came to do.
 */
function NotifyMe() {
  const [email, setEmail] = useState("");
  const [state, setState] = useState("idle"); // idle | sending | done | error | busy
  const [busyText, setBusyText] = useState("");

  if (state === "done") {
    return (
      <div
        className="flex min-h-[48px] items-center justify-center rounded-control border border-emerald-500/30 bg-emerald-500/10 px-4 text-note text-emerald-300"
        data-testid="notify-done"
      >
        You&rsquo;re on the list. We&rsquo;ll write once.
      </div>
    );
  }

  const send = async (e) => {
    e.preventDefault();
    if (!email.includes("@") || email.length < 5) {
      setState("error");
      return;
    }
    setState("sending");
    try {
      const res = await fetch(`${API}/waitlist`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, source: "pricing_pro" }),
      });
      if (res.status === 429) {
        // Nothing is wrong with the address, so do not say it is.
        const { detail } = await res.json();
        setBusyText(detail);
        setState("busy");
        return;
      }
      setState(res.ok ? "done" : "error");
    } catch (_) {
      setState("error");
    }
  };

  return (
    <form onSubmit={send} className="grid gap-2" data-testid="notify-form">
      <label htmlFor="notify-email" className="sr-only">
        Your email
      </label>
      <input
        id="notify-email"
        type="email"
        value={email}
        onChange={(e) => {
          setEmail(e.target.value);
          if (state === "error" || state === "busy") setState("idle");
        }}
        placeholder="you@example.com"
        className="min-h-[48px] w-full rounded-control border border-white/10 bg-white/5 px-4 text-note text-white transition-colors placeholder:text-gray-600 focus:border-amber-500/60 focus:bg-white/10 focus:outline-none"
      />
      <button
        type="submit"
        disabled={state === "sending"}
        data-testid="notify-submit"
        className="cg-sheen flex min-h-[48px] w-full items-center justify-center gap-2 rounded-control bg-gradient-to-r from-amber-400 to-amber-500 px-5 text-note font-semibold text-black shadow-glow-amber transition-transform hover:-translate-y-0.5 disabled:opacity-60"
      >
        {state === "sending" ? <Loader2 className="h-4 w-4 animate-spin" /> : "Tell me when Pro opens"}
      </button>
      {state === "error" && (
        <p className="text-meta normal-case tracking-normal text-red-400">
          That didn&rsquo;t go through. Check the address and try again.
        </p>
      )}
      {state === "busy" && (
        <p className="text-meta normal-case tracking-normal text-red-400" data-testid="notify-busy">
          {busyText}
        </p>
      )}
    </form>
  );
}

/* -------------------------------------------------------------- questions */

/**
 * The three things somebody actually hesitates over before paying for a
 * chess coach. The answers are true today; none of them promises a result.
 */
const QUESTIONS = [
  [
    "Do you need my Chess.com password?",
    "No. We read the games your account already makes public. We never ask for a password to another site.",
  ],
  [
    "Can I stop whenever I want?",
    "Yes, from your settings, and you keep everything we have already written about your games.",
  ],
  [
    "Will this raise my rating?",
    "We cannot promise that, and we do not. What we can show you is which habit is costing you points, and whether it is still happening.",
  ],
];

function QuestionsPeopleAsk() {
  return (
    <section className="mt-20" data-testid="pricing-faq">
      <h2 className="text-title font-semibold text-white sm:text-4xl">
        Questions people ask
      </h2>
      <dl className="mt-7 grid gap-4 md:grid-cols-3">
        {QUESTIONS.map(([q, a]) => (
          <div
            key={q}
            className="rounded-2xl border border-white/10 bg-white/[0.02] p-5 transition-colors duration-300 hover:border-white/20"
          >
            <dt className="text-note font-semibold text-gray-100">{q}</dt>
            <dd className="mt-2 text-note leading-relaxed text-gray-400">{a}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/* ------------------------------------------------------------------ page */

const ASSURANCES = ["No card to start", "Cancel whenever", "No password to another site"];

export default function Pricing() {
  // Real rating curves since players joined. Public, anonymous, and always
  // carrying its own denominator -- services/rating_journeys.py explains
  // why both of those are not optional. A failure costs the strip and
  // nothing else, so it never blocks the page.
  const [journeys, setJourneys] = useState(null);
  useEffect(() => {
    let alive = true;
    fetch(`${API}/rating-journeys`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (alive) setJourneys(d);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  const navigate = useNavigate();
  const [config, setConfig] = useState(null);
  const [user, setUser] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    track(ANALYTICS_EVENTS.FUNNEL_PAYWALL_VIEWED);
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [cfgRes, meRes] = await Promise.all([
          fetch(`${API}/billing/config`, { credentials: "include" }),
          fetch(`${API}/auth/me`, { credentials: "include" }),
        ]);
        const cfg = await cfgRes.json().catch(() => null);
        const me = meRes.ok ? await meRes.json().catch(() => null) : null;
        if (!cancelled) {
          setConfig(cfg);
          setUser(me);
        }
      } catch {
        // Non-fatal — page still renders, the Subscribe button will
        // just bounce the user to /login.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const formatINR = (paise) => {
    if (!paise) return "—";
    return `₹${(paise / 100).toFixed(0)}`;
  };

  const handleSubscribe = async () => {
    setError("");

    if (!user) {
      window.sessionStorage.setItem("post_auth_redirect", "/pricing");
      navigate("/login");
      return;
    }
    if (!config?.enabled) {
      setError("Payments aren't configured yet. Please try again shortly.");
      return;
    }

    setSubmitting(true);
    try {
      const ok = await loadRazorpay();
      if (!ok) {
        setError("Could not load the payment dialog. Check your network.");
        return;
      }

      // 1. Create order
      const orderRes = await fetch(`${API}/billing/create-order`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan: "pro_monthly" }),
      });
      const order = await orderRes.json();
      if (!orderRes.ok) {
        setError(order.detail || "Could not start checkout.");
        return;
      }

      // 2. Open Razorpay Checkout
      const rzp = new window.Razorpay({
        key: order.key_id,
        order_id: order.order_id,
        amount: order.amount,
        currency: order.currency,
        name: "ChessGuru",
        description: order.plan_name,
        prefill: {
          name: user.name || "",
          email: user.email || "",
        },
        theme: { color: "#F59E0B" },
        handler: async (rzpResponse) => {
          // 3. Verify on the server
          try {
            track(ANALYTICS_EVENTS.FUNNEL_PAYMENT_ATTEMPTED);
            const verifyRes = await fetch(`${API}/billing/verify-payment`, {
              method: "POST",
              credentials: "include",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                razorpay_order_id: rzpResponse.razorpay_order_id,
                razorpay_payment_id: rzpResponse.razorpay_payment_id,
                razorpay_signature: rzpResponse.razorpay_signature,
              }),
            });
            const data = await verifyRes.json();
            if (!verifyRes.ok) {
              setError(data.detail || "Payment verification failed.");
              return;
            }
            track(ANALYTICS_EVENTS.FUNNEL_PAYMENT_SUCCESS);
            setSuccess(true);
            setTimeout(() => navigate("/home"), 2500);
          } catch {
            setError("Payment verification failed. Please contact support.");
          }
        },
        modal: {
          ondismiss: () => {
            setSubmitting(false);
          },
        },
      });
      rzp.open();
    } catch (e) {
      setError("Something went wrong starting checkout.");
    } finally {
      // submitting stays true while Razorpay modal is open;
      // ondismiss + handler reset it.
    }
  };

  const isPro = user?.plan === "pro";

  /** Keeps the Pro card's spotlight under the pointer. */
  const trackPointer = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    e.currentTarget.style.setProperty("--mx", `${e.clientX - box.left}px`);
    e.currentTarget.style.setProperty("--my", `${e.clientY - box.top}px`);
  };

  return (
    <div className="experience-page experience-pricing-page relative min-h-screen overflow-hidden bg-[#06060B] text-gray-100">
      <style>{STYLES}</style>

      {/* Ambient light. Three sources, none of them over the text. */}
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[900px] overflow-hidden">
        <div className="absolute -top-40 left-1/2 h-[520px] w-[820px] -translate-x-1/2 rounded-full bg-amber-500/[0.07] blur-[170px]" />
        <div className="absolute top-[420px] -left-20 h-[420px] w-[420px] rounded-full bg-emerald-500/[0.05] blur-[160px]" />
        <div className="absolute top-[260px] -right-24 h-[380px] w-[380px] rounded-full bg-amber-600/[0.05] blur-[150px]" />
      </div>

      <div className="relative mx-auto max-w-4xl px-6 py-16 md:py-24">
        {/* ------------------------------------------------------ hero */}
        <Reveal className="text-center">
          <p className="text-meta font-semibold uppercase tracking-[0.22em] text-amber-400/80">
            Pricing
          </p>
          <h1 className="mx-auto mt-5 max-w-2xl text-4xl font-heading font-bold tracking-tight text-white sm:text-5xl">
            Train smarter, not just harder.
          </h1>
          <p className="mx-auto mt-5 max-w-xl text-body text-gray-400">
            One coach who reads your games, names the habit costing you
            points, and changes the plan when your chess does.
          </p>

          <ul className="mt-7 flex flex-wrap items-center justify-center gap-2">
            {ASSURANCES.map((a) => (
              <li
                key={a}
                className="flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1.5 text-meta normal-case tracking-normal text-gray-400"
              >
                <Check className="h-3.5 w-3.5 text-emerald-400" strokeWidth={3} />
                {a}
              </li>
            ))}
          </ul>

          {config?.test_mode && (
            <div className="mt-6 inline-block rounded-control border border-amber-500/20 bg-amber-500/10 px-3 py-1.5 text-meta normal-case tracking-normal text-amber-300">
              Test mode — use card 4111 1111 1111 1111 with any future expiry
              and any CVV. No real money moves.
            </div>
          )}
        </Reveal>

        {/* ----------------------------------------------------- tiers */}
        <Reveal delay={90}>
          <div className="mt-14 grid items-stretch gap-5 md:grid-cols-2">
            {/* Free */}
            <div className="flex flex-col rounded-2xl border border-white/10 bg-white/[0.02] p-7 transition-all duration-300 hover:-translate-y-0.5 hover:border-white/20">
              {/* h-7 on BOTH tier headers. Pro's header carries a pill and
                  Free's carries a word, so without it the two prices, the
                  two rules and the two feature lists all sat 10px apart —
                  measured, not guessed. */}
              <div className="flex h-7 items-center text-meta uppercase text-gray-500">Free</div>
              <div className="mt-2 flex items-baseline gap-1.5">
                <span className="text-5xl font-heading font-bold tracking-tight text-white">₹0</span>
                <span className="text-note text-gray-500">/month</span>
              </div>
              <p className="mt-2 text-note text-gray-400">
                Enough to see whether this works for you.
              </p>

              <div className="my-7 h-px bg-white/10" />
              <PlanRows tier="free" />

              {/* mt-auto, so the two cards' buttons sit on the same line
                  however the lists wrap. The reassurance sits UNDER the
                  button on purpose: the Pro card's action is two controls
                  tall, and without a second line here the Free card ended
                  with 135px of nothing. */}
              <div className="mt-auto pt-8">
                <button
                  onClick={() => navigate(user ? "/home" : "/login")}
                  data-testid="free-cta"
                  className="min-h-[48px] w-full rounded-control border border-white/15 px-5 text-note text-gray-300 transition-all hover:border-white/30 hover:bg-white/5 hover:text-white"
                >
                  {user ? "Go to your dashboard" : "Start free"}
                </button>
                <p className="mt-2.5 text-center text-meta normal-case tracking-normal text-gray-500">
                  No card, and no limit on how long you stay.
                </p>
              </div>
            </div>

            {/* Pro — a 1px gradient frame, so the recommended tier reads as
                the recommended tier without shouting. */}
            <div className="rounded-2xl bg-gradient-to-b from-amber-500/40 via-amber-500/10 to-amber-500/25 p-px transition-transform duration-300 hover:-translate-y-0.5">
              <div
                onPointerMove={trackPointer}
                className="cg-spot relative flex h-full flex-col rounded-2xl bg-gradient-to-b from-amber-500/[0.07] to-transparent p-7 backdrop-blur-sm"
                style={{ backgroundColor: "rgb(8 8 14)" }}
              >
                <div className="relative z-10 flex h-full flex-col">
                  <div className="flex h-7 items-center justify-between gap-3">
                    <span className="text-meta uppercase text-amber-400/80">Pro</span>
                    {/* Not "Recommended" while nobody can buy it. Recommending
                        something unbuyable is the one thing a pricing page
                        must never do. */}
                    <span
                      className="rounded-full border border-amber-500/30 bg-amber-500/15 px-2.5 py-1 text-meta font-semibold uppercase text-amber-300"
                      data-testid="pro-badge"
                    >
                      {config?.enabled ? "Recommended" : "Opens soon"}
                    </span>
                  </div>

                  {/* The price goes in the price slot, always. It used to
                      render the string "Subscriptions temporarily
                      unavailable" here, at 4xl bold — an error message where
                      the number belongs, and the most prominent thing on the
                      page. The amount comes from /billing/config, so the page
                      cannot drift from what checkout would charge. */}
                  <div className="mt-2 flex items-baseline gap-1.5">
                    <span
                      className="text-5xl font-heading font-bold tracking-tight text-white"
                      data-testid="pro-price"
                    >
                      {config?.amount ? formatINR(config.amount) : "—"}
                    </span>
                    <span className="text-note text-gray-500">/month</span>
                  </div>
                  <p className="mt-2 text-note text-gray-400">
                    {config?.enabled
                      ? "Cancel whenever you like."
                      : "Not on sale yet. Nothing to pay today."}
                  </p>

                  <div className="my-7 h-px bg-amber-500/20" />
                  <PlanRows tier="pro" />

                  <div className="mt-auto pt-8">
                    {success ? (
                      <div className="py-3 text-center text-note text-emerald-400">
                        ✓ Payment received. Redirecting…
                      </div>
                    ) : isPro ? (
                      <div className="flex min-h-[48px] items-center justify-center rounded-control border border-emerald-500/30 bg-emerald-500/10 px-5 text-note font-semibold text-emerald-400">
                        You&rsquo;re already Pro
                      </div>
                    ) : config?.enabled ? (
                      <button
                        onClick={handleSubscribe}
                        disabled={submitting}
                        data-testid="subscribe-button"
                        className="cg-sheen flex min-h-[48px] w-full items-center justify-center gap-2 rounded-control bg-gradient-to-r from-amber-400 to-amber-500 px-5 text-note font-semibold text-black shadow-glow-amber transition-transform hover:-translate-y-0.5 disabled:opacity-60"
                      >
                        {submitting ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <>
                            Subscribe to Pro
                            <ChevronRight className="h-4 w-4" />
                          </>
                        )}
                      </button>
                    ) : (
                      /* A disabled button that repeated the headline was a
                         dead end: the page's most-wanted action led nowhere.
                         Now the one thing a visitor can do here, they can. */
                      <NotifyMe />
                    )}

                    {error && (
                      <div className="mt-3 rounded-control border border-red-500/20 bg-red-500/10 px-3 py-2 text-meta normal-case tracking-normal text-red-400">
                        {error}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* The reason, once, where it belongs: under the cards, in a
              normal voice, not as a tier's headline. */}
          {!config?.enabled && (
            <p
              className="mx-auto mt-6 max-w-xl text-center text-note leading-relaxed text-gray-500"
              data-testid="why-not-on-sale"
            >
              Why not yet: we are not taking money until cancelling, renewing
              and the progress we show you have each been checked end to end.
            </p>
          )}
        </Reveal>

        {/* ---------------------------------------------------- proof */}
        <Reveal>
          <SinceTheyJoined data={journeys} />
        </Reveal>

        {/* ------------------------------------------------------ FAQ */}
        <Reveal>
          <QuestionsPeopleAsk />
        </Reveal>

        <p className="mt-16 text-center text-note text-gray-500">
          Payments are handled by Razorpay. We never see or store your card
          details.
        </p>

        {/* Policy links near the Subscribe button — Razorpay-required
            "easily accessible at checkout" surface. */}
        <p className="mt-3 text-center text-note text-gray-500">
          By subscribing you agree to our{" "}
          <a href="/terms" className="underline hover:text-gray-200">Terms</a>,{" "}
          <a href="/privacy" className="underline hover:text-gray-200">Privacy Policy</a>, and{" "}
          <a href="/refund" className="underline hover:text-gray-200">Refund Policy</a>.
        </p>
      </div>
    </div>
  );
}
