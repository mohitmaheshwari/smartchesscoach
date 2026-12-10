import { Chess } from "chess.js";

/**
 * Answers to "Why did you play Qc5?" that fit the move on the board.
 *
 * They used to come from the position's commentary, so most moves offered one
 * answer about something else: "I missed the pin — their pawn on f2 is pinned
 * to their king" under eight different moves of one game. Each one here is
 * something this move really did, put as a reason for playing it.
 */
const NAMES = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };
const WORTH = { p: 1, n: 3, b: 3, r: 5, q: 9, k: 0 };
const MOST = 3;

/** The best piece the moved piece now attacks and did not attack before. */
function newTarget(before, after, move) {
  const theirs = move.color === "w" ? "b" : "w";
  const targets = after.board().flat().filter((s) => s && s.color === theirs && s.type !== "k" && s.type !== "p"
    && after.attackers(s.square, move.color).includes(move.to)
    && !before.attackers(s.square, move.color).includes(move.from));
  return targets.sort((a, b) => WORTH[b.type] - WORTH[a.type])[0] || null;
}

function whatItDid(move) {
  const before = new Chess(move.fen_before);
  const played = before.move(move.move_san);
  const after = new Chess(played.after);
  before.undo();
  const theirs = played.color === "w" ? "b" : "w";
  const piece = NAMES[played.piece];
  const reasons = [];

  if (played.captured) reasons.push(`I wanted to take the ${NAMES[played.captured]} on ${played.to}`);
  if (played.promotion) reasons.push(`I wanted a ${NAMES[played.promotion]}`);
  if (after.isCheck()) reasons.push("I wanted to give check");
  if (/^O-O/.test(played.san)) reasons.push("I wanted my king to be safe");
  if (before.isCheck()) {
    reasons.push("I had to answer the check");
  } else if (played.piece !== "p" && played.piece !== "k" && before.attackers(played.from, theirs).length) {
    reasons.push(`My ${piece} was under attack`);
  }
  const target = newTarget(before, after, played);
  if (target) reasons.push(`I wanted to attack the ${NAMES[target.type]} on ${target.square}`);
  if (!reasons.length) {
    const home = played.color === "w" ? "1" : "8";
    if (["n", "b"].includes(played.piece) && played.from[1] === home) reasons.push(`I wanted to bring my ${piece} out`);
    else if (played.piece === "p") reasons.push("I wanted more space");
    else reasons.push(`I thought my ${piece} was better on ${played.to}`);
  }
  return reasons.slice(0, MOST);
}

export function thoughtReasons(move) {
  let did = [];
  try {
    if (move?.fen_before && move?.move_san) did = whatItDid(move);
  } catch {
    did = []; // a move the board refuses: the two below still fit
  }
  return [
    ...did.map((text) => ({ text, category: "intention" })),
    { text: "I did not see what they could play next", category: "threat_awareness" },
    { text: "I was not sure what to play", category: "planning" },
  ];
}
