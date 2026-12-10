/**
 * What the board does while the coach talks (docs/coach_session_engine_scope.md section 18).
 *
 * The server works out, from the words, which moves each beat plays and where in the
 * words each one belongs (backend services/watch_session/board_steps.py):
 *   step = {at, fen, move: [from, to] | null, line}
 * `at` is the character the step belongs to; a step with no move takes the board back to
 * an earlier position. This file turns that into what the player shows, piece by piece.
 * Pure functions: no React, no timers.
 */
import { Chess } from "chess.js";

import { spokenChessParts } from "./spokenChess";

const bare = (san) => (san || "").replace(/[+#]/g, "");

/** fens[i] = the position after i moves; squares[i] = [from, to] of move i. */
export function replaySan(startFen, sans) {
  const chess = new Chess(startFen);
  const fens = [chess.fen()];
  const squares = [];
  for (const s of sans) {
    let mv;
    try {
      mv = chess.move(s);
    } catch {
      break;
    }
    fens.push(chess.fen());
    squares.push([mv.from, mv.to]);
  }
  return { fens, squares };
}

/**
 * Steps for words that came without any (the reading of the viewer's own move): each move
 * of the line lands where the words name it, the rest after them.
 */
export function stepsOfLine(say, fen, sans, from, upto, line) {
  const frames = replaySan(fen, sans);
  const last = Math.min(upto, frames.squares.length);
  const out = [];
  let k = from;
  const playTo = (at, to) => {
    for (; k < to; k += 1) out.push({ at, fen: frames.fens[k + 1], move: frames.squares[k], line });
  };
  for (const m of spokenChessParts(say).marks) {
    if (m.square) continue;
    let j = k;
    while (j < last && bare(sans[j]) !== bare(m.san)) j += 1;
    if (j < last) playTo(m.raw, j + 1);
  }
  playTo((say || "").length, last);
  return { base: frames.fens[Math.min(from, frames.fens.length - 1)], steps: out };
}

/**
 * The words cut at the moves: [{text, spoken, upto}]. `spoken` is the same piece with the
 * moves in words; `upto` is how many steps the board has taken by the end of the piece.
 */
export function beatPieces(say, steps) {
  const text = say || "";
  const { spoken, marks } = spokenChessParts(text);
  // Where a place in the written words falls in the spoken ones. Cuts sit at a move or at
  // the start of a sentence, so only whole moves come before them.
  const spokenAt = (at) => {
    if (at >= text.length) return spoken.length;
    const exact = marks.find((m) => m.raw === at);
    if (exact) return exact.spoken;
    const before = spokenChessParts(text.slice(0, at)).spoken;
    return before.length;
  };
  const place = (s) => Math.min(Math.max(0, s.at), text.length);
  const cuts = [...new Set([0, ...(steps || []).map(place)])].sort((a, b) => a - b);
  return cuts.map((at, n) => {
    const end = n + 1 < cuts.length ? cuts[n + 1] : text.length;
    return {
      text: text.slice(at, end),
      spoken: spoken.slice(spokenAt(at), spokenAt(end)),
      upto: (steps || []).filter((s) => place(s) <= at).length,
    };
  });
}

/** How every beat of a stop is played: [{base, baseMove, steps, pieces}]. */
export function planStop(stop) {
  let fen = stop.fen;
  let move = null;
  const beats = stop.beats || [];
  return beats.map((b, n) => {
    let base = fen;
    let baseMove = move;
    let steps = b.steps;
    if (!steps) {
      // Words from before the server sent steps.
      const line = b.board !== "position" ? stop.lines?.[b.board] : null;
      const prev = beats[n - 1];
      const from = line && prev && prev.board === b.board ? Math.min(prev.upto || 0, b.upto || 0) : 0;
      const own = stepsOfLine(b.say, stop.fen, line ? line.moves : [], from, b.upto || 0, b.board);
      base = own.base;
      baseMove = base === fen ? move : null;
      steps = own.steps;
    }
    if (steps.length) {
      fen = steps[steps.length - 1].fen;
      move = steps[steps.length - 1].move;
    } else {
      fen = base;
      move = baseMove;
    }
    return { base, baseMove, steps, pieces: beatPieces(b.say, steps) };
  });
}

/** The line to name under the board after `done` steps, or null to keep the beat's own. */
export function lineAt(steps, done) {
  const at = Math.max(0, done - 1);
  return (steps.slice(at).find((s) => s.move) || steps.slice(0, at).reverse().find((s) => s.move))?.line || null;
}

/** A red arrow from each checking piece to the king, when the position is check or mate. */
function checkArrows(fen) {
  try {
    const board = new Chess(fen);
    if (!board.inCheck()) return [];
    const side = board.turn();
    const king = board.findPiece({ type: "k", color: side })[0];
    return board.attackers(king, side === "w" ? "b" : "w").map((sq) => [sq, king, "red"]);
  } catch {
    return [];          // a position chess.js refuses draws no check arrow
  }
}

/**
 * Arrows for the moves a beat talks about (Mohit, 2026-12-09: "c3 and d5 could have
 * been with arrows ... this is all about making visualisation easier"). Every move since
 * the board last went back, numbered in order when there is more than one: the side to
 * move at the stop in the line's colour, the other side in grey. Plus the check arrows.
 */
export function stepArrows(steps, done, stopFen, brush) {
  let start = 0;
  for (let k = 0; k < Math.min(Math.max(done, 1), steps.length); k += 1) if (!steps[k].move) start = k + 1;
  const run = [];
  for (let k = start; k < steps.length && steps[k].move; k += 1) run.push(steps[k]);
  const turn = (fen) => fen.split(" ")[1];
  const out = run.map((s, n) => [
    s.move[0], s.move[1],
    turn(s.fen) !== turn(stopFen) ? brush : "paleGrey",     // whoever just moved is not the one to move now
    run.length > 1 ? String(n + 1) : undefined,
  ]);
  return out.concat(checkArrows(done > 0 ? steps[Math.min(done, steps.length) - 1].fen : stopFen));
}
