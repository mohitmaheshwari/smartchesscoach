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

import {
  AUTH_ATTEMPT_TIMEOUTS_MS, AUTH_TIMEOUT_MS, isServerUnreachable, readSession,
} from "./lib/authReachability";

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

describe("readSession", () => {
  const ok = (body) => ({ ok: true, status: 200, json: () => Promise.resolve(body) });
  const status = (n) => ({ ok: false, status: n, json: () => Promise.resolve({}) });
  const html = () => ({ ok: true, status: 200, json: () => Promise.reject(new SyntaxError("Unexpected token <")) });
  const hang = (signal) => new Promise((_, reject) => {
    signal.addEventListener("abort", () => reject(new Error("aborted")));
  });

  test("one slow answer is tried again before anything is said (the 14 Dec false error)", async () => {
    const calls = [];
    const user = await readSession((signal) => {
      calls.push(1);
      return calls.length === 1 ? hang(signal) : Promise.resolve(ok({ user_id: "u1" }));
    }, [20, 20]);
    expect(user).toEqual({ signedIn: true, user: { user_id: "u1" } });
    expect(calls).toHaveLength(2);
  });

  test("a proxy page with a 200, then the real answer, is still signed in", async () => {
    let n = 0;
    const out = await readSession(() => Promise.resolve((n += 1) === 1 ? html() : ok({ user_id: "u1" })), [20, 20]);
    expect(out.signedIn).toBe(true);
  });

  test("a 401 is a sign-out at once, with no second try", async () => {
    let n = 0;
    expect(await readSession(() => { n += 1; return Promise.resolve(status(401)); }, [20, 20]))
      .toEqual({ signedIn: false });
    expect(n).toBe(1);
  });

  test("only when every attempt fails is the server called unreachable", async () => {
    await expect(readSession((signal) => hang(signal), [10, 10])).rejects.toMatchObject({ unreachable: true });
    await expect(readSession(() => Promise.resolve(status(504)), [10, 10])).rejects.toMatchObject({ unreachable: true });
  });

  test("both attempts together still beat the observed 60s gateway timeout", () => {
    expect(AUTH_ATTEMPT_TIMEOUTS_MS.reduce((a, b) => a + b, 0)).toBeLessThan(60000);
  });
});

describe("ProtectedRoute wiring", () => {
  const app = fs.readFileSync(path.join(__dirname, "App.js"), "utf8");

  test("the auth request goes through readSession, which aborts each attempt", () => {
    expect(app).toMatch(/readSession\(\(signal\) => fetch\(`\$\{API\}\/auth\/me`/);
    expect(app).toMatch(/\bsignal,\s/);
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
