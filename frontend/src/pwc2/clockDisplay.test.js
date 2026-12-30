/**
 * The two clocks of an ordinary game, as the page draws them.
 *
 * The server owns the time; this only continues the last thing it said for
 * the side that is thinking. Two things are locked here: only the side to
 * move moves, and a wrong device clock changes nothing.
 */
import { clockSeconds, mmss } from "./clockDisplay";

const T0 = Date.parse("2026-12-30T12:00:00.000Z");

const session = (over = {}) => ({
  user_time_remaining: 300,
  coach_time_remaining: 280,
  clock_anchored_at: new Date(T0).toISOString(),
  server_now: new Date(T0).toISOString(),
  clock_ticking_for: "player",
  ...over,
});

describe("which clock moves", () => {
  test("the student's clock runs on the student's turn", () => {
    const c = clockSeconds(session(), T0 + 10_000, T0);
    expect(c.user).toBeCloseTo(290, 3);
    expect(c.coach).toBe(280);
  });

  test("the coach's clock runs on the coach's turn, and the student's does not", () => {
    // This is the whole point: the coach thinking must never cost the student.
    const c = clockSeconds(session({ clock_ticking_for: "coach" }), T0 + 10_000, T0);
    expect(c.coach).toBeCloseTo(270, 3);
    expect(c.user).toBe(300);
  });

  test("a finished game moves neither clock", () => {
    for (const ticking of [null, undefined, "", "nobody"]) {
      const c = clockSeconds(session({ clock_ticking_for: ticking }), T0 + 60_000, T0);
      expect(c.user).toBe(300);
      expect(c.coach).toBe(280);
      expect(c.ticking).toBeNull();
    }
  });
});

describe("the device's own clock is never trusted", () => {
  test("a device an hour fast shows the same time", () => {
    // Both halves of the sum are differences, so an absolute offset cancels.
    const wrong = T0 + 3_600_000;
    const c = clockSeconds(session(), wrong + 10_000, wrong);
    expect(c.user).toBeCloseTo(290, 3);
  });

  test("a device an hour slow shows the same time", () => {
    const wrong = T0 - 3_600_000;
    const c = clockSeconds(session(), wrong + 10_000, wrong);
    expect(c.user).toBeCloseTo(290, 3);
  });

  test("the gap the server already counted is included", () => {
    // The server answered 4s after the move; the page has been up 6s since.
    const c = clockSeconds(
      session({ server_now: new Date(T0 + 4000).toISOString() }),
      T0 + 6000, T0,
    );
    expect(c.user).toBeCloseTo(290, 3);
  });

  test("time cannot run backwards into extra seconds", () => {
    const c = clockSeconds(
      session({ server_now: new Date(T0 - 5000).toISOString() }),
      T0 - 5000, T0,
    );
    expect(c.user).toBe(300);
  });
});

describe("what it refuses to invent", () => {
  test("a clock floors at zero and never goes negative", () => {
    const c = clockSeconds(session({ user_time_remaining: 5 }), T0 + 600_000, T0);
    expect(c.user).toBe(0);
  });

  test("a clock already at zero stays at zero", () => {
    const c = clockSeconds(session({ user_time_remaining: 0 }), T0 + 10_000, T0);
    expect(c.user).toBe(0);
  });

  test("a negative stored clock is shown as zero, not as a negative", () => {
    const c = clockSeconds(session({ user_time_remaining: -9, clock_ticking_for: null }), T0, T0);
    expect(c.user).toBe(0);
  });

  test("missing timestamps fall back to the stored numbers", () => {
    const c = clockSeconds(
      session({ server_now: null, clock_anchored_at: null }), T0 + 10_000, T0,
    );
    // No server gap to add, but the device's own on-screen time still counts.
    expect(c.user).toBeCloseTo(290, 3);
  });

  test("junk values do not produce NaN on the screen", () => {
    const c = clockSeconds(
      { user_time_remaining: "abc", coach_time_remaining: null,
        clock_anchored_at: "nope", server_now: "nope", clock_ticking_for: "player" },
      T0 + 1000, T0,
    );
    expect(Number.isFinite(c.user)).toBe(true);
    expect(Number.isFinite(c.coach)).toBe(true);
  });

  test("no session at all still draws something", () => {
    const c = clockSeconds(undefined, T0, T0);
    expect(c.user).toBe(900);
    expect(c.coach).toBe(900);
    expect(c.ticking).toBeNull();
  });
});

describe("how it reads", () => {
  test.each([
    [300, "5:00"], [59, "0:59"], [9, "0:09"], [0, "0:00"], [3599, "59:59"],
  ])("%s seconds reads %s", (secs, text) => {
    expect(mmss(secs)).toBe(text);
  });

  test("a clock that ran out reads 0:00, not a blank and not a minus", () => {
    expect(mmss(-12)).toBe("0:00");
    expect(mmss(NaN)).toBe("0:00");
  });
});
