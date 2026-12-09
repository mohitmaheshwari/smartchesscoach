// The one question a new student is asked about themselves, and its answers.
//
// Mohit, 2026-12-09 (docs/meet_your_coach_scope.md): we do not ask students
// which area of chess they want to work on — tactics, openings, endgames and
// the like. The coach finds that from their games. We ask what they want to
// change, in their own words.
//
// Asked on the first-run hub (ActivationHub) and the account-connection
// screen (Onboarding). components/MotivationPrompt.jsx reads it too, but as
// of 2026-12-09 nothing renders that component. Saved as
// `player_motivation` through POST /settings/profile. Accounts that answered
// before 2026-12-09 keep the old values (compete / improve / learn / fun).
export const MOTIVATION_QUESTION = "What would you most like to change about your chess?";

export const MOTIVATIONS = Object.freeze([
  { value: "stuck_rating", label: "I’m stuck at the same rating." },
  { value: "repeat_mistakes", label: "I know chess, but keep making mistakes." },
  { value: "lose_winning_games", label: "I lose games I should be winning." },
  { value: "get_stronger", label: "I want to become a stronger player." },
  { value: "enjoy_learning", label: "I just want to enjoy learning chess." },
]);
