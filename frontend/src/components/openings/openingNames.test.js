import { hasGuide, oncePerName } from "./openingNames";

test("one row per opening, keeping the one whose key is its name", () => {
  const kept = oncePerName([
    { key: "four-knights", name: "Four Knights Game", color: "white" },
    { key: "four-knights-game", name: "Four Knights Game", color: "white" },
    { key: "nimzo_indian_defense", name: "Nimzo-Indian Defense", color: "black" },
    { key: "nimzo_indian", name: "Nimzo Indian Defense", color: "black" },
    { key: "italian-game", name: "Italian Game", color: "white" },
    { key: "italian-game-black", name: "Italian Game", color: "black" },
  ]).map((o) => o.key);
  expect(kept).toEqual(["four-knights-game", "nimzo_indian_defense", "italian-game", "italian-game-black"]);
  expect(oncePerName(undefined)).toEqual([]);
});

test("a guide with nothing to teach is not listed", () => {
  expect(hasGuide({ summary: "Opening played in 22 games." })).toBe(false);
  expect(hasGuide({ summary: "" })).toBe(false);
  expect(hasGuide({})).toBe(false);
  expect(hasGuide({ summary: "Offer a pawn with c4 to control the center." })).toBe(true);
});
