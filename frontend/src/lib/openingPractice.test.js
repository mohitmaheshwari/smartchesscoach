import { openingPracticeFromSearch, isOpeningPractice } from "./openingPractice";

const FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2";
const link = (extra = {}) =>
  `?${new URLSearchParams({ mode: "practice", opening_fen: FEN, color: "white", ...extra })}`;

describe("openingPracticeFromSearch", () => {
  test("reads the position, the side and what it is for", () => {
    const got = openingPracticeFromSearch(
      link({ lesson: "italian-game", objective: "opening:white:italian game:x" }),
    );
    expect(got.fen).toBe(FEN);
    expect(got.userColor).toBe("white");
    expect(got.openingPractice).toEqual({
      lesson: "italian-game", objective: "opening:white:italian game:x",
    });
    expect(isOpeningPractice(got)).toBe(true);
    // The older practice grader must not also run on this position.
    expect(got.objectiveKey).toBeUndefined();
  });

  test.each([
    ["an ordinary visit", ""],
    ["an older practice link", "?mode=practice"],
    ["a broken position", link({ opening_fen: "nonsense" })],
    ["no side", link({ color: "" })],
    ["the other side to move", link({ color: "black" })],
    ["a game that is over", link({
      opening_fen: "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3",
    })],
  ])("%s is not an opening practice", (_, search) => {
    expect(openingPracticeFromSearch(search)).toBeNull();
  });
});
