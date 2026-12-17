/**
 * AskYourCoach — the "Ask your coach" box on Home 1
 * (ASK_YOUR_COACH_HOME1_scope.md, signed by Mohit 17 Dec).
 *
 * The same coach as in Play with Coach (POST /coach/play/chat, services/
 * coach_chat.py), with no game on the board. Every answer has been through
 * the chat's verifiers before it arrives. When the answer names one of his
 * weaknesses, the server adds today's practice for it (`next_step`): naming a
 * weakness is not teaching it (Mohit, 17 Dec).
 *
 * Mounted in BOTH Home branches: coach-pages students never see the
 * conversation branch, which is how "Did it hold?" was lost (9G item 7).
 */
import { useCallback, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Loader2 } from "lucide-react";

import { API } from "@/App";

export const QUICK_ASKS = [
  "Why do I keep losing?",
  "What should I work on?",
  "Show me a game where it happened.",
];

function timeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch {
    return "";
  }
}

function goToPlan(event) {
  const today = document.getElementById("today");
  if (today) {
    event.preventDefault();
    today.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

export default function AskYourCoach({ className = "" }) {
  const [turns, setTurns] = useState([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);

  const ask = useCallback(
    async (question) => {
      const text = String(question || "").trim();
      if (!text || inFlight.current) return;
      inFlight.current = true;
      setBusy(true);
      setDraft("");
      const history = turns.flatMap((t) => [
        { role: "user", content: t.question },
        ...(t.answer ? [{ role: "coach", content: t.answer }] : []),
      ]);
      setTurns((prev) => [...prev, { question: text, answer: null }]);
      let reply = { answer: "Your coach could not answer just now. Try again in a moment.", failed: true };
      try {
        const res = await fetch(`${API}/coach/play/chat`, {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: text, history, surface: "home", tz: timeZone() }),
        });
        if (res.ok) {
          const body = await res.json();
          if (body?.response) {
            reply = { answer: body.response, link: body.link || null, step: body.next_step || null };
          }
        }
      } catch {
        /* the failed reply above */
      }
      setTurns((prev) => prev.map((t, i) => (i === prev.length - 1 ? { ...t, ...reply } : t)));
      inFlight.current = false;
      setBusy(false);
    },
    [turns]
  );

  return (
    <section data-testid="home-ask-coach" className={className}>
      <p className="text-meta font-medium uppercase tracking-[0.22em] text-primary">Ask your coach</p>

      {turns.length > 0 && (
        <div className="mt-4 space-y-5">
          {turns.map((t, i) => (
            <div key={i} data-testid="home-ask-turn">
              <p className="text-note text-muted-foreground">{t.question}</p>
              {t.answer === null ? (
                <p data-testid="home-ask-thinking" className="mt-1 inline-flex items-center gap-2 text-body text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Your coach is thinking…
                </p>
              ) : (
                <>
                  <p data-testid="home-ask-answer" className="mt-1 text-body leading-relaxed text-foreground">
                    {t.answer}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
                    {t.step && (
                      <Link
                        to={t.step.href}
                        onClick={t.step.kind === "plan" ? goToPlan : undefined}
                        data-testid="home-ask-step"
                        className="inline-flex items-center gap-1 text-note font-medium text-primary hover:underline"
                      >
                        {t.step.label}
                        <ArrowRight className="h-3.5 w-3.5" strokeWidth={2} />
                      </Link>
                    )}
                    {t.link && (
                      <Link
                        to={t.link}
                        data-testid="home-ask-game"
                        className="inline-flex items-center gap-1 text-note text-muted-foreground hover:underline"
                      >
                        See the game
                        <ArrowRight className="h-3.5 w-3.5" strokeWidth={2} />
                      </Link>
                    )}
                  </div>
                </>
              )}
            </div>
          ))}
        </div>
      )}

      {turns.length === 0 && (
        <div className="mt-3 flex flex-wrap gap-2">
          {QUICK_ASKS.map((q) => (
            <button
              key={q}
              type="button"
              disabled={busy}
              onClick={() => ask(q)}
              className="rounded-full border border-border/70 px-3 py-1.5 text-note text-foreground hover:border-primary/60 disabled:opacity-50"
            >
              {q}
            </button>
          ))}
        </div>
      )}

      <form
        className="mt-4 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          ask(draft);
        }}
      >
        <input
          data-testid="home-ask-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          maxLength={500}
          placeholder="Ask your coach anything"
          aria-label="Ask your coach"
          className="min-w-0 flex-1 rounded-lg border border-border/70 bg-background px-3 py-2 text-body text-foreground placeholder:text-muted-foreground focus:border-primary/70 focus:outline-none"
        />
        <button
          type="submit"
          disabled={busy || !draft.trim()}
          className="rounded-lg bg-primary px-4 py-2 text-note font-medium text-primary-foreground disabled:opacity-50"
        >
          Ask
        </button>
      </form>
    </section>
  );
}
