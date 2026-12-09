/**
 * An Example from the server, as frames a board can step through.
 *
 * Nothing here decides chess. Every position is either one the server sent or
 * the result of a move the server sent, and a move the board refuses is left
 * out instead of shown.
 */
import { Chess } from "chess.js";

const squares = (uci) => (typeof uci === "string" && uci.length >= 4
  ? [uci.slice(0, 2), uci.slice(2, 4)] : null);

const after = (fen, uci) => {
  const at = squares(uci);
  if (!fen || !at) return null;
  try {
    const game = new Chess(fen);
    const move = game.move({ from: at[0], to: at[1], promotion: uci[4] || "q" });
    return move ? { fen: game.fen(), lastMove: at, san: move.san } : null;
  } catch {
    return null;
  }
};

const board = (fen) => String(fen || "").split(" ")[0];

/** { frames, stages, rest } or null when there is nothing a board can show. */
export function replayFrames(example) {
  if (!example?.fen) return null;
  const good = example.good === true;
  const played = after(example.fen, example.played?.uci);
  if (!played) return null;

  const reply = after(played.fen, example.reply?.uci);
  const better = good ? null : after(example.fen, example.better?.uci);

  const frames = [];
  const replay = (example.replay || []).filter((r) => r?.fen && squares(r.uci));
  // The lead-in is used only when it really ends in the position before his move.
  const key = replay.findIndex((r) => r.key);
  const lead = key > 0 ? replay.slice(0, key) : [];
  if (lead.length && board(lead[lead.length - 1].fen) === board(example.fen)) {
    lead.forEach((r) => frames.push({
      stage: "moment", fen: r.fen, lastMove: squares(r.uci), arrows: [],
      say: r.by === "you" ? `You played ${r.san}.` : `They played ${r.san}.`,
    }));
  } else {
    frames.push({ stage: "moment", fen: example.fen, lastMove: [], arrows: [], say: "Your move." });
  }

  frames.push({
    stage: "moment", fen: played.fen, lastMove: played.lastMove, key: true,
    arrows: !good && reply ? [[...reply.lastMove, "red"]] : [],
    say: `You played ${example.played.san || played.san}.`,
  });
  const rest = frames.length - 1;
  const stages = [{ id: "moment", label: good ? "Your move" : "What happened", from: 0, to: rest }];

  if (reply) {
    frames.push({
      stage: "reply", fen: reply.fen, lastMove: reply.lastMove, arrows: [],
      say: `Their reply: ${example.reply.san || reply.san}.`,
    });
    stages.push({ id: "reply", label: "Their reply", from: rest, to: frames.length - 1 });
  }
  if (better) {
    const from = frames.length;
    frames.push({
      stage: "better", fen: example.fen, lastMove: [], arrows: [[...better.lastMove, "green"]],
      say: `A stronger move was ${example.better.san || better.san}.`,
    });
    frames.push({
      stage: "better", fen: better.fen, lastMove: better.lastMove, arrows: [],
      say: `A stronger move was ${example.better.san || better.san}.`,
    });
    stages.push({ id: "better", label: "A stronger move", from, to: from + 1 });
  }
  return { frames, stages, rest };
}
