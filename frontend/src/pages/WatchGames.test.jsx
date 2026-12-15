/**
 * The Watch list's dates (tester report 2026-12-14): a stored time showed raw on screen,
 * "2026-12-14T16:04:08.389920+00:00", because every dot was swapped for a dash.
 */
import { playedOn, readyIn } from "./WatchGames";

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/Layout", () => () => null, { virtual: true });
jest.mock("@/components/ui/button", () => ({ Button: () => null }), { virtual: true });
jest.mock("@/components/review/WatchWithCoach", () => ({ WatchOverlay: () => null }), { virtual: true });
jest.mock("@/components/review/watchPreparing", () => ({ timeLeft: () => "" }), { virtual: true });

const DAY = (y, m, d) => new Date(y, m - 1, d, 12).toLocaleDateString(undefined, { day: "numeric", month: "short" });

describe("playedOn", () => {
  it("reads a stored time with a long fraction of a second", () => {
    expect(playedOn("2026-12-14T16:04:08.389920+00:00")).toBe(
      new Date("2026-12-14T16:04:08.389Z").toLocaleDateString(undefined, { day: "numeric", month: "short" }));
  });

  it("reads a PGN date", () => {
    expect(playedOn("2026.12.14")).toBe(DAY(2026, 12, 14));
  });

  it("never shows a raw string it cannot read", () => {
    expect(playedOn("2026-12-14T16:04:08.389920+00:00")).not.toContain("T16");
    expect(playedOn("????.??.??")).toBe("");
    expect(playedOn(null)).toBe("");
  });
});

describe("readyIn", () => {
  it("says minutes, not seconds", () => {
    expect(readyIn(30)).toBe("Ready in under a minute");
    expect(readyIn(170)).toBe("Ready in about 3 minutes");
  });
});
