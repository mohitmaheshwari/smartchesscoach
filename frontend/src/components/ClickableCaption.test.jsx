import { parseClickableCaption } from "./ClickableCaption";

// White queen d3, black king g8 on the g-file: Qg3+ is a legal check.
const FEN = "6k1/8/8/8/8/3Q4/8/4K2R w K - 0 1";
const moves = (text) => parseClickableCaption(text, FEN).filter((p) => p.type === "move").map((p) => p.content);

test("the check sign stays with its move", () => {
  expect(moves("Qg3+ was a big mistake.")).toEqual(["Qg3+"]);
  expect(moves("You played Qg3+.")).toEqual(["Qg3+"]);
});

test("a move at the end, before a comma, or with no check sign", () => {
  expect(moves("Play Qe4, or Qd5+")).toEqual(["Qe4", "Qd5+"]);
  expect(moves("O-O was better")).toEqual(["O-O"]);
});

test("nothing in the sentence is lost", () => {
  const text = "Qg3+ was a big mistake. Qd8+ was better.";
  expect(parseClickableCaption(text, FEN).map((p) => p.content).join("")).toBe(text);
});
