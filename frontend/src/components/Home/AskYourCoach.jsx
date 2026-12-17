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
 *
 * "Explain one of my moves" (scope point 5): the move question Home 2's talk
 * picks for him, through Home 2's own talk and its checked replies
 * (GET/POST /home-2/move-talk, open to every student; Home 2's page stays
 * gated). The free chat cannot check a past move, so it never answers one.
 * The button shows only on a day the talk has a move to ask about.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Loader2 } from "lucide-react";

import { API } from "@/App";
import HomeConversation from "@/components/Home/conversation/HomeConversation";

export const QUICK_ASKS = [
  "Why do I keep losing?",
  "What should I work on?",
  "Show me a game where it happened.",
];
export const EXPLAIN_MOVE = "Explain one of my moves";
const NO_MOVE_TODAY = "There's no move of yours I want to ask about today. Ask me anything.";

async function moveTalk(peek) {
  const params = new URLSearchParams({ tz: timeZone() });
  if (peek) params.set("peek", "1");
  const res = await fetch(`${API}/home-2/move-talk?${params}`, { credentials: "include" });
  if (!res.ok) throw new Error(String(res.status));
  return (await res.json())?.conversation || null;
}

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
  // null: not asked; "offer": there is a move to ask about; else the talk
  const [move, setMove] = useState(null);

  useEffect(() => {
    let live = true;
    moveTalk(true)
      .then((talk) => { if (live && talk) setMove((m) => m || "offer"); })
      .catch(() => undefined);
    return () => { live = false; };
  }, []);

  const endMoveTalk = useCallback(() => {
    setMove((m) => (m?.talk ? { ...m, ended: true } : m));
  }, []);

  const openMoveTalk = useCallback(async () => {
    setMove("loading");
    try {
      const talk = await moveTalk(false);
      setMove(talk ? { talk } : { none: true });
    } catch {
      setMove({ failed: true });
    }
  }, []);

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
            reply = { answer: body.response, link: body.link || null, linkLabel: body.link_label || null,
                      step: body.next_step || null };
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

      {move === "loading" && (
        <p data-testid="home-ask-thinking" className="mt-4 inline-flex items-center gap-2 text-body text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          Your coach is thinking…
        </p>
      )}
      {move?.talk && (
        <div data-testid="home-ask-move" className="mt-4">
          <HomeConversation talk={move.talk} answerPath="/home-2/move-talk/answer" surface="home_chat"
            onDone={endMoveTalk} />
          {/* One box to type in at a time (coordinator, 17 Dec): the talk has
              its own "say it in your own words" while it is open. */}
          {!move.ended && (
            <button
              type="button"
              data-testid="home-ask-something-else"
              onClick={endMoveTalk}
              className="mt-3 text-note text-muted-foreground hover:underline"
            >
              Ask something else
            </button>
          )}
        </div>
      )}
      {(move?.none || move?.failed) && (
        <p data-testid="home-ask-move-none" className="mt-4 text-body text-foreground">
          {move.none ? NO_MOVE_TODAY : "Your coach could not answer just now. Try again in a moment."}
        </p>
      )}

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
                        {t.linkLabel || "See the game"}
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

      {/* The ready questions show before the first question; the move to
          explain stays offered after a question too, so he can ask first
          and explain his move next without leaving Home. */}
      {(move === "offer" || (turns.length === 0 && move === null)) && (
        <div className="mt-3 flex flex-wrap gap-2">
          {move === "offer" && (
            <button
              type="button"
              data-testid="home-ask-explain-move"
              disabled={busy}
              onClick={openMoveTalk}
              className="rounded-full border border-primary/60 px-3 py-1.5 text-note text-foreground hover:border-primary disabled:opacity-50"
            >
              {EXPLAIN_MOVE}
            </button>
          )}
          {turns.length === 0 && QUICK_ASKS.map((q) => (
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

      {!(move?.talk && !move.ended) && (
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
      )}
    </section>
  );
}
