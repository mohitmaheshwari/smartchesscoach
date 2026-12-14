// The tester (2026-12-14): the old review's guided moments called the
// opponent "his" ("His knight on f3 was attacking it"). We never know who
// the opponent is, so the coach never genders them: "their", "they", "them".
const fs = require("fs");
const path = require("path");

test("no text the student reads calls the opponent he, his or him", () => {
  const src = fs.readFileSync(path.join(__dirname, "ReflectFlow.jsx"), "utf8");
  const code = src.split("\n").filter((l) => !/^\s*(\/\/|\*|\/\*|\{\/\*)/.test(l.trim()));
  const literals = code.join("\n").match(/(["'`])(?:\\.|(?!\1)[^\\])*\1/g) || [];
  const gendered = literals.filter((s) => /\b(he|his|him|himself)\b/i.test(s));
  expect(gendered).toEqual([]);
});
