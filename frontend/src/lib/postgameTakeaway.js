/**
 * Does this postgame summary carry a takeaway the student can read?
 *
 * Two places need the same answer and used to work it out separately: the
 * page decides whether to fetch the story, and the panel decides whether to
 * show a waiting line instead of one. When they disagreed, the page thought
 * the student had a story and the panel showed "I'm checking what changed in
 * your thinking" with nothing checking anything.
 *
 * The thing that split them: resigning sets `summary` from the end-session
 * response (coach_play.coach_game_session._generate_session_summary), which is
 * move counts and timings -- truthy, and empty of every field below. A guard
 * of `!summary` read that as "the student has their story".
 */

export function takeawayStory(summary) {
  const story = summary?.unified_summary?.story
    || summary?.pattern_verdict?.message
    || summary?.coach_summary;
  return typeof story === "string" && story.trim() ? story : null;
}

export function hasTakeaway(summary) {
  return takeawayStory(summary) !== null;
}

export default takeawayStory;
