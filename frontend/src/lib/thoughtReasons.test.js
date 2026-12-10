import { thoughtReasons } from "./thoughtReasons";

const texts = (fen_before, move_san) => thoughtReasons({ fen_before, move_san }).map((r) => r.text);

describe("thoughtReasons", () => {
  const ALWAYS = ["I did not see what they could play next", "I was not sure what to play"];

  test("a capture that checks", () => {
    expect(texts("rnb1kb1r/pppp3p/8/4q1P1/4B3/3P2P1/PPP5/RNBQK2R b KQkq - 0 10", "Qxg3+"))
      .toEqual(["I wanted to take the pawn on g3", "I wanted to give check", ...ALWAYS]);
  });

  test("a new attack is named, the pawn it was pinned to is not", () => {
    // f0077c42, 5...Qc5: the bishop on b5 is what the queen now looks at.
    expect(texts("r1b1kbnr/ppppqppp/8/1B2p3/1n2P3/3P1N2/PPP2PPP/RNBQ1RK1 b kq - 0 5", "Qc5"))
      .toEqual(["I wanted to attack the bishop on b5", ...ALWAYS]);
  });

  test("a quiet pawn move", () => {
    expect(texts("r1b1k1nr/pp1p1ppp/8/2q5/4P3/3P4/PPP2PPP/RNBQ1RK1 b kq - 0 8", "g5"))
      .toEqual(["I wanted more space", ...ALWAYS]);
  });

  test("a king move out of check", () => {
    expect(texts("5rk1/4bppp/P7/8/4q3/6P1/3n1PKP/5R2 w - - 3 29", "Kg1")[0]).toBe("I had to answer the check");
  });

  test("a move the board refuses still has answers", () => {
    expect(texts("not a board", "Nf3")).toEqual(ALWAYS);
    expect(texts(undefined, undefined)).toEqual(ALWAYS);
  });
});
