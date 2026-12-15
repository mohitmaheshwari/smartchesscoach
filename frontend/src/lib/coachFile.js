/**
 * The player file, read once and shared by every coach page.
 *
 * docs/coach_pages_scope.md. Home, Learn, Progress and the academy view all
 * read the same server document (GET /coach-file, or the academy's
 * /academy/student/:id/coach-file), so they never disagree and none of them
 * computes anything. The first visit may answer {state: "building"}: the
 * server makes the file in the background, so ask again shortly.
 */
import { useEffect, useState } from "react";

import { API } from "@/App";

const POLL_MS = 6000;
const MAX_POLLS = 10;
const cache = new Map();

export function useCoachFile(path = "/coach-file", enabled = true) {
  const [data, setData] = useState(() => cache.get(path) || null);

  useEffect(() => {
    if (!enabled) return undefined;
    let alive = true;
    let polls = 0;
    let timer = null;
    const load = async () => {
      try {
        const res = await fetch(`${API}${path}`, { credentials: "include" });
        if (!alive || !res.ok) return;
        const body = await res.json();
        if (!alive) return;
        if (body?.state === "ready") cache.set(path, body);
        setData(body);
        if (body?.enabled && body.state === "building" && polls < MAX_POLLS) {
          polls += 1;
          timer = setTimeout(load, POLL_MS);
        }
      } catch {
        /* A page must render without the file. */
      }
    };
    load();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [path, enabled]);

  return enabled ? data : null;
}

/** Start Play with Coach from a position of his own games (practice mode).
 *
 * The objective fields travel with the position when the coach chose it for a
 * stated objective (docs/objective_practice_connection_scope.md). Without
 * them the board still opens; the move just is not graded against anything,
 * which is the right outcome for a position the student picked themselves.
 */
export function playFrom(position, navigate, target = "/play-with-coach?mode=practice") {
  if (!position?.fen) return;
  try {
    sessionStorage.setItem(
      "practice_position",
      JSON.stringify({
        fen: position.fen,
        userColor: position.user_color || position.color || "white",
        source: position.objective_key ? "objective_practice" : "coach_file",
        gameId: position.source_game_id || position.game_id || null,
        objectiveKey: position.objective_key || null,
        positionId: position.position_id || null,
        question: position.question || null,
        recall: position.recall || null,
        targetMoves: position.target_moves || null,
      }),
    );
  } catch {
    /* private mode: the game still starts, from the normal position */
  }
  // `target`: My Coach and Home 3 open the new Play with Coach, marked with
  // the Apply row it came from (HOME_AND_MY_COACH piece 6); Home 1 does not.
  navigate(target || "/play-with-coach?mode=practice");
}
