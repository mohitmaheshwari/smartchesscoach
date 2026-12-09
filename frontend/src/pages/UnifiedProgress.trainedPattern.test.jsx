/**
 * Progress does not choose the lesson. It names what the coach is working on
 * and sends the student to Learn, which owns the route to it.
 */
const fs = require("fs");
const path = require("path");

const read = (file) => fs.readFileSync(path.join(__dirname, file), "utf8");
const source = [
  "UnifiedProgress.jsx",
  "../components/progress/StudentProgress.jsx",
  "../components/progress/ProgressDetails.jsx",
].map(read).join("\n");

test("Progress does not reconstruct a pattern-training route from weakness fields", () => {
  expect(source).not.toContain("trained_pattern");
  expect(source).not.toContain("/training/pattern/");
  expect(source).toContain("/progress/student");
  expect(source).toContain('to="/learn"');
});

test("Progress is behind no flag", () => {
  expect(read("UnifiedProgress.jsx")).not.toContain("coach_pages");
});
