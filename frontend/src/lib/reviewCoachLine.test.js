import { reviewCoachLine } from "./reviewCoachLine";

test("a win's summary line is left to the story title", () => {
  expect(reviewCoachLine({ diagnosis: "WON_OPPONENT_BLUNDER", key_observation: "Messy win." })).toBeNull();
  expect(reviewCoachLine({ diagnosis: "WON_CLEAN", key_observation: "Clean win." })).toBeNull();
  expect(reviewCoachLine({ key_observation: "Messy win." })).toBeNull();
});

test("a loss or a draw keeps its line", () => {
  const line = "You threw a winning position.";
  expect(reviewCoachLine({ diagnosis: "THREW_WINNING", key_observation: line })).toBe(line);
  expect(reviewCoachLine({ diagnosis: "DRAW", key_observation: "Hard-fought draw." })).toBe("Hard-fought draw.");
});

test("nothing to say", () => {
  expect(reviewCoachLine(null)).toBeNull();
  expect(reviewCoachLine({})).toBeNull();
});
