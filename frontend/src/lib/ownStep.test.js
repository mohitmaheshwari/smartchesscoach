import { ownStepSentence } from "./ownStep";

const step = (san, text) => ({ san, text, from: "a1", to: "a2" });

test("an empty card says what its own move did, from the board", () => {
  expect(ownStepSentence({ move_san: "Rg5+", narrative: "", line_steps: { played: [step("Rg5+", "Rook goes to g5. Check.")] } }))
    .toBe("Rook goes to g5. Check.");
});

test("a card with words keeps them", () => {
  expect(ownStepSentence({ move_san: "Rg5+", narrative: "Rg5+ was best.", line_steps: { played: [step("Rg5+", "Rook goes to g5. Check.")] } }))
    .toBe("");
});

test("a step for some other move is never borrowed", () => {
  expect(ownStepSentence({ move_san: "Kg3", narrative: "", line_steps: { played: [step("Rh1", "Rook goes to h1.")] } })).toBe("");
  expect(ownStepSentence({ move_san: "Kg3", narrative: "" })).toBe("");
});
