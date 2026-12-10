import { showMeLine } from "./showMeLine";

// Positions from a made-up game.
const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";

const mine = (extra) => ({
  fen_before: START, move_san: "a3", is_user_move: true, severity: "mistake",
  best_move_san: "e4", pv_after_best: ["e5", "Nf3", "Nc6", "Bb5"],
  pv_after_played: ["d5", "Nf3", "c5"], ...extra,
});

describe("Show me plays the line the note talks about", () => {
  test("a note about the better move plays the better move", () => {
    expect(showMeLine(mine({ narrative: "You played a3; e4 was stronger." })))
      .toMatchObject({ kind: "better", moves: ["e4", "e5", "Nf3", "Nc6"] });
  });

  test("even when the coach also stored what happens after the played move", () => {
    const card = mine({ narrative: "You missed e4.", coach_line_moves: ["a3", "d5"], coach_line_length_hint: 2 });
    expect(showMeLine(card).kind).toBe("better");
  });

  test("a note that starts with their reply plays their reply", () => {
    expect(showMeLine(mine({ narrative: "You played a3. d5 takes the centre. e4 was better." })))
      .toMatchObject({ kind: "reply", moves: ["a3", "d5", "Nf3", "c5"] });
  });

  test("a move is not named inside another move", () => {
    const card = mine({ narrative: "Nd5 comes next, and e4 was better." });
    expect(showMeLine(card).kind).toBe("better");
  });

  test("a stored line that already starts with the better move is not doubled", () => {
    const card = mine({ narrative: "e4 was better.", pv_after_best: ["e4", "e5"] });
    expect(showMeLine(card).moves).toEqual(["e4", "e5"]);
  });

  test("the coach's line stops where the coach said to stop", () => {
    const card = mine({ narrative: "Slow.", coach_line_moves: ["a3", "d5", "Nf3"], coach_line_length_hint: 2 });
    expect(showMeLine(card)).toMatchObject({ kind: "reply", moves: ["a3", "d5"] });
  });

  test("their mistake plays what it allows", () => {
    const card = {
      fen_before: AFTER_E4, move_san: "f6", is_user_move: false, severity: "opp_mistake",
      best_move_san: "e5", pv_after_played: ["d4", "e6"], narrative: "They missed e5.",
    };
    expect(showMeLine(card)).toMatchObject({ kind: "reply", moves: ["f6", "d4", "e6"] });
  });

  test("a move that cannot be played ends the line instead of breaking it", () => {
    expect(showMeLine(mine({ narrative: "e4 was better.", pv_after_best: ["e5", "Qxe5"] })).moves)
      .toEqual(["e4", "e5"]);
    expect(showMeLine(mine({ narrative: "", best_move_san: "Qh9", pv_after_best: [], pv_after_played: [] }))).toBeNull();
  });

  test("a fine move has nothing to show", () => {
    expect(showMeLine(mine({ severity: "good", narrative: "Fine." }))).toBeNull();
    expect(showMeLine(null)).toBeNull();
  });

  test("a trap line keeps the sentence for each move", () => {
    const trap = [{ move: "e4", explanation: "Take the centre." }];
    expect(showMeLine(mine({ trap_line_full: trap }))).toMatchObject({ kind: "trap", moves: ["e4"], steps: trap });
  });
});
