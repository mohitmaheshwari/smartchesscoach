import fs from "fs";
import path from "path";
import { MOTIVATIONS } from "./coachingMotivations";
import { MOTIVATION_REPLIES, openingScene, readingState } from "./firstLesson";

jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });

test("every motivation has a reply", () => {
  expect(Object.keys(MOTIVATION_REPLIES).sort()).toEqual(MOTIVATIONS.map((m) => m.value).sort());
});

test.each([
  [{ status: "pending" }, "waiting"],
  [{ status: "processing" }, "reading"],
  [{ status: "processing", retry_count: 1 }, "retrying"],
  [{ status: "pending", retrying: true }, "retrying"],
  [{ status: "failed" }, "failed"],
  [{ status: "skipped" }, "failed"],
  [{ status: "analyzed" }, "ready"],
  [{ status: "completed" }, "ready"],
  [{ status: "not_analyzed" }, "waiting"],
  [null, "waiting"],
])("queue state %j is shown as %s", (status, shown) => {
  expect(readingState(status)).toBe(shown);
});

test.each([
  ["a new student", { needsOnboarding: true }, "meet"],
  ["a linked account, nowhere saved: never the form again", { needsOnboarding: true, hasAccount: true }, "resume"],
  ["half way", { needsOnboarding: true, saved: { scene: "moments" } }, "moments"],
  ["waiting on a game", { needsOnboarding: false, saved: { scene: "reading", gameId: "g" } }, "reading"],
  ["mid-discovery", { needsOnboarding: false, saved: { scene: "discovery", gameId: "g" } }, "discovery"],
  ["at the objective", { needsOnboarding: false, saved: { scene: "objective", gameId: "g" } }, "objective"],
  ["a discovery with no game", { needsOnboarding: true, saved: { scene: "discovery" } }, "resume"],
  ["reading with no game", { needsOnboarding: true, saved: { scene: "reading" } }, "resume"],
  ["an interrupted connect, games already in", { needsOnboarding: true, hasAccount: true, saved: null }, "resume"],
  ["nobody linked yet still meets the coach", { needsOnboarding: true, hasAccount: false }, "meet"],
  ["finished since, on another device", { needsOnboarding: false, finishedAt: "2026-12-10T00:00:00+00:00", saved: { scene: "reading", gameId: "g", at: 1000 } }, null],
  ["a new game, after finishing", { needsOnboarding: false, finishedAt: "2026-12-01T00:00:00+00:00", saved: { scene: "reading", gameId: "g", at: Date.parse("2026-12-10") } }, "reading"],
  ["finished", { needsOnboarding: false, saved: { scene: "why" } }, null],
  ["the games link", { needsOnboarding: false, startAt: "connect" }, "connect"],
])("%s", (_, given, scene) => {
  expect(openingScene(given)).toBe(scene);
});

test("the page is readable in either theme: its colours are its own", () => {
  const css = fs.readFileSync(path.join(process.cwd(), "src/styles/first-lesson.css"), "utf8");
  expect(css).toContain("color-scheme: light");
  expect(css).not.toMatch(/\.dark\b|var\(--(foreground|background|muted)/);
});
