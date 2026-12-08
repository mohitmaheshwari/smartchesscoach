/**
 * The card shown while a Watch game is being prepared.
 *
 * Mohit 2026-12-08: "when i click watch with coach button on the site, it does not
 * really do anything ... It should show progress or ETA". The old card said
 * "usually ready in a few minutes" whatever was happening, even when the worker
 * was switched off. This one shows the real step, a time left from past builds,
 * and says plainly when nobody is building games right now.
 */
import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Check, PowerOff } from "lucide-react";

const STEPS = [
  { key: "waiting", label: "In the queue", hint: "Your coach picks it up next." },
  { key: "reading", label: "Reading every move", hint: "Finding the moments that mattered." },
  { key: "writing", label: "Writing your lessons", hint: "Putting each moment into plain words." },
];
const ORDER = { waiting: 0, reading: 1, writing: 2, saving: 3 };

export function timeLeft(seconds) {
  if (seconds == null) return "Almost ready";
  if (seconds < 60) return "Less than a minute left";
  const m = Math.round(seconds / 60);
  return m <= 1 ? "About a minute left" : `About ${m} minutes left`;
}

/** Counts the server's estimate down between checks, so the line moves every second. */
function useCountdown(eta) {
  const [base, setBase] = useState({ eta, at: Date.now() });
  const [, tick] = useState(0);
  useEffect(() => { setBase({ eta, at: Date.now() }); }, [eta]);
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, []);
  if (base.eta == null) return null;
  const left = base.eta - (Date.now() - base.at) / 1000;
  return left > 0 ? left : null;
}

function StepIcon({ state }) {
  if (state === "done") {
    return (
      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground">
        <Check className="h-4 w-4" strokeWidth={3} />
      </span>
    );
  }
  if (state === "current") {
    return (
      <span className="relative flex h-7 w-7 shrink-0 items-center justify-center">
        <motion.span className="absolute inset-0 rounded-full bg-primary/25"
                     animate={{ scale: [1, 1.45, 1], opacity: [0.7, 0, 0.7] }}
                     transition={{ duration: 1.8, repeat: Infinity, ease: "easeOut" }} />
        <span className="h-3 w-3 rounded-full bg-primary" />
      </span>
    );
  }
  return (
    <span className="flex h-7 w-7 shrink-0 items-center justify-center">
      <span className="h-2.5 w-2.5 rounded-full bg-muted-foreground/30" />
    </span>
  );
}

export default function PreparingCard({ progress }) {
  const p = progress || {};
  const known = Boolean(p.stage);
  const offline = known && p.worker_online === false;
  const at = ORDER[p.stage] ?? 0;
  const left = useCountdown(known && !offline ? p.eta_seconds : null);

  return (
    <div data-testid="watch-preparing">
      <p className="mt-3 font-serif text-title text-foreground" style={{ textWrap: "balance" }}
         data-testid="watch-status">
        {offline ? "Your coach's computer is off right now." : "Your coach is preparing this game."}
      </p>
      <p className="mt-2 text-body text-muted-foreground" data-testid="watch-eta">
        {!known
          ? "This usually takes a few minutes."
          : offline
            ? "Your game is in the queue. It will be prepared as soon as the computer is back on."
            : p.stage === "saving" ? "Almost ready" : timeLeft(left)}
      </p>

      {!offline && (
        <div className="relative mt-5 h-2 w-full overflow-hidden rounded-full bg-muted" aria-hidden="true">
          {known ? (
            <motion.div className="relative h-full overflow-hidden rounded-full bg-primary"
                        initial={false}
                        animate={{ width: `${Math.max(4, Math.round((p.fraction || 0) * 100))}%` }}
                        transition={{ duration: 0.8, ease: "easeOut" }}>
              <motion.span className="absolute inset-y-0 w-1/2 bg-gradient-to-r from-transparent via-white/45 to-transparent"
                           animate={{ x: ["-100%", "250%"] }}
                           transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }} />
            </motion.div>
          ) : (
            <div className="h-full w-1/3 animate-pulse rounded-full bg-primary" />
          )}
        </div>
      )}

      {known && (
        <ol className="mt-6 space-y-3" aria-label="Steps">
          {STEPS.map((s, i) => {
            const state = offline ? (i === 0 ? "current" : "todo")
              : i < at ? "done" : i === at ? "current" : "todo";
            return (
              <li key={s.key} className="flex items-start gap-3" data-testid={`watch-step-${s.key}`} data-state={state}>
                <StepIcon state={offline && i === 0 ? "todo" : state} />
                <div className="min-w-0 pt-0.5">
                  <div className={`text-note font-semibold ${state === "todo" ? "text-muted-foreground" : "text-foreground"}`}>
                    {s.label}
                  </div>
                  {state === "current" && !offline && (
                    <div className="text-meta text-muted-foreground">{s.hint}</div>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}

      {offline && (
        <div className="mt-5 flex items-start gap-3 rounded-card border border-border bg-muted/40 p-3 text-note text-muted-foreground">
          <PowerOff className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Nothing is lost. You can close this and come back later.</span>
        </div>
      )}
      {!offline && known && (
        <p className="mt-5 text-meta text-muted-foreground">
          You can close this. It keeps going, and the game will be ready here when you come back.
        </p>
      )}
    </div>
  );
}
