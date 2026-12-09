/**
 * spokenChess -- turn move notation into words for the voice.
 *
 * Mohit, 2026-12-04: the voice must never say "B g 4". It says "bishop to g4",
 * "knight takes on d5", "castles". The text on screen keeps the notation; only
 * what is spoken changes.
 *
 * Rules:
 *   Bg4        -> bishop to g4
 *   Nxd5       -> knight takes on d5   ("knight to d5" when the sentence goes on
 *                                       "takes / took / captures ...", so it never
 *                                       says "takes" twice)
 *   e4         -> pawn to e4           (a bare square after "on", "to", "the" ...
 *                                       is a square, and stays a square)
 *   exd5       -> pawn takes on d5
 *   e8=Q       -> pawn to e8, promoting to a queen
 *   O-O / O-O-O -> castles short / castles long
 *   + and #    are not read out: the sentences already say "check" or "mate".
 *   ...b5      -> the dots are dropped
 */
const PIECE = { K: "king", Q: "queen", R: "rook", B: "bishop", N: "knight" };
const PROMO = { Q: "a queen", R: "a rook", B: "a bishop", N: "a knight" };

const SAN = /(?:\.\.\.)?\b(O-O-O|O-O|([KQRBN])([a-h]?[1-8]?)(x?)([a-h][1-8])|([a-h])(x)([a-h][1-8])(?:=([QRBN]))?|([a-h][1-8])(?:=([QRBN]))?)(?![\w-])[+#]?/g;
const SQUARE_WORDS = /\b(?:on|to|at|from|onto|the|square|of|towards|toward|via)\s+$/i;
const CAPTURE_NEXT = /^\s*,?\s*(?:(?:would|will|can|could|then|also)\s+)?(?:takes?|took|captures?|captured|grabs?|grabbed|wins?|won|eats?|ate)\b/i;

/**
 * The spoken text, and where each move named in it starts: for each move, its notation
 * (no dots, no + or #), its offset in the written text and in the spoken text, and
 * whether it was read as a square ("on e4") rather than a move.
 */
export function spokenChessParts(text) {
  if (!text) return { spoken: "", marks: [] };
  const marks = [];
  let delta = 0;
  const spoken = text.replace(SAN, (match, core, piece, _from, x, to, pFile, pX, pTo, pPromo, sq, sqPromo, offset, whole) => {
    const out = say(match, core, piece, x, to, pTo, pPromo, sq, sqPromo, offset, whole);
    marks.push({ san: core, raw: offset, spoken: offset + delta, square: out === sq && !sqPromo });
    delta += out.length - match.length;
    return out;
  });
  return { spoken, marks };
}

function say(match, core, piece, x, to, pTo, pPromo, sq, sqPromo, offset, whole) {
  const before = whole.slice(0, offset);
  const after = whole.slice(offset + match.length);
  const verbFollows = CAPTURE_NEXT.test(after);
  if (core === "O-O-O") return "castles long";
  if (core === "O-O") return "castles short";
  if (piece) {
    if (/\b(?:go|goes|went|move|moves|moved|come|comes|came)\s+to\s+$/i.test(before)) return to; // "must go to Kf1"
    return x && !verbFollows ? `${PIECE[piece]} takes on ${to}` : `${PIECE[piece]} to ${to}`;
  }
  if (sq && !sqPromo && /\b(?:push|pushes|pushed|pushing)\s+$/i.test(before)) return `the pawn to ${sq}`;
  if (pTo) {
    const base = verbFollows ? `pawn to ${pTo}` : `pawn takes on ${pTo}`;
    return pPromo ? `${base}, promoting to ${PROMO[pPromo]}` : base;
  }
  // A bare square: a square word before it means it is a square, not a move.
  if (!sqPromo && !match.startsWith("...") && SQUARE_WORDS.test(before)) return sq;
  return sqPromo ? `pawn to ${sq}, promoting to ${PROMO[sqPromo]}` : `pawn to ${sq}`;
}

export default function spokenChess(text) {
  return spokenChessParts(text).spoken;
}

const bare = (san) => (san || "").replace(/[+#]/g, "").replace(/^\.+/, "");

/**
 * Split what the coach says at the moves the board plays, so each move lands as the
 * voice names it (Mohit, 2026-12-09: "when coach says Bxe6, the move is already done
 * way back"). `sans` is the line on the board; this beat plays it from step `from` to
 * step `upto`. Returns chunks to speak in order; when a chunk starts, the board shows
 * its `step` (null = no change). A move the words never name plays with the next one
 * they do; moves after the last one named play after the voice ends.
 */
export function planSpokenBeat(text, sans, from, upto) {
  const { spoken, marks } = spokenChessParts(text);
  const cuts = [];
  let i = from;
  for (const m of marks) {
    if (i >= upto) break;
    if (m.square) continue;
    let j = i;
    while (j < upto && bare(sans[j]) !== bare(m.san)) j += 1;
    if (j < upto) {
      cuts.push({ at: m.spoken, step: j + 1 });
      i = j + 1;
    }
  }
  const chunks = [];
  let start = 0;
  let step = null;
  for (const c of cuts) {
    if (c.at > start) chunks.push({ text: spoken.slice(start, c.at), step });
    start = c.at;
    step = c.step;
  }
  chunks.push({ text: spoken.slice(start), step });
  return chunks.filter((c) => c.text.trim());
}
