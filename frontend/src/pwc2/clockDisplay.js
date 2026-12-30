/**
 * What the two clocks read right now, drawn from the server's numbers.
 *
 * The server owns the time (backend/services/coach_clock.py). The page only
 * draws it. So this never decides what a clock IS -- it only continues the
 * last thing the server said, for the one side whose turn it is.
 *
 * It does not trust the device's own clock either. A phone can be minutes
 * off, and subtracting a wrong wall-clock from a server timestamp would show
 * a wrong or even negative time. Instead it measures how long THIS DEVICE has
 * been on screen since the payload arrived, and adds the gap the server
 * already reported between the move and that payload:
 *
 *     elapsed = (now - whenThisPayloadArrived)       // device, difference only
 *             + (server_now - clock_anchored_at)     // server, difference only
 *
 * Both halves are differences, so a device clock that is wrong by an hour
 * changes nothing.
 *
 * Nothing here ends a game. A clock reaching zero reads 0:00 and play goes on
 * until the rule for abandoned games exists.
 */

const num = (value, fallback) => {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
};

const at = (value) => {
  if (!value) return null;
  const ms = Date.parse(value);
  return Number.isFinite(ms) ? ms : null;
};

/**
 * @param session      the session payload, carrying the server's clock fields
 * @param nowMs        Date.now() at render
 * @param arrivedAtMs  Date.now() when this payload's `server_now` arrived
 * @returns {{user: number, coach: number, ticking: string|null}} seconds
 */
export function clockSeconds(session, nowMs, arrivedAtMs) {
  const user = Math.max(0, num(session?.user_time_remaining, 900));
  const coach = Math.max(0, num(session?.coach_time_remaining, 900));
  const ticking = session?.clock_ticking_for ?? null;
  if (ticking !== "player" && ticking !== "coach") {
    // Game over, or a server that did not say. Draw the stored numbers and
    // move nothing: guessing which side is thinking is how a finished game
    // keeps counting down on someone's screen.
    return { user, coach, ticking: null };
  }

  const serverNow = at(session?.server_now);
  const anchored = at(session?.clock_anchored_at);
  // The server's own gap between the last move and the moment it answered.
  const serverGapMs = serverNow !== null && anchored !== null
    ? Math.max(0, serverNow - anchored)
    : 0;
  const onScreenMs = Number.isFinite(arrivedAtMs)
    ? Math.max(0, nowMs - arrivedAtMs)
    : 0;
  const elapsed = (serverGapMs + onScreenMs) / 1000;

  return {
    user: ticking === "player" ? Math.max(0, user - elapsed) : user,
    coach: ticking === "coach" ? Math.max(0, coach - elapsed) : coach,
    ticking,
  };
}

/** Seconds as m:ss, floored, never negative. */
export function mmss(seconds) {
  const safe = Math.max(0, num(seconds, 0));
  const mins = Math.floor(safe / 60);
  const secs = Math.floor(safe % 60);
  return `${mins}:${String(secs).padStart(2, "0")}`;
}
