/**
 * No installed package is faked as `{ virtual: true }` in one test file and as a
 * normal fake in another.
 *
 * Jest 27 keeps one module resolver per worker, and it caches the id it gives
 * "module X asks for package P". A virtual fake gives P a different id (the bare
 * name) from a normal fake (the real path). Whichever file reaches a shared
 * component first in a worker fixes that id for every later file there, so after
 * a virtual fake, a later normal fake of P is not seen by the component.
 * Which file comes first depends on how jest hands files to workers, so the tests
 * fail now and then, mostly late in a full run, and pass alone.
 *
 * 22 Dec 2026: Story.reply.test.jsx faked framer-motion as virtual. In a worker
 * that ran it first, MomentBoard got the real framer-motion in
 * MomentBoard.reducedMotion and Story.caption, saw no reduced motion, and started
 * on the position: the "progress2 flake" in every release recount. Reproduced
 * every time with those files in that order in one worker; never in the other order.
 *
 * Fakes of "@/..." paths and of packages that are not installed are not checked.
 *
 * PENDING: these packages are still faked both ways and are not cleaned up yet.
 * Their count of virtual fakes may only go down.
 */
const fs = require("fs");
const path = require("path");

const SRC = __dirname;
const PENDING = { "react-router-dom": 88, "lucide-react": 23, sonner: 5 };

function testFiles(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === "node_modules") continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...testFiles(full));
    else if (/\.test\.(js|jsx|ts|tsx)$/.test(entry.name)) out.push(full);
  }
  return out;
}

/** Every jest.mock("name", ...) call in the text, with whether it says virtual: true. */
function mocks(text) {
  const out = [];
  const start = /jest\.mock\(\s*["']([^"']+)["']/g;
  let m;
  while ((m = start.exec(text))) {
    let depth = 0;
    let j = m.index + "jest.mock".length;
    for (; j < text.length; j += 1) {
      if (text[j] === "(") depth += 1;
      else if (text[j] === ")" && --depth === 0) break;
    }
    const call = text.slice(m.index, j + 1);
    out.push({ name: m[1], virtual: /,\s*\{\s*virtual:\s*true\s*\}\s*\)$/.test(call) });
  }
  return out;
}

function installed(name) {
  if (name.startsWith(".") || name.startsWith("@/")) return false;
  try {
    require.resolve(name, { paths: [path.join(SRC, "..")] });
    return true;
  } catch {
    return false;
  }
}

test("no installed package is faked both as virtual and as normal", () => {
  const seen = {};
  for (const f of testFiles(SRC)) {
    if (path.basename(f) === path.basename(__filename)) continue;
    for (const { name, virtual } of mocks(fs.readFileSync(f, "utf8"))) {
      if (!installed(name)) continue;
      seen[name] = seen[name] || { virtual: [], plain: [] };
      seen[name][virtual ? "virtual" : "plain"].push(path.relative(SRC, f));
    }
  }
  const mixed = Object.keys(seen).filter((n) => seen[n].virtual.length && seen[n].plain.length);
  const offenders = mixed.filter((n) => !(n in PENDING)).map((n) => ({ name: n, virtual: seen[n].virtual }));
  expect(offenders).toEqual([]);
  for (const [name, most] of Object.entries(PENDING)) {
    const count = seen[name] ? seen[name].virtual.length : 0;
    expect({ name, count }).toEqual({ name, count: Math.min(count, most) });
  }
});

test("the scan sees a virtual fake when there is one", () => {
  const text = 'jest.mock("framer-motion", () => ({ a: (x) => x }), { virtual: true });\n'
    + 'jest.mock("chess.js", () => ({}));';
  expect(mocks(text)).toEqual([
    { name: "framer-motion", virtual: true },
    { name: "chess.js", virtual: false },
  ]);
  expect(installed("framer-motion")).toBe(true);
  expect(installed("not-a-real-package-xyz")).toBe(false);
});
