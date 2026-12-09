/**
 * The board story for one opening recommendation.
 *
 * Pure: every frame is played out on chess.js, so a move that is not legal in
 * the position simply produces no frame. The words come from the board (which
 * piece moved, whether it took something); nothing here judges a move. Which
 * move is "stronger" is the server's engine fact, carried in the arrows.
 */
import { Chess } from "chess.js";

export const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

const PIECE = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };

// Placement and side to move. Castling and en passant fields differ between
// python-chess and chess.js for the same position, so they are not compared.
const samePosition = (a, b) =>
  Boolean(a && b) && a.split(" ").slice(0, 2).join(" ") === b.split(" ").slice(0, 2).join(" ");

/** Play SAN moves from a position. Stops at the first one that is not legal. */
export function walk(fromFen, sans) {
  const out = [];
  let game;
  try {
    game = new Chess(fromFen);
  } catch {
    return out;
  }
  for (const san of Array.isArray(sans) ? sans : []) {
    let move = null;
    try {
      move = game.move(san);
    } catch {
      break;
    }
    if (!move) break;
    out.push({
      fen: game.fen(),
      lastMove: [move.from, move.to],
      piece: PIECE[move.piece] || "piece",
      took: Boolean(move.captured),
      castled: /^O-O/.test(move.san),
      san: move.san,
    });
  }
  return out;
}

const pastTense = (m) =>
  m.castled ? "castled" : m.took ? `took with the ${m.piece}` : `moved the ${m.piece}`;
const gerund = (m) =>
  m.castled ? "Castling" : m.took ? `Taking with the ${m.piece}` : `Moving the ${m.piece}`;

// A caption on the landing page names no square and shows no number.
const spoken = (text) => {
  const clean = String(text || "").trim();
  return clean && !/\d/.test(clean) ? clean : "";
};

/**
 * @param rec         the API recommendation
 * @param lessonSteps optional [{ move, say }] of the lesson's own main line,
 *                    used by a "plans" session to run on into the middlegame
 * @returns {{ frames, stages }}  a stage is { id, label, from, to }
 */
export function buildStory(rec, lessonSteps = null) {
  const board = rec?.board || {};
  const kind = rec?.objective?.kind || "";
  const openingName = rec?.opening?.name || "this opening";
  const frames = [];
  const stages = [];
  const stage = (id, label, added) => {
    if (!added.length) return;
    stages.push({ id, label, from: frames.length, to: frames.length + added.length - 1 });
    added.forEach((f) => frames.push({ arrows: [], lastMove: [], caption: "", ...f, stage: id }));
  };

  const arrowOf = (wanted, colour) => {
    const a = (board.arrows || []).find((x) => x.kind === wanted);
    return a ? [a.from, a.to, colour] : null;
  };
  const played = arrowOf("played", "amber");
  const better = arrowOf("better", "green");

  if (kind === "plans" || kind === "play" || (!played && !better && !board.answer_hidden)) {
    const sans = lessonSteps?.length ? lessonSteps.map((s) => s.move) : board.line_san;
    const line = walk(START_FEN, sans);
    if (!line.length) {
      if (board.fen) stage("line", "The position", [{ fen: board.fen }]);
      return { frames, stages };
    }
    stage("line", "The first moves", [
      { fen: START_FEN, caption: `Watch how the ${openingName} gets going.` },
      ...line.map((m, i) => ({
        fen: m.fen,
        lastMove: m.lastMove,
        caption: spoken(lessonSteps?.[i]?.say),
      })),
    ]);
    if (lessonSteps?.length && line.length === lessonSteps.length) {
      const last = line[line.length - 1];
      stage("middlegame", "Your middlegame", [
        {
          fen: last.fen,
          lastMove: last.lastMove,
          caption: "The learned moves stop here. From now on it is about plans.",
        },
      ]);
    }
    return { frames, stages };
  }

  // The student's own game, up to the position the session is about.
  const line = walk(START_FEN, board.line_san);
  // One game is "one of your games"; the spot they reach most is all of them.
  const from = kind === "common_position" ? "This spot keeps coming up in your games." : "This is from one of your games.";
  const reaches =
    line.length > 0 &&
    line.length === (board.line_san || []).length &&
    samePosition(line[line.length - 1].fen, board.fen);
  if (reaches) {
    stage("line", "How you get here", [
      { fen: START_FEN, caption: from },
      ...line.map((m) => ({
        fen: m.fen,
        lastMove: m.lastMove,
        caption: from,
      })),
    ]);
  }
  const here = reaches ? line[line.length - 1].lastMove : [];

  const after = (arrow) => {
    if (!arrow) return null;
    try {
      const game = new Chess(board.fen);
      const m = game.move({ from: arrow[0], to: arrow[1], promotion: "q" });
      return m ? walk(board.fen, [m.san])[0] : null;
    } catch {
      return null;
    }
  };
  const playedMove = after(played);
  const betterMove = after(better);

  if (playedMove) {
    const lead = kind === "unexpected_reply" ? "Your opponent surprised you. You" : "Here you";
    const caption = `${lead} ${pastTense(playedMove)}.`;
    stage("played", "Your move", [
      { fen: board.fen, lastMove: here, arrows: [played], caption },
      { fen: playedMove.fen, lastMove: playedMove.lastMove, caption },
    ]);
  }
  if (betterMove) {
    const sameWords = playedMove && gerund(playedMove) === gerund(betterMove);
    const caption = kind === "handled_well"
      ? `You ${pastTense(betterMove)}. That was the best move.`
      : kind === "common_position"
      ? `${gerund(betterMove)} is the best answer.`
      : sameWords
      ? "This move is stronger. Follow the green arrow."
      : `${gerund(betterMove)} is stronger here.`;
    const label = { handled_well: "Your move", common_position: "The best answer" }[kind];
    stage("better", label || "The stronger move", [
      { fen: board.fen, lastMove: here, arrows: [played, better].filter(Boolean), caption },
      { fen: betterMove.fen, lastMove: betterMove.lastMove, caption },
    ]);
  }
  // Already taught: the next step is to find it, so the answer stays off the board.
  if (board.answer_hidden && !betterMove) {
    stage("find", "Your turn", [
      {
        fen: board.fen,
        lastMove: here,
        caption: "Back to the same spot. There is a stronger move. Can you find it?",
      },
    ]);
  }
  if (!frames.length && board.fen) stage("line", "The position", [{ fen: board.fen }]);
  return { frames, stages };
}
