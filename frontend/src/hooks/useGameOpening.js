import { useEffect, useState } from "react";

import { API } from "@/App";

const NOTHING = { words: [], moments: [], closing: null, about: null, more: [] };

/**
 * What the coach says before opening a game, the moves those sentences name,
 * the line to end on and what that line is about (backend/services/game_opening_words.py).
 * Null while it is on its way. Anything that goes wrong is "nothing to say":
 * the review then opens on the board and steps move by move.
 */
export default function useGameOpening(gameId, enabled) {
  const [opening, setOpening] = useState(null);

  useEffect(() => {
    if (!enabled || !gameId) return undefined;
    let alive = true;
    const gaveUp = new AbortController();
    const timer = setTimeout(() => gaveUp.abort(), 6000);
    setOpening(null);
    (async () => {
      let said = NOTHING;
      try {
        // Without the headline: that can be one model call, and the student
        // is looking at this screen while it runs.
        const res = await fetch(`${API}/games/${gameId}/story?headline=0`,
          { credentials: "include", signal: gaveUp.signal });
        const plan = res.ok ? (await res.json())?.plan : null;
        said = {
          words: plan?.opening_words || [],
          moments: plan?.opening_moments || [],
          closing: plan?.opening_closing || null,
          about: plan?.opening_about || null,
          more: plan?.opening_more || [],
        };
      } catch {
        /* Said above. */
      }
      clearTimeout(timer);
      if (alive) setOpening(said);
    })();
    return () => { alive = false; clearTimeout(timer); gaveUp.abort(); };
  }, [gameId, enabled]);

  return opening;
}
