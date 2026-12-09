import React, { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen } from "lucide-react";
import { API } from "@/App";

const TONE = {
  found: "border-emerald-500/40 bg-emerald-500/10",
  sound: "border-sky-500/40 bg-sky-500/10",
  missed: "border-amber-500/40 bg-amber-500/10",
};

/** The coach's words while the student practises an opening from a position.
 *
 * Renders nothing in any other game: the first answer for a session says
 * whether it is an opening practice, and a "no" is never asked again.
 * `silent` keeps the note of what the student did without talking (a game
 * the student chose to play without the coach).
 */
export default function OpeningPracticeCard({ sessionId, currentFen, gameOver, silent = false }) {
  const [card, setCard] = useState(null);
  const notAPractice = useRef(null);
  const latest = useRef(0);

  const ask = useCallback(async (hint = false) => {
    if (!sessionId || notAPractice.current === sessionId) return;
    const mine = ++latest.current;
    try {
      const response = await fetch(`${API}/coach/play/opening-practice/card`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ session_id: sessionId, ...(hint ? { hint: true } : {}) }),
      });
      if (!response.ok) return;
      const data = await response.json();
      if (!data?.card) notAPractice.current = sessionId;
      // A slow answer about an earlier move must not replace a newer one.
      if (mine === latest.current) setCard(data?.card || null);
    } catch {
      /* the game carries on without it */
    }
  }, [sessionId]);

  useEffect(() => {
    ask();
  }, [ask, currentFen]);

  useEffect(() => {
    setCard(null);
  }, [sessionId]);

  if (!card || silent || gameOver) return null;
  const { title, ask: question, can_hint: canHint, hint, verdict, note } = card;
  if (!question && !hint && !verdict && !note) return null;

  return (
    <div
      className={`pwc-hold-aside mx-3 mt-2 shrink-0 rounded-lg border px-3.5 py-2.5 ${
        TONE[verdict?.kind] || "border-border bg-muted/50"
      }`}
      data-testid="opening-practice-card"
      aria-live="polite"
    >
      <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-muted-foreground">
        <BookOpen className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        {title}
      </p>
      {[question, hint, verdict?.text, note].filter(Boolean).map((line) => (
        <p key={line} className="text-sm leading-relaxed text-foreground">{line}</p>
      ))}
      {canHint && (
        <button
          type="button"
          className="mt-1 min-h-[32px] text-sm font-medium text-foreground underline underline-offset-4"
          onClick={() => ask(true)}
          data-testid="opening-practice-hint"
        >
          Give me a hint
        </button>
      )}
    </div>
  );
}
