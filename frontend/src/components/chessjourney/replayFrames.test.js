import { replayFrames } from "./replayFrames";

const START = "r1bqkbnr/ppp2ppp/2np4/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4";
const AFTER = "r1bqkbnr/ppp2ppp/2np4/4p1N1/2B1P3/8/PPPP1PPP/RNBQK2R b KQkq - 1 4";
const knight = {
  fen: START, orientation: "white",
  played: { san: "Ng5", uci: "f3g5" }, better: { san: "O-O", uci: "e1g1" }, reply: { san: "Qxg5", uci: "d8g5" },
  replay: [
    { fen: "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3", san: "Bc4", uci: "f1c4", by: "you", key: false },
    { fen: START, san: "d6", uci: "d7d6", by: "opponent", key: false },
    { fen: AFTER, san: "Ng5", uci: "f3g5", by: "you", key: true },
  ],
  good: false,
};

test("plays in to his move, then what it allowed, then the stronger move", () => {
  const { frames, stages, rest } = replayFrames(knight);
  expect(stages.map((s) => s.id)).toEqual(["moment", "reply", "better"]);
  expect(frames[0].say).toBe("You played Bc4.");
  expect(frames[1].say).toBe("They played d6.");
  expect(frames[rest].fen.split(" ")[0]).toBe(AFTER.split(" ")[0]);
  expect(frames[rest].arrows).toEqual([["d8", "g5", "red"]]);
});

test("a good move is not shown with a danger arrow or a better move", () => {
  const { frames, stages, rest } = replayFrames({ ...knight, good: true });
  expect(frames[rest].arrows).toEqual([]);
  expect(stages.map((s) => s.id)).toEqual(["moment", "reply"]);
});

test("a move the board refuses is left out, never drawn", () => {
  const { stages } = replayFrames({ ...knight, better: { san: "Qh8", uci: "d1h8" }, reply: { san: "Ke2", uci: "e1e2" } });
  expect(stages.map((s) => s.id)).toEqual(["moment"]);
  expect(replayFrames({ ...knight, played: { san: "Nh8", uci: "f3h8" } })).toBeNull();
  expect(replayFrames({ ...knight, fen: "nonsense" })).toBeNull();
  expect(replayFrames(null)).toBeNull();
});

test("a lead-in that does not reach his position is not used", () => {
  const { frames } = replayFrames({ ...knight, replay: [{ ...knight.replay[0] }, { ...knight.replay[2] }] });
  expect(frames[0].fen).toBe(START);
  expect(frames[0].say).toBe("Your move.");
});
