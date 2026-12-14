/**
 * Telling "the server failed" apart from "you are signed out".
 *
 * Its own module so it can be unit-tested: App.js cannot be imported in a
 * test without standing up its whole import graph.
 *
 * Measured on prod 2026-12-09 under a host load average of 144 on 4 cores:
 * GET /api/auth/me returned 504 after 60.6s in the browser (85.3s by curl),
 * and every protected page sat on "Loading..." for the whole minute with
 * nothing said and nothing to press.
 */

// How long to wait for /auth/me before telling the student the truth. Well
// past a healthy response (0.15-0.26s measured on the same box once it was
// idle) and well short of the 60s the gateway takes to give up.
export const AUTH_TIMEOUT_MS = 15000;

/**
 * Did the server fail, or is the student actually signed out?
 *
 * This is the one decision here that must never be got wrong: treating a
 * failed server as "signed out" throws away a good session and sends the
 * student to the login page for a problem that is ours.
 *
 * `networkFailure` covers our own abort at AUTH_TIMEOUT_MS, a connection that
 * never opened, and an answer that broke off before its body arrived. For the
 * rest, only the server saying so (401, or 403) means "not authenticated".
 * Everything else that is not ok -- a 5xx, a 429 from a rate limiter, a 408 --
 * is a server that could not answer the question.
 */
export const isServerUnreachable = ({ status = null, networkFailure = false } = {}) => {
  if (networkFailure) return true;
  if (typeof status !== 'number') return false;
  if (status >= 200 && status < 300) return false;
  return status !== 401 && status !== 403;
};

/**
 * The time each attempt at /auth/me gets, in order. A second attempt before
 * telling the student anything: on 2026-12-14 the tester opened /welcome and
 * got "We couldn't reach ChessGuru" while every response in the log was a 200.
 * Reproduced locally (scratchpad welcome-lane/repro.py): one /auth/me slower
 * than the timer is aborted, an aborted request is logged as failed rather
 * than as a response, and the very next attempt answers at once. A stall like
 * that is usually one request, not the server, so it is tried once more.
 */
export const AUTH_ATTEMPT_TIMEOUTS_MS = Object.freeze([10000, AUTH_TIMEOUT_MS]);

/**
 * Read the session. `fetchOnce(signal)` makes one /auth/me request.
 *
 * Resolves `{ signedIn: true, user }` or `{ signedIn: false }` (the server said
 * 401/403 or another plain no). Throws only when no attempt reached the server
 * with a usable answer: a timeout, a dropped connection, a 5xx/429, or a body
 * that was not ours (a proxy's page with a 200). The error carries
 * `unreachable: true`, which must never be read as "signed out".
 */
export async function readSession(fetchOnce, timeouts = AUTH_ATTEMPT_TIMEOUTS_MS) {
  let lastError = null;
  for (const ms of timeouts) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), ms);
    try {
      const response = await fetchOnce(controller.signal);
      if (isServerUnreachable({ status: response.status })) {
        lastError = new Error(`Server unreachable (${response.status})`);
        continue;
      }
      if (!response.ok) return { signedIn: false };
      // The timer keeps running until the body has arrived: an answer can
      // stall after its headers.
      return { signedIn: true, user: await response.json() };
    } catch (error) {
      lastError = error;
    } finally {
      clearTimeout(timer);
    }
  }
  throw Object.assign(lastError || new Error("Server unreachable"), { unreachable: true });
}
