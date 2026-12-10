/**
 * The one coach sentence at the top of a game review.
 *
 * A win's summary line is only "Clean win." or "Messy win.", and it counts
 * blunders while the story title above it reads the whole game, so the two
 * could disagree on one page ("A clean win" over "Messy win."). The title
 * says how a win went; this line is kept for losses and draws.
 */
export function reviewCoachLine(summary) {
  const line = summary?.key_observation || null;
  if (!line) return null;
  if (String(summary.diagnosis || "").startsWith("WON_")) return null;
  // Summaries stored before they carried a diagnosis.
  if (/^(clean|messy) win\b/i.test(line)) return null;
  return line;
}
