/**
 * The sentence for a review card the coach left without words.
 *
 * The tester (2026-12-14) counted 9 cards across three games that showed a
 * grade and buttons and nothing else. Every card carries the line its own
 * move starts, written on the board by describe_line_steps ("Rook goes to g5.
 * Check."), so the card says what the move did. Only that step, and only when
 * it is this card's move: no grade, no claim beyond the board.
 */
const bare = (san) => String(san || "").replace(/[+#!?]+$/, "");

export function ownStepSentence(move) {
  if (!move || String(move.narrative || "").trim()) return "";
  const first = ((move.line_steps || {}).played || [])[0];
  if (!first?.text || !first.san || bare(first.san) !== bare(move.move_san)) return "";
  return first.text;
}
