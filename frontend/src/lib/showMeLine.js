import { Chess } from "chess.js";
import { isFaultedCard } from "./moveSeverity";

/**
 * The line "Show me" plays on the board: the one the note talks about.
 *
 * A card can hold two lines, what happened after the move and what should have
 * been played instead. A note saying "You missed Nc7#" over a board playing the
 * reply to the move he did play shows him something else, so the note decides:
 * whichever line it names first is the one that plays.
 *
 * Every move is checked on the board. chess.js throws on an illegal one and
 * playVariation then plays nothing at all.
 */
const PLIES = 4;

const bare = (san) => String(san || "").replace(/[+#!?]+$/, "");

/** Where the text names this move, or -1. "d5" is not inside "Nd5". */
const namedAt = (text, san) => {
  const needle = bare(san);
  if (!needle) return -1;
  const isWord = (ch) => /[A-Za-z0-9]/.test(ch || "");
  for (let i = text.indexOf(needle); i !== -1; i = text.indexOf(needle, i + 1)) {
    if (!isWord(text[i - 1]) && !isWord(text[i + needle.length])) return i;
  }
  return -1;
};

/** The moves that can be played from this position, as far as they go. */
const playable = (fen, sans) => {
  const line = [];
  try {
    const board = new Chess(fen);
    for (const san of sans) line.push(board.move(san).san);
  } catch {
    // Keep what was legal.
  }
  return line;
};

const tail = (first, rest) => {
  const moves = (rest || []).filter(Boolean);
  // Stored lines start either with the move itself or with the reply to it.
  return bare(moves[0]) === bare(first) ? moves.slice(1) : moves;
};

/** @returns {{kind: "trap"|"reply"|"better", moves: string[], steps: object[]}|null} */
export function showMeLine(card) {
  if (!card?.fen_before || !card.move_san) return null;
  const line = (kind, sans, steps = []) => {
    const moves = playable(card.fen_before, sans);
    return moves.length ? { kind, moves, steps } : null;
  };

  const trap = (card.trap_line_full || []).filter((step) => step?.move);
  if (trap.length) return line("trap", trap.map((step) => step.move), trap);

  const hint = card.coach_line_length_hint || 0;
  const coach = (card.coach_line_moves || []).filter(Boolean);
  const after = tail(card.move_san, coach.length ? coach : card.pv_after_played);
  const replyPlies = hint >= 1 && coach.length ? hint : PLIES;
  const reply = after.length
    ? line("reply", [card.move_san, ...after].slice(0, replyPlies)) : null;

  const best = card.best_move_san;
  const better = best && bare(best) !== bare(card.move_san)
    ? line("better", [best, ...tail(best, card.pv_after_best)].slice(0, PLIES)) : null;

  // Their move: what it allows is the answer, for us to play.
  if (!card.is_user_move) return isFaultedCard(card) || coach.length ? reply : null;
  if (!isFaultedCard(card)) return coach.length ? reply : null;

  const text = String(card.narrative || card.caption || "");
  const betterAt = better ? namedAt(text, best) : -1;
  const replyAt = after.length ? namedAt(text, after[0]) : -1;
  if (betterAt >= 0 && (replyAt < 0 || betterAt < replyAt)) return better;
  if (replyAt >= 0) return reply;
  return (coach.length && reply) || better || reply;
}
