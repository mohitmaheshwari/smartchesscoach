/**
 * A slow server must not look like a signed-out student.
 *
 * Measured on prod 2026-12-09 under a host load average of 144 on 4 cores:
 * GET /api/auth/me returned 504 after 60.6s in the browser (85.3s by curl),
 * and every protected page sat on "Loading..." for the whole minute with
 * nothing said and nothing to press. Two things had to change: a timeout, and
 * a failure that does not sign the student out.
 */
import fs from "fs";
import path from "path";

import { AUTH_TIMEOUT_MS, isServerUnreachable } from "./lib/authReachability";

describe("isServerUnreachable", () => {
  test("our own timeout, and a connection that never opened, are the server failing", () => {
    expect(isServerUnreachable({ networkFailure: true })).toBe(true);
    expect(isServerUnreachable({ networkFailure: true, status: 200 })).toBe(true);
  });

  test.each([408, 429, 500, 502, 503, 504])("a %s is the server failing, not a sign-out", (status) => {
    expect(isServerUnreachable({ status })).toBe(true);
  });

  test.each([401, 403])("a %s really is 'not authenticated'", (status) => {
    expect(isServerUnreachable({ status })).toBe(false);
  });

  test("a healthy response is neither", () => {
    expect(isServerUnreachable({ status: 200 })).toBe(false);
    expect(isServerUnreachable({})).toBe(false);
    expect(isServerUnreachable()).toBe(false);
  });

  test("the timeout is short enough to beat the observed 60s gateway timeout", () => {
    expect(AUTH_TIMEOUT_MS).toBeLessThan(60000);
    expect(AUTH_TIMEOUT_MS).toBeGreaterThanOrEqual(5000);
  });
});

describe("ProtectedRoute wiring", () => {
  const app = fs.readFileSync(path.join(__dirname, "App.js"), "utf8");

  test("the auth request is actually aborted on the timeout", () => {
    expect(app).toMatch(/setTimeout\(\(\) => timeoutController\.abort\(\), AUTH_TIMEOUT_MS\)/);
    expect(app).toMatch(/signal: timeoutController\.signal/);
  });

  test("the slow onboarding check cannot hold the page either", () => {
    expect(app).toMatch(/onboardingController\.abort\(\), AUTH_TIMEOUT_MS/);
    expect(app).toMatch(/signal: onboardingController\.signal/);
  });

  test("an unreachable server never signs the student out or redirects", () => {
    // The early return is what keeps setIsAuthenticated(false) and
    // setRedirectTarget('/') out of reach on this path.
    expect(app).toMatch(/if \(!reachedServer\) \{[\s\S]{0,400}setUnreachable\(true\);[\s\S]{0,40}return;/);
  });

  test("the student is told what happened and given something to press", () => {
    expect(app).toContain('data-testid="protected-route-unreachable-state"');
    expect(app).toContain('data-testid="protected-route-retry"');
    expect(app).toContain("We couldn’t reach ChessGuru.");
    expect(app).toContain("You haven’t been signed out.");
    expect(app).toMatch(/setRetryToken\(\(n\) => n \+ 1\)/);
  });

  test("pressing retry actually re-runs the check", () => {
    // retryToken has to be a dependency of the effect, or the button is a
    // button that does nothing.
    expect(app).toMatch(/activationHubBypass, retryToken\]\)/);
  });
});
