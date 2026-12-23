/**
 * Which of a game's captions the result card leads with.
 *
 * The rule, in order: a lost game leads with the move the game turned on, so
 * the card and the game's own story are about the same move. Everything else
 * leads with the move that cost the most. A caption only counts as a finding
 * if the pipeline graded the move as a real mistake and wrote a real reason
 * for it. Nothing qualifying is a normal answer -- null, and the card shows
 * no finding at all.
 *
 * The caption strings here are shaped like real ones from the stored review.
 */
import { pickFinding } from "./useLiveLichessGame";

const cap = (over) => ({
  move_number: 10,
  move_san: "Nf6",
  is_user_move: true,
  text: "Nf6 lets Nxc6 win your knight on c6. Qf6 was better.",
  source: "R12_blunder→OPENING",
  cp_loss: 100,
  severity_word: "blunder",
  turned_the_game: false,
  ...over,
});

describe("the card leads with one caption", () => {
  it("takes the move that cost the most", () => {
    const got = pickFinding([
      cap({ move_number: 9, cp_loss: 25 }),
      cap({ move_number: 5, cp_loss: 473 }),
      cap({ move_number: 14, cp_loss: 33 }),
    ]);
    expect(got.move_number).toBe(5);
  });

  it("takes the move the game turned on instead, however much it cost", () => {
    const got = pickFinding([
      cap({ move_number: 5, cp_loss: 900 }),
      cap({ move_number: 22, cp_loss: 150, turned_the_game: true }),
    ]);
    expect(got.move_number).toBe(22);
  });

  it("leaves out the line the fallback rule wrote", () => {
    // "You played Rae8; Rxe1+ was stronger." -- true, and says nothing about
    // the move. A real example from a real game of the pipeline's fallback.
    const got = pickFinding([
      cap({
        move_number: 14,
        cp_loss: 9999,
        source: "R_FALLBACK→REASON_NONE",
        text: "You played Rae8; Rxe1+ was stronger.",
      }),
      cap({ move_number: 5, cp_loss: 10 }),
    ]);
    expect(got.move_number).toBe(5);
  });

  it("leaves out a move the pipeline itself graded fine", () => {
    const got = pickFinding([
      cap({ move_number: 9, cp_loss: 800, severity_word: "okay" }),
      cap({ move_number: 12, cp_loss: 800, severity_word: "good" }),
      cap({ move_number: 5, cp_loss: 20, severity_word: "inaccuracy" }),
    ]);
    expect(got.move_number).toBe(5);
  });

  it("never takes the opponent's move", () => {
    const got = pickFinding([
      cap({ move_number: 8, cp_loss: 5000, is_user_move: false }),
      cap({ move_number: 5, cp_loss: 30 }),
    ]);
    expect(got.move_number).toBe(5);
  });

  it("never takes a caption with no text", () => {
    const got = pickFinding([
      cap({ move_number: 8, cp_loss: 5000, text: "", source: "silent" }),
      cap({ move_number: 5, cp_loss: 30 }),
    ]);
    expect(got.move_number).toBe(5);
  });

  it("says nothing rather than reaching for something weaker", () => {
    expect(pickFinding([])).toBeNull();
    expect(pickFinding(null)).toBeNull();
    expect(pickFinding(undefined)).toBeNull();
    expect(pickFinding([cap({ source: "R_FALLBACK→REASON_NONE" })])).toBeNull();
    expect(pickFinding([cap({ severity_word: "okay" })])).toBeNull();
    expect(pickFinding([cap({ text: "   " })])).toBeNull();
    expect(pickFinding([cap({ is_user_move: false })])).toBeNull();
  });

  it("holds up when the fields it ranks on are missing", () => {
    // An older analysed game, written before the card asked for cp_loss.
    const got = pickFinding([
      { move_number: 7, move_san: "Bg4", is_user_move: true, text: "a reason", source: "R03" },
      { move_number: 9, move_san: "h6", is_user_move: true, text: "a reason", source: "R03" },
    ]);
    expect(got).not.toBeNull();
    expect(got.move_number).toBe(7);
  });

  it("survives a junk row without taking it", () => {
    const got = pickFinding([null, undefined, {}, cap({ move_number: 5 })]);
    expect(got.move_number).toBe(5);
  });
});
