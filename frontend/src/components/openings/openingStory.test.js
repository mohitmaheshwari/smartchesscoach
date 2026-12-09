import { buildStory, START_FEN, walk } from "./openingStory";
import { pawnShape, pawnsOnly } from "./pawnShape";

const HERE = "rnbqkbnr/ppp1pppp/8/8/2pP4/2N5/PP2PPPP/R1BQKBNR b KQkq - 1 3";
const rec = (over = {}) => ({
  objective: { kind: "early_decision" },
  opening: { name: "Queen's Gambit" },
  board: {
    fen: HERE,
    line_san: ["d4", "d5", "c4", "dxc4", "Nc3"],
    arrows: [
      { from: "c8", to: "f5", kind: "played" },
      { from: "a7", to: "a6", kind: "better" },
    ],
  },
  ...over,
});

test("the story plays the student's game in, then both moves from that spot", () => {
  const { frames, stages } = buildStory(rec());
  expect(stages.map((s) => s.id)).toEqual(["line", "played", "better"]);
  expect(frames[0].fen).toBe(START_FEN);
  const played = frames[stages[1].from];
  expect(played.fen).toBe(HERE);
  expect(played.caption).toBe("Here you moved the bishop.");
  const better = frames[stages[2].to];
  expect(better.fen.startsWith("rnbqkbnr/1pp1pppp/p7")).toBe(true);
  expect(better.caption).toBe("Moving the pawn is stronger here.");
});

test("a line that does not reach the position is never shown as the student's game", () => {
  const r = rec();
  r.board.line_san = ["e4", "e5"];
  expect(buildStory(r).stages.map((s) => s.id)).toEqual(["played", "better"]);
});

test("an arrow that is not a legal move draws no frame", () => {
  const r = rec();
  r.board.arrows[1] = { from: "a7", to: "h1", kind: "better" };
  expect(buildStory(r).stages.map((s) => s.id)).toEqual(["line", "played"]);
});

test("a student asked to find the move is not shown it", () => {
  const r = rec();
  r.board.answer_hidden = true;
  r.board.arrows = [r.board.arrows[0]];
  const { frames, stages } = buildStory(r);
  expect(stages.map((s) => s.id)).toEqual(["line", "played", "find"]);
  expect(frames[frames.length - 1]).toMatchObject({ fen: HERE, arrows: [] });
});

test("a plans session runs the lesson on into the middlegame, without squares in the words", () => {
  const r = rec({ objective: { kind: "plans" } });
  r.board = { line_san: ["e4", "e5"], fen: HERE, arrows: [] };
  const steps = [
    { move: "e4", say: "Take the centre." },
    { move: "e5", say: "Black fights for d4." },
    { move: "Nf3", say: "" },
  ];
  const { frames, stages } = buildStory(r, steps);
  expect(stages.map((s) => s.id)).toEqual(["line", "middlegame"]);
  expect(frames.map((f) => f.caption).join(" ")).not.toMatch(/\d/);
});

test("pawn shape: keeps pawns and kings, and says only what is on the squares", () => {
  const [, , , last] = walk(START_FEN, ["e4", "d5", "exd5", "Qxd5"]);
  expect(pawnsOnly(last.fen).split(" ")[0]).toBe("4k3/ppp1pppp/8/8/8/8/PPPP1PPP/4K3");
  expect(pawnShape(last.fen, "white").lines[0]).toContain("You have no pawn on the e-file");
  expect(pawnShape(last.fen, "black").lines[0]).toContain("You have no pawn on the d-file");
  const [, tense] = walk(START_FEN, ["e4", "d5"]);
  expect(pawnShape(tense.fen, "white").lines[0]).toMatch(/^Two pawns are attacking each other/);
  expect(pawnShape(START_FEN, "white").lines).toEqual([
    "No file is open yet. The pieces have to work around the pawns.",
  ]);
  expect(pawnShape("nonsense", "white")).toBeNull();
});

test("a moment they handled well is their own move, not a stronger one", () => {
  const r = rec({ objective: { kind: "handled_well" } });
  r.board.arrows = [r.board.arrows[1]];
  const { frames, stages } = buildStory(r);
  expect(stages.map((s) => s.label)).toEqual(["How you get here", "Your move"]);
  expect(frames[frames.length - 1].caption).toBe("You moved the pawn. That was the best move.");
});

test("the spot they reach most shows the best answer, or asks for it", () => {
  const r = rec({ objective: { kind: "common_position" } });
  r.board.arrows = [r.board.arrows[1]];
  const told = buildStory(r);
  expect(told.frames[0].caption).toBe("This spot keeps coming up in your games.");
  expect(told.frames[told.frames.length - 1].caption).toBe("Moving the pawn is the best answer.");
  r.board.arrows = [];
  r.board.answer_hidden = true;
  expect(buildStory(r).stages.map((s) => s.id)).toEqual(["line", "find"]);
});
