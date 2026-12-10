import { useEffect, useState } from "react";
import { ChevronDown } from "lucide-react";

import { API } from "@/App";

/**
 * The phone review before its first move: what the coach says about the game,
 * Start, and everything else folded away. The sentences are written by the
 * server from the stored engine lines (services/game_opening_words.py); when
 * it has none, the board and Start are the whole screen.
 */
export default function PhoneGameOpening({ gameId, start, children }) {
  const [words, setWords] = useState(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    setWords(null);
    (async () => {
      let said = [];
      try {
        // Without the headline: that can be one model call, and the student
        // is looking at this screen while it runs.
        const res = await fetch(`${API}/games/${gameId}/story?headline=0`, { credentials: "include" });
        if (res.ok) said = (await res.json())?.plan?.opening_words || [];
      } catch {
        /* The review must open without it. */
      }
      if (alive) setWords(Array.isArray(said) ? said : []);
    })();
    return () => { alive = false; };
  }, [gameId]);

  return (
    <>
      {words === null ? (
        // The height of four lines, so Start stays put when they arrive.
        <div className="h-[104px] animate-pulse space-y-3 pt-1.5 motion-reduce:animate-none" data-testid="opening-words-loading" aria-hidden="true">
          {["w-full", "w-11/12", "w-full", "w-2/3"].map((w) => <div key={w} className={`h-3.5 rounded bg-foreground/10 ${w}`} />)}
        </div>
      ) : words.length > 0 && (
        <p className="text-base leading-relaxed text-foreground" data-testid="opening-words">{words.join(" ")}</p>
      )}
      {start}
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} data-testid="more-about-game"
              className="flex min-h-[48px] w-full items-center justify-between rounded-xl border border-border px-4 text-sm font-medium text-foreground">
        More about this game
        <ChevronDown className={`h-4 w-4 text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && <div className="space-y-3" data-testid="more-about-game-content">{children}</div>}
    </>
  );
}
