/**
 * The moves the coach named, placed in the game, in the order they were played.
 * Matched on the number, the move and whose it was: both sides can play Bxa6
 * on one move number. A move that is not found is left out.
 */
export function namedMoments(moments, moves) {
  return (moments || [])
    .map((m) => ({
      ...m,
      index: (moves || []).findIndex((d) =>
        Boolean(d.is_user_move) === (m.side !== "them")
        && Number(d.move_number) === Number(m.move_number)
        && d.move_san === m.san),
    }))
    .filter((m) => m.index >= 0)
    .sort((a, b) => a.index - b.index);
}

/**
 * Where the student is on the coach's walk: the named move on the board, the
 * next one, and whether the walk is still on. Before the first and after the
 * last named move they are going through the game by themselves.
 */
export function placeOnWalk(named, index) {
  const here = named.find((m) => m.index === index) || null;
  const next = named.find((m) => m.index > index) || null;
  return { here, next, walking: named.length > 0 && index >= named[0].index && Boolean(here || next) };
}
