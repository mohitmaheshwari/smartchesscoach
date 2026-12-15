// The board badge for a move in a unified Play with Coach game.
//
// It is the grade the student's card was given: evaluate-pending's
// moveEvaluation.moveQuality. Since Releases 135 and 141 that grade comes from
// one search, it is stored on the coaching_decisions row, and the end screen
// repeats it (move_history.evaluation). So the badge, the card and the end
// screen say one thing for one move.
//
// Returns a badge type LichessBoard knows, or null when there is no grade to
// show ("unknown" when the search did not run, or nothing at all).
const CARD_GRADES = new Set(["excellent", "good", "inaccuracy", "mistake", "blunder"]);

export function badgeFromCardGrade(moveQuality) {
  const grade = String(moveQuality || "").toLowerCase();
  return CARD_GRADES.has(grade) ? grade : null;
}
