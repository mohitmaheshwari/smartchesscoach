/**
 * The pawns of a position, on their own, and what they say.
 *
 * Every sentence is read straight off the squares: which files hold pawns and
 * which pawns attack each other. Nothing is judged good or bad.
 */
const FILES = "abcdefgh";

function grid(fen) {
  return String(fen || "")
    .split(" ")[0]
    .split("/")
    .map((row) => {
      const cells = [];
      for (const ch of row) {
        if (/\d/.test(ch)) for (let i = 0; i < Number(ch); i += 1) cells.push(null);
        else cells.push(ch);
      }
      return cells;
    });
}

/** The same position with only pawns and kings left on it. */
export function pawnsOnly(fen) {
  const rows = grid(fen).map((row) => {
    let out = "";
    let gap = 0;
    for (const cell of row) {
      if (cell && /[pk]/i.test(cell)) {
        out += (gap || "") + cell;
        gap = 0;
      } else gap += 1;
    }
    return out + (gap || "");
  });
  const side = String(fen || "").split(" ")[1] === "b" ? "b" : "w";
  return `${rows.join("/")} ${side} - - 0 1`;
}

const filesAre = (files) => {
  const names = files.map((f) => `${f}-file`);
  if (names.length === 1) return `The ${names[0]} is`;
  return `The ${names.slice(0, -1).join(", ")} and ${names[names.length - 1]} are`;
};

/**
 * @returns {{ fen, marks, lines }} marks are LichessBoard highlight marks.
 */
export function pawnShape(fen, side) {
  const rows = grid(fen);
  if (rows.length !== 8 || rows.some((r) => r.length !== 8)) return null;
  const at = (file, rank) => (rows[8 - rank] || [])[file];
  const square = (file, rank) => `${FILES[file]}${rank}`;
  const mine = side === "black" ? "p" : "P";
  const theirs = side === "black" ? "P" : "p";

  const touching = new Set();
  let pairs = 0;
  const open = [];
  const myOpen = [];
  let myCount = 0;
  let theirCount = 0;
  for (let f = 0; f < 8; f += 1) {
    let my = 0;
    let their = 0;
    for (let r = 1; r <= 8; r += 1) {
      const p = at(f, r);
      if (p === mine) my += 1;
      if (p === theirs) their += 1;
      if (p !== "P") continue;
      for (const df of [-1, 1]) {
        if (at(f + df, r + 1) === "p") {
          pairs += 1;
          touching.add(square(f, r));
          touching.add(square(f + df, r + 1));
        }
      }
    }
    myCount += my;
    theirCount += their;
    if (!my && !their) open.push(FILES[f]);
    else if (!my) myOpen.push(FILES[f]);
  }
  if (!myCount && !theirCount) return null;

  const lines = [];
  if (pairs) {
    lines.push(
      `${pairs === 1 ? "Two pawns are" : "Several pawns are"} attacking each other. Somebody must choose: take, push, or wait.`
    );
  }
  if (open.length) lines.push(`${filesAre(open)} open. Rooks like open files.`);
  else if (myOpen.length) {
    lines.push(`You have no pawn on the ${myOpen[0]}-file. That can be a road for your rook.`);
  }
  if (lines.length < 2 && myCount !== theirCount) {
    lines.push(
      myCount > theirCount
        ? "You have more pawns than your opponent right now."
        : "Your opponent has more pawns than you right now."
    );
  }
  if (!lines.length) lines.push("No file is open yet. The pieces have to work around the pawns.");

  const marks = [...touching].map((s) => ({ square: s, kind: "target" }));
  const road = open.length ? open : myOpen.slice(0, 1);
  for (const f of road) {
    for (let r = 1; r <= 8; r += 1) marks.push({ square: `${f}${r}`, kind: "path" });
  }
  return { fen: pawnsOnly(fen), marks, lines: lines.slice(0, 2) };
}
