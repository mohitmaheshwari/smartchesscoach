import { Chess } from "chess.js";
import * as sounds from "./chessSounds";
import { boardArrived, boardGone, playOnBoard, stepKind } from "./boardSound";

const START = new Chess().fen();
/** The position before and after the last of these moves, and the sound between them. */
const last = (moves, from = START) => {
  const c = new Chess(from);
  moves.slice(0, -1).forEach((m) => c.move(m));
  const before = c.fen();
  c.move(moves[moves.length - 1]);
  return [before, c.fen()];
};
const heard = (moves, from) => stepKind(...last(moves, from));

describe("one legal move on is heard as what it is", () => {
  test.each([
    ["a quiet move", ["e4"], undefined, "move"],
    ["the reply", ["e4", "e5"], undefined, "move"],
    ["a capture", ["e4", "d5", "exd5"], undefined, "capture"],
    ["en passant", ["e4", "a6", "e5", "d5", "exd6"], undefined, "capture"],
    ["castling", ["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "O-O"], undefined, "castle"],
    ["a check", ["e4", "e5", "Qh5", "Nc6", "Qxf7+"], undefined, "check"],
    ["mate", ["f3", "e5", "g4", "Qh4#"], undefined, "gameEnd"],
    ["stalemate", ["Qf7"], "7k/8/8/8/8/8/8/K4Q2 w - - 0 1", "gameEnd"],
    ["a promotion", ["a8=Q"], "8/P7/7k/8/8/8/8/K7 w - - 0 1", "promotion"],
    ["a promotion that checks", ["a8=Q+"], "7k/P7/8/8/8/8/8/K7 w - - 0 1", "check"],
  ])("%s", (_, moves, from, kind) => expect(heard(moves, from)).toBe(kind));

  test("one move back is the soft sound", () => {
    const [before, after] = last(["e4", "d5", "exd5"]);
    expect(stepKind(after, before)).toBe("back");
  });
});

describe("silence", () => {
  test("the same position, whatever the counters say", () => {
    expect(stepKind(START, START.replace("0 1", "4 9"))).toBeNull();
  });
  test("a jump of two moves", () => {
    const c = new Chess(); c.move("e4"); c.move("e5");
    expect(stepKind(START, c.fen())).toBeNull();
  });
  test("a different position altogether", () => {
    expect(stepKind(START, "8/P6k/8/8/8/8/8/K7 w - - 0 1")).toBeNull();
  });
  test("a piece that moved when it was not its turn", () => {
    expect(stepKind(START, "rnbqkbnr/pppp1ppp/8/4p3/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")).toBeNull();
  });
  test("nothing and nonsense", () => {
    [[null, START], [START, undefined], ["x", "y"], [START, "8/8/8 w"], [{}, []]].forEach(([a, b]) =>
      expect(stepKind(a, b)).toBeNull());
  });
  test("a board with no kings does not throw", () => {
    expect(() => stepKind("8/8/8/8/8/8/8/R7 w - - 0 1", "R7/8/8/8/8/8/8/8 b - - 1 1")).not.toThrow();
  });
});

describe("a sound is heard once", () => {
  let played;
  beforeEach(() => { played = jest.spyOn(sounds, "playSound").mockImplementation(() => {}); });
  afterEach(() => { jest.restoreAllMocks(); window.localStorage.clear(); });

  test("two boards showing the same move make one sound", () => {
    playOnBoard("move", "8/8/8/8/8/8/8/K6k w - - 0 1");
    playOnBoard("move", "8/8/8/8/8/8/8/K6k b - - 3 9");
    expect(played).toHaveBeenCalledTimes(1);
  });

  test("a board rebuilt for the next move is heard; one opened on its own is not", () => {
    const [before, after] = last(["d4"]);
    boardArrived(after);
    expect(played).not.toHaveBeenCalled();
    boardGone(before);
    boardArrived(after);
    expect(played).toHaveBeenCalledWith("move");
  });
});
