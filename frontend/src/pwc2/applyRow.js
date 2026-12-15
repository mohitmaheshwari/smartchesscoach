/**
 * The Apply row a game was opened from (HOME_AND_MY_COACH scope, piece 6).
 *
 * My Coach, Home 3 and the dashboard open the new Play with Coach with
 * `?apply=<task id>&day=<YYYY-MM-DD>`. The game sends them with its start;
 * the server keeps them only if that row is in the student's own day plan,
 * and ticks the row when the game ends.
 */
export function applyOf(params) {
  const id = params?.get?.("apply");
  const day = params?.get?.("day");
  return id && day && /^\d{4}-\d{2}-\d{2}$/.test(day) ? { id, day } : null;
}
