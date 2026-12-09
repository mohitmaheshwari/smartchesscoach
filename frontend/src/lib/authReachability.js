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
