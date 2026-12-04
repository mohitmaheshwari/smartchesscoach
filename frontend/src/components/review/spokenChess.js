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

export default function spokenChess(text) {
  if (!text) return "";
  return text.replace(SAN, (match, core, piece, _from, x, to, pFile, pX, pTo, pPromo, sq, sqPromo, offset, whole) => {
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
  });
}
