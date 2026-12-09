/**
 * How the page is allowed to talk (Mohit, 10 December 2026).
 *
 * Progress is a coach speaking to one student. It had drifted into a
 * measurement report: "What I have counted", "I can count it, but not call it
 * yet", "Only the last one counts as getting better". This reads the source of
 * the page and everything it draws, so none of that comes back by accident.
 */
const fs = require("fs");
const path = require("path");

const dir = path.join(__dirname, "../components/chessjourney");
const files = [
  path.join(__dirname, "UnifiedProgress.jsx"),
  ...fs.readdirSync(dir).filter((f) => /\.jsx?$/.test(f) && !/\.test\./.test(f)).map((f) => path.join(dir, f)),
];

// Only the words: comments may explain what went wrong, and code has its own names.
const words = (source) => source
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/^\s*\/\/.*$/gm, "")
  .replace(/\bhow_counted\b|data-testid=(?:"[^"]*"|\{[^}]*\})/g, "");

const BANNED = [
  /only the last one counts/i,
  /counts as getting better/i,
  /call it yet/i,
  /\bcalling it yet\b/i,
  /\bcounted\b/i,
  /everything i have/i,
  /opportunity rate/i,
  /\bmeasured?\b/i,
  /\bsample size\b/i,
  /statistic/i,
  /not enough games yet/i,
  /\bmastered\b/i,
  /\bcentipawn/i,
  /\bscore\b/i,
];

test("every file of the page is read", () => {
  expect(files.length).toBeGreaterThan(8);
});

test.each(files.map((f) => [path.basename(f), f]))("%s speaks like a coach", (_name, file) => {
  const text = words(fs.readFileSync(file, "utf8"));
  BANNED.forEach((phrase) => expect(text).not.toMatch(phrase));
});

test("the page is called Your Chess Journey and never shows a percentage", () => {
  const text = files.map((f) => words(fs.readFileSync(f, "utf8"))).join("\n");
  expect(text).toContain("Your Chess Journey");
  expect(text).not.toMatch(/\}%<|\d%</);
});

test("the old measurement components are gone", () => {
  expect(fs.existsSync(path.join(__dirname, "../components/progress/StudentProgress.jsx"))).toBe(false);
  expect(fs.existsSync(path.join(__dirname, "../components/progress/ProgressDetails.jsx"))).toBe(false);
});

test("Progress does not pick the lesson, and is behind no flag", () => {
  const text = files.map((f) => fs.readFileSync(f, "utf8")).join("\n");
  expect(text).not.toContain("trained_pattern");
  expect(text).not.toContain("/training/pattern/");
  expect(text).not.toContain("coach_pages");
  expect(text).toContain("/progress/student");
});
