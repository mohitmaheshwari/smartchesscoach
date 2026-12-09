import { Chess } from "chess.js";

/** The position a "practise this opening" link asks Play With Coach to open.
 *
 * The position lives in the address, not in session storage, so a click, a
 * reload and a link sent to a friend all open the same board. The link is
 * written by the backend (services/opening_practice_play.py, play_link).
 * Returns null unless the link names a position the student can move in.
 */
export function openingPracticeFromSearch(search) {
  const params = new URLSearchParams(search);
  if (params.get("mode") !== "practice") return null;
  const fen = params.get("opening_fen");
  const color = params.get("color");
  if (!fen || !["white", "black"].includes(color)) return null;
  try {
    const board = new Chess(fen);
    if (board.turn() !== color[0] || board.moves().length === 0) return null;
  } catch {
    return null;
  }
  return {
    fen,
    userColor: color,
    source: "opening_practice",
    gameId: null,
    openingPractice: {
      lesson: params.get("lesson") || null,
      objective: params.get("objective") || null,
    },
  };
}

export const OPENING_PRACTICE_LEDE =
  "Find your move, then play on. I’ll answer the way real opponents do, not only with the usual move.";

export const isOpeningPractice = (position) =>
  position?.source === "opening_practice";
