import { API } from "@/App";

const FIRST_OPENING = { key: "italian_game", color: "white", objective: null };
const WAIT_MS = 6000;

/** The lesson "Learn an opening with me" opens: what the opening coach would
 *  have this student work on next, or a good first opening when it has nothing. */
export async function openingToLearn() {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), WAIT_MS);
  try {
    const response = await fetch(`${API}/openings/coach`, { credentials: "include", signal: stop.signal });
    const next = response.ok ? (await response.json())?.recommendation : null;
    if (!next?.opening?.lesson_key) return FIRST_OPENING;
    return {
      key: next.opening.lesson_key,
      color: next.opening.player_color,
      // Only these two are not about one spot from the student's own games.
      objective: ["plans", "play"].includes(next.objective?.kind) ? null : next.objective?.key || null,
    };
  } catch (_) {
    return FIRST_OPENING;
  } finally {
    clearTimeout(timer);
  }
}
