/**
 * No request may say `${API}/api/`.
 *
 * `API` (App.js) already ends in /api, so `${API}/api/...` asks the server for
 * /api/api/..., which no backend route serves (server.py mounts each router
 * once, at /api). 16 Dec 2026: three calls did this -- the Game Review's
 * concept-test offer (on an error the card stays hidden) and two Academy
 * start reads. Not checked against the live nginx. Three more files kept their own
 * `const API = process.env.REACT_APP_BACKEND_URL || ""` (no /api), where
 * `${API}/api/` happened to be right; sitting next to the shared base, that
 * is how the doubled form spread. Their own base now ends in /api too.
 *
 * So two rules, read from the source:
 *   1. no file writes `${API}/api/`;
 *   2. no file defines its own API as the bare backend URL.
 */
const fs = require("fs");
const path = require("path");

const SRC = __dirname;
// ProbeSession.test.jsx only quotes the old bug in a comment.
const ALLOWED = new Set(["noDoubleApi.test.js", "ProbeSession.test.jsx"]);

function sourceFiles(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === "node_modules") continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...sourceFiles(full));
    else if (/\.(js|jsx|ts|tsx)$/.test(entry.name)) out.push(full);
  }
  return out;
}

const files = sourceFiles(SRC).filter((f) => !ALLOWED.has(path.basename(f)));

test("no request doubles the /api prefix", () => {
  const offenders = [];
  for (const f of files) {
    fs.readFileSync(f, "utf8").split("\n").forEach((line, i) => {
      if (line.includes("${API}/api/")) offenders.push(`${path.relative(SRC, f)}:${i + 1}`);
    });
  }
  expect(offenders).toEqual([]);
});

test("no file keeps its own API base without /api", () => {
  const bare = /const\s+API\s*=\s*process\.env\.REACT_APP_BACKEND_URL\s*\|\|\s*["']{2}\s*;/;
  const offenders = files
    .filter((f) => bare.test(fs.readFileSync(f, "utf8")))
    .map((f) => path.relative(SRC, f));
  expect(offenders).toEqual([]);
});
