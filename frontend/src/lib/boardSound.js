/**
 * Which sound a board makes when its position changes (T2, 2026-12-09).
 *
 * One rule for every board: if the new position is one legal move on from the
 * old one, that move is heard, whoever made it -- the player, the coach, or a
 * line being played through. One move back is heard softly. Anything else (a
 * new puzzle, a jump to another part of the game) is silent.
 *
 * Nothing here may throw: a move must land even when sound cannot.
 */
import { Chess } from "chess.js";
import { isMuted, playSound } from "./chessSounds";

const placement = (fen) => String(fen || "").split(" ")[0];

export const samePlacement = (a, b) => placement(a) === placement(b);

/** The 64 squares of a FEN as a string, a8 first; null if it is not a board. */
const squaresOf = (fen) => {
  const rows = placement(fen).split("/");
  if (rows.length !== 8) return null;
  const out = rows.map((r) => r.replace(/\d/g, (n) => ".".repeat(Number(n)))).join("");
  return out.length === 64 ? out : null;
};

/** The squares that differ between two FENs, as names. */
const changedSquares = (a, b) => {
  const x = squaresOf(a);
  const y = squaresOf(b);
  if (!x || !y) return [];
  const out = [];
  for (let i = 0; i < 64; i += 1) {
    if (x[i] !== y[i]) out.push("abcdefgh"[i % 8] + (8 - Math.floor(i / 8)));
  }
  return out;
};

/** The sound of a move already made on `chess` (the position after it). */
export const kindOfMove = (move, chess) => {
  if (chess.isGameOver()) return "gameEnd";
  if (chess.inCheck()) return "check";
  if (move.promotion) return "promotion";
  if (/[kq]/.test(move.flags || "")) return "castle";
  if (move.captured) return "capture";
  return "move";
};

const load = (fen) => {
  try { return new Chess(fen); } catch { return new Chess(fen, { skipValidation: true }); }
};

const legalStep = (from, to) => {
  const changed = changedSquares(from, to);
  // A move changes two squares; en passant three, castling four.
  if (changed.length < 2 || changed.length > 4) return null;
  const chess = load(from);
  for (const m of chess.moves({ verbose: true })) {
    if (!changed.includes(m.from) || !changed.includes(m.to)) continue;
    const made = chess.move({ from: m.from, to: m.to, promotion: m.promotion });
    if (samePlacement(chess.fen(), to)) return kindOfMove(made, chess);
    chess.undo();
  }
  return null;
};

/** The sound for a board going from one position to the next, or null for silence. */
export const stepKind = (prevFen, nextFen) => {
  if (!prevFen || !nextFen || samePlacement(prevFen, nextFen)) return null;
  try {
    const on = legalStep(prevFen, nextFen);
    if (on) return on;
  } catch { /* not a position chess.js can move on from; try the way back */ }
  try {
    return legalStep(nextFen, prevFen) ? "back" : null;
  } catch {
    return null;
  }
};

const TWICE_MS = 150;   // two boards showing the same move (phone and desktop copies) are one sound
let last = { key: "", at: 0 };

/** Play a board's sound once, however many boards on the page show that position. */
export const playOnBoard = (kind, fen) => {
  if (!kind) return;
  const key = `${kind} ${placement(fen)}`;
  if (key === last.key && Date.now() - last.at < TWICE_MS) return;
  last = { key, at: Date.now() };
  playSound(kind);
};

/** Hear the step between two positions, if there is one. */
export const soundStep = (prevFen, nextFen) => {
  if (isMuted()) return;
  playOnBoard(stepKind(prevFen, nextFen), nextFen);
};

// Some pages rebuild the board for every move (a React `key` that changes with
// the move), so the new board has no memory of the old one. The board that has
// just gone leaves its position here for the one replacing it in the same breath.
const REPLACED_MS = 100;
let gone = null;
export const boardGone = (fen) => { gone = { fen, at: Date.now() }; };
export const boardArrived = (fen) => {
  const was = gone;
  gone = null;
  if (was && Date.now() - was.at < REPLACED_MS) soundStep(was.fen, fen);
};
