import focusAgreesWith from "./focusAgreesWith";

const focus = (topic_key, instruction_source) => ({ primary_focus: { topic_key, instruction_source } });
const lesson = (closing, about) => ({ words: [], closing, about });

test("the focus box goes when the game's lesson is something else", () => {
  expect(focusAgreesWith(lesson("Look at every check.", "king_safety"), focus("missed_tactic"))).toBe(false);
  // The general habit is a piece of advice too.
  expect(focusAgreesWith(lesson("In your next game, look at every check.", null), focus("missed_tactic"))).toBe(false);
});

test("it stays when they agree, and when the game has no lesson", () => {
  expect(focusAgreesWith(lesson("Look at every check.", "king_safety"), focus("king_safety"))).toBe(true);
  expect(focusAgreesWith(lesson(null, null), focus("missed_tactic"))).toBe(true);
});

test("a focus told in other words, or a game not read yet, is not agreement", () => {
  expect(focusAgreesWith(lesson("Look at every check.", "king_safety"), focus("king_safety", "game_read"))).toBe(false);
  expect(focusAgreesWith(null, focus("king_safety"))).toBe(false);
});
