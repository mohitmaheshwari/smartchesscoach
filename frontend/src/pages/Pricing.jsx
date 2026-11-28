/**
 * Pricing page — Free vs Pro tiers + Razorpay checkout.
 *
 * Flow:
 *   1. User clicks "Subscribe to Pro"
 *   2. We POST /api/billing/create-order to mint a Razorpay order
 *   3. Open Razorpay's Checkout.js modal with the returned key + order
 *   4. On success, post back to /api/billing/verify-payment which
 *      validates the HMAC signature and flips the user's plan to Pro
 *
 * Razorpay's Checkout.js script is loaded dynamically the first time
 * the page mounts so unauthenticated visitors don't pay the load cost.
 */

import { useEffect, useState } from "react";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { useNavigate } from "react-router-dom";
import { Check, ChevronRight, Loader2 } from "lucide-react";
import { API } from "@/App";
import SinceTheyJoined from "@/components/pricing/SinceTheyJoined";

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

/**
 * Plain English, because this page sells to a parent or a club player, not
 * to us. "LLM commentary & deep narratives" and "Priority Stockfish
 * analysis queue" were engineering vocabulary on a sales page.
 */
const FREE_FEATURES = [
  "5 of your games read each month",
  "The habit behind your mistakes, named",
  "Training built from your own games",
  "Bring your games from Chess.com or Lichess",
];

const PRO_FEATURES = [
  "Everything in Free",
  "25 of your games read each month",
  "A coach beside you while you play",
  "Every move explained in plain words",
  "Your games read first, not in the queue",
  "New games read as soon as you finish them",
];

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
  const [state, setState] = useState("idle"); // idle | sending | done | error

  if (state === "done") {
    return (
      <div
        className="flex min-h-[48px] items-center justify-center rounded-lg border border-emerald-500/30 bg-emerald-500/[0.08] px-4 text-sm text-emerald-300"
        data-testid="notify-done"
      >
        You're on the list. We'll write once.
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
          if (state === "error") setState("idle");
        }}
        placeholder="you@example.com"
        className="min-h-[48px] w-full rounded-lg border border-white/10 bg-white/[0.03] px-3.5 text-sm text-white placeholder:text-gray-600 focus:border-amber-500/50 focus:outline-none"
      />
      <button
        type="submit"
        disabled={state === "sending"}
        data-testid="notify-submit"
        className="flex min-h-[48px] w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-amber-400 to-amber-500 px-5 text-sm font-semibold text-black shadow-lg shadow-amber-500/20 transition-all hover:from-amber-300 hover:to-amber-400 disabled:opacity-60"
      >
        {state === "sending" ? <Loader2 className="h-4 w-4 animate-spin" /> : "Tell me when Pro opens"}
      </button>
      {state === "error" && (
        <p className="text-[12.5px] text-red-400">
          That didn't go through. Check the address and try again.
        </p>
      )}
    </form>
  );
}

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
    <section className="mt-16" data-testid="pricing-faq">
      <h2 className="text-2xl font-semibold text-white sm:text-3xl">
        Questions people ask
      </h2>
      <dl className="mt-6 grid gap-x-10 gap-y-7 md:grid-cols-3">
        {QUESTIONS.map(([q, a]) => (
          <div key={q}>
            <dt className="text-[15px] font-semibold text-gray-100">{q}</dt>
            <dd className="mt-1.5 text-sm leading-relaxed text-gray-400">{a}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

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

  useEffect(() => { track(ANALYTICS_EVENTS.FUNNEL_PAYWALL_VIEWED); }, []);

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

  return (
    <div className="experience-page experience-pricing-page min-h-screen bg-[#06060B] text-gray-100">
      {/* Ambient glow */}
      <div className="absolute inset-0 pointer-events-none overflow-hidden">
        <div className="absolute top-1/4 left-1/4 w-[500px] h-[500px] rounded-full blur-[180px] bg-amber-500/[0.06]" />
        <div className="absolute bottom-1/4 right-1/4 w-[400px] h-[400px] rounded-full blur-[160px] bg-amber-600/[0.04]" />
      </div>

      <div className="relative max-w-5xl mx-auto px-6 py-16 md:py-24">
        <div className="text-center mb-14">
          <p className="text-[10.5px] uppercase tracking-[0.22em] text-amber-400/70 font-semibold mb-4">
            Pricing
          </p>
          <h1 className="text-4xl md:text-5xl font-heading font-bold tracking-tight text-white mb-4">
            Train smarter, not just harder.
          </h1>
          {/* Was an explanation of OUR billing-verification process, which is
              not the visitor's problem. The reason Pro is not on sale yet is
              still on the page -- once, quietly, under the cards. */}
          <p className="text-base text-gray-400 max-w-xl mx-auto">
            One coach who reads your games, names the habit costing you
            points, and changes the plan when your chess does.
          </p>
          {config?.test_mode && (
            <div className="inline-block mt-6 px-3 py-1.5 rounded-md bg-amber-500/[0.08] border border-amber-500/20 text-amber-300 text-[12px]">
              Test mode — use card 4111 1111 1111 1111 with any future
              expiry and any CVV. No real money moves.
            </div>
          )}
        </div>

        {/* items-stretch + flex cards: the Free card used to end early and
            leave ~200px of dead space beside Pro. */}
        <div className="grid md:grid-cols-2 gap-5 max-w-3xl mx-auto items-stretch">
          {/* Free */}
          <div className="flex flex-col rounded-2xl border border-white/10 bg-white/[0.02] p-7">
            <div className="text-xs uppercase tracking-wider text-gray-500 mb-2">Free</div>
            <div className="flex items-baseline gap-1 mb-1">
              <span className="text-4xl font-heading font-bold text-white">₹0</span>
              <span className="text-sm text-gray-500">/month</span>
            </div>
            <p className="text-sm text-gray-400 mb-6">
              For as long as you like. No card.
            </p>
            <ul className="space-y-2.5 mb-8">
              {FREE_FEATURES.map((f) => (
                <li key={f} className="flex items-start gap-2.5 text-[13.5px] text-gray-300">
                  <Check className="h-4 w-4 text-emerald-500/80 mt-0.5 flex-shrink-0" strokeWidth={2.4} />
                  <span>{f}</span>
                </li>
              ))}
            </ul>
            <button
              onClick={() => navigate(user ? "/home" : "/login")}
              data-testid="free-cta"
              className="mt-auto w-full min-h-[48px] px-5 text-sm text-gray-300 border border-white/10 rounded-lg hover:border-white/20 hover:text-white transition-all"
            >
              {user ? "Go to your dashboard" : "Start free"}
            </button>
          </div>

          {/* Pro */}
          <div className="flex flex-col rounded-2xl border border-amber-500/30 bg-gradient-to-b from-amber-500/[0.04] to-transparent p-7 relative">
            {/* Not "Recommended". Recommending something nobody can buy is
                the one thing a pricing page must never do. */}
            <div
              className="absolute top-4 right-4 px-2 py-0.5 rounded-md bg-amber-500/15 border border-amber-500/30 text-amber-300 text-[10px] uppercase tracking-wider font-semibold"
              data-testid="pro-badge"
            >
              {config?.enabled ? "Recommended" : "Opens soon"}
            </div>
            <div className="text-xs uppercase tracking-wider text-amber-400/70 mb-2">Pro</div>
            {/* The price goes in the price slot, always. It used to render
                the string "Subscriptions temporarily unavailable" here, at
                4xl bold -- an error message where the number belongs, and
                the most prominent thing on the page. The amount comes from
                /billing/config, so there is one source of truth and the
                page cannot drift from what checkout would charge. */}
            <div className="flex items-baseline gap-1 mb-1">
              <span className="text-4xl font-heading font-bold text-white" data-testid="pro-price">
                {config?.amount ? formatINR(config.amount) : "—"}
              </span>
              <span className="text-sm text-gray-500">/month</span>
            </div>
            <p className="text-sm text-gray-400 mb-6">
              {config?.enabled
                ? "Cancel whenever you like."
                : "Not on sale yet. Nothing to pay today."}
            </p>
            <ul className="space-y-2.5 mb-8">
              {PRO_FEATURES.map((f) => (
                <li key={f} className="flex items-start gap-2.5 text-[13.5px] text-gray-200">
                  <Check className="h-4 w-4 text-amber-400 mt-0.5 flex-shrink-0" strokeWidth={2.4} />
                  <span>{f}</span>
                </li>
              ))}
            </ul>

            <div className="mt-auto">
              {success ? (
                <div className="text-center text-emerald-400 text-sm py-3">
                  ✓ Payment received. Redirecting…
                </div>
              ) : isPro ? (
                <button
                  disabled
                  className="w-full min-h-[48px] px-5 text-sm font-semibold text-emerald-400 bg-emerald-500/[0.08] border border-emerald-500/30 rounded-lg cursor-default"
                >
                  You're already Pro
                </button>
              ) : config?.enabled ? (
                <button
                  onClick={handleSubscribe}
                  disabled={submitting}
                  data-testid="subscribe-button"
                  className="w-full min-h-[48px] px-5 text-sm font-semibold text-black rounded-lg bg-gradient-to-r from-amber-400 to-amber-500 hover:from-amber-300 hover:to-amber-400 transition-all shadow-lg shadow-amber-500/20 disabled:opacity-60 flex items-center justify-center gap-2"
                >
                  {submitting ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <>
                      Subscribe to Pro
                      <ChevronRight className="w-4 h-4" />
                    </>
                  )}
                </button>
              ) : (
                /* A disabled button that repeated the headline was a dead
                   end: the page's most-wanted action led nowhere. Now the
                   one thing a visitor can do here, they can do. */
                <NotifyMe />
              )}

              {error && (
                <div className="mt-3 text-[12.5px] text-red-400 bg-red-500/[0.08] border border-red-500/20 rounded-lg px-3 py-2">
                  {error}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* The reason, once, where it belongs: under the cards, in a normal
            voice, not as a tier's headline. */}
        {!config?.enabled && (
          <p
            className="mx-auto mt-5 max-w-3xl text-center text-[13px] leading-relaxed text-gray-500"
            data-testid="why-not-on-sale"
          >
            Why not yet: we are not taking money until cancelling, renewing
            and the progress we show you have each been checked end to end.
          </p>
        )}

        <SinceTheyJoined data={journeys} />

        <QuestionsPeopleAsk />

        <p className="mt-14 text-center text-[13px] text-gray-500">
          Payments are handled by Razorpay. We never see or store your card
          details.
        </p>

        {/* Policy links near the Subscribe button — Razorpay-required
            "easily accessible at checkout" surface. */}
        <p className="mt-3 text-center text-[13px] text-gray-500">
          By subscribing you agree to our{" "}
          <a href="/terms" className="underline hover:text-gray-200">Terms</a>,{" "}
          <a href="/privacy" className="underline hover:text-gray-200">Privacy Policy</a>, and{" "}
          <a href="/refund" className="underline hover:text-gray-200">Refund Policy</a>.
        </p>
      </div>
    </div>
  );
}
