/**
 * The room keeps asking where the review is, and never goes backwards.
 *
 * It used to ask 20 times at 3s -- about a minute -- and then stop for good,
 * leaving "Analysing your game..." on screen for as long as the student
 * stayed, whatever happened afterwards.
 *
 * Measured on Mohit's own game oywlkXd3 (2026-12-23): it ended at 07:53:53 and
 * the first read copy appeared at 07:54:45, so the button lit at about
 * fifty-five seconds of that sixty-second budget. The three live games before
 * it took longer than a minute to be read at all, so their cards sat dead.
 */
import { reviewWait, REVIEW_STOP_MS } from "./useLiveLichessGame";

describe("how often we ask where the review is", () => {
  it("asks every three seconds for the first minute, as it always did", () => {
    expect(reviewWait(0)).toBe(3000);
    expect(reviewWait(30000)).toBe(3000);
    expect(reviewWait(59999)).toBe(3000);
  });

  it("slows down after a minute, and again after three", () => {
    expect(reviewWait(60000)).toBe(5000);
    expect(reviewWait(179999)).toBe(5000);
    expect(reviewWait(180000)).toBe(15000);
    expect(reviewWait(9 * 60 * 1000)).toBe(15000);
  });

  it("never returns zero or a negative wait, which would be a spin loop", () => {
    for (let waited = 0; waited <= REVIEW_STOP_MS; waited += 7000) {
      expect(reviewWait(waited)).toBeGreaterThan(0);
    }
  });

  it("keeps looking far past the old one-minute cliff", () => {
    // The whole point: the old code stopped at ~60s. Mohit's game was ready
    // at ~55s, and the three before it were not.
    expect(REVIEW_STOP_MS).toBeGreaterThan(5 * 60 * 1000);
  });

  it("does stop eventually, rather than asking forever", () => {
    expect(REVIEW_STOP_MS).toBeLessThanOrEqual(15 * 60 * 1000);
  });

  it("asks a sane number of times over the whole wait", () => {
    let waited = 0;
    let asks = 0;
    while (waited < REVIEW_STOP_MS) {
      waited += reviewWait(waited);
      asks += 1;
    }
    // Enough to be prompt, few enough not to hammer the server for ten
    // minutes. The old code managed 20 and then abandoned the student.
    expect(asks).toBeGreaterThan(20);
    expect(asks).toBeLessThan(120);
  });
});
