import { hasTakeaway, takeawayStory } from "./postgameTakeaway";

// Exactly what resigning hands the page:
// coach_play.coach_game_session._generate_session_summary.
const RESIGN_SUMMARY = {
  session_id: "s1",
  result: "loss",
  termination_reason: "resigned",
  total_moves: 34,
  player_moves: 17,
  coach_moves: 17,
  avg_time_per_move: 4.2,
  duration_seconds: 311,
  user_color: "white",
  interventions_count: 0,
  behavior_events_count: 0,
  cpr_change: null,
};

test("the resign summary carries no takeaway, however truthy it is", () => {
  // The whole bug in one line: `!summary` said the student had their story.
  expect(Boolean(RESIGN_SUMMARY)).toBe(true);
  expect(hasTakeaway(RESIGN_SUMMARY)).toBe(false);
  expect(takeawayStory(RESIGN_SUMMARY)).toBeNull();
});

test("nothing at all carries no takeaway either", () => {
  expect(hasTakeaway(null)).toBe(false);
  expect(hasTakeaway(undefined)).toBe(false);
  expect(hasTakeaway({})).toBe(false);
});

test("the unified story is the takeaway", () => {
  const story = "We found 2 clear moments where today's focus mattered.";
  const summary = { ...RESIGN_SUMMARY, unified_summary: { story } };
  expect(takeawayStory(summary)).toBe(story);
  expect(hasTakeaway(summary)).toBe(true);
});

test("a pattern verdict counts, and an older coach_summary counts", () => {
  expect(takeawayStory({ pattern_verdict: { message: "You kept your pieces safe." } }))
    .toBe("You kept your pieces safe.");
  expect(takeawayStory({ coach_summary: "Good game! You played 17 moves." }))
    .toBe("Good game! You played 17 moves.");
});

test("blank and non-string stories do not count as a takeaway", () => {
  // build_unified_postgame_summary always returns a story, but a stored
  // document from an older shape can carry "" or null, and an empty line on
  // the end screen is worse than an honest sentence.
  expect(hasTakeaway({ unified_summary: { story: "" } })).toBe(false);
  expect(hasTakeaway({ unified_summary: { story: "   " } })).toBe(false);
  expect(hasTakeaway({ unified_summary: { story: null } })).toBe(false);
  expect(hasTakeaway({ coach_summary: 42 })).toBe(false);
});

test("the unified story wins over the older fields", () => {
  const summary = {
    unified_summary: { story: "the new one" },
    pattern_verdict: { message: "the middle one" },
    coach_summary: "the old one",
  };
  expect(takeawayStory(summary)).toBe("the new one");
});
