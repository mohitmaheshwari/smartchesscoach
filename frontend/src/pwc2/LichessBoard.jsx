import { useEffect, useLayoutEffect, useRef, useState, forwardRef, useImperativeHandle } from "react";
import { Chessground } from "chessground";
import { Chess } from "chess.js";
import { motion } from "framer-motion";
import { springPop, BOARD_PIECE_MS } from "@/lib/motion";
import "chessground/assets/chessground.base.css";
import "chessground/assets/chessground.brown.css";
import "chessground/assets/chessground.cburnett.css";
import BoardCoordinates from "@/components/BoardCoordinates";
import { useAudibleBoard } from "@/components/BoardSoundToggle";
import { playSound } from "@/lib/chessSounds";
import { boardArrived, boardGone, kindOfMove, playOnBoard, samePlacement, soundStep } from "@/lib/boardSound";

// A piece put back within this long of being played is a refused move.
const REFUSED_MS = 4000;

/**
 * Lichess Chessground Board Component
 * 
 * This uses the same board library as Lichess.org for:
 * - Better arrow rendering
 * - Smooth animations
 * - Move destinations highlighting
 * - Professional look and feel
 */
// Move classification icons (like Chess.com)
const CLASSIFICATION_ICONS = {
  brilliant:    { symbol: "Brilliant", bg: "bg-cyan-500",    text: "text-white" },
  best:         { symbol: "Best",     bg: "bg-emerald-500", text: "text-white" },
  excellent:    { symbol: "Excellent", bg: "bg-emerald-400", text: "text-white" },
  good:         { symbol: "Good",     bg: "bg-emerald-400", text: "text-white" },
  book:         { symbol: "Theory",   bg: "bg-blue-500",    text: "text-white" },
  inaccuracy:   { symbol: "Inaccuracy", bg: "bg-amber-400", text: "text-black" },
  mistake:      { symbol: "Mistake",  bg: "bg-orange-500",  text: "text-white" },
  blunder:      { symbol: "Blunder",  bg: "bg-red-500",     text: "text-white" },
  miss:         { symbol: "Miss",     bg: "bg-red-400",     text: "text-white" },
};

// ONE mapping from our [from, to, color, label] tuple to a chessground shape.
//
// There were two, and they had drifted. The INIT path handled paleGrey and
// paleGreen and (after 2026-10-07) the label; the UPDATE path -- the one that
// actually runs every time a card changes -- handled neither. It dropped the
// 4th tuple slot entirely and mapped both "amber" and "palegrey" to plain
// blue. So the numbered arrows never appeared and the playback colours were
// never right. Mohit 2026-10-08: "there is no number, it just starts showing
// up in sequence."
//
// Order matters: "palegreen" contains "green" and "palered" contains "red",
// so the pale variants are tested first.
// A palette chosen AGAINST this board, not inherited from chessground's.
//
// Mohit 2026-10-08: "i don't like the arrow colors, they suck really...
// some of them are almost matching board color, so sort of invisible."
//
// He is describing two measurable things. The board is #f0d9b5 / #b58863 --
// warm tan both -- and chessground's defaults are picked for a different one.
// Worse, the whole .cg-shapes layer carries opacity 0.6, which multiplies:
//
//     paleGrey  #4a4a4a x 0.35 x 0.6 = 0.21 effective   -> invisible
//     yellow    #e68f00 x 1.00 x 0.6 = 0.60 orange-on-tan, nearly the same hue
//     blue      #003088 x 1.00 x 0.6 = muddy navy
//
// These were picked by measuring WCAG contrast against both square colours,
// after a first attempt picked by eye got it backwards. Brightening the blue
// to #1558d6 LOWERED contrast from 8.6:1 to 4.5:1, because a light tan board
// is bright and bright ink sits closer to it. On a light board, dark ink wins.
//
//     colour              light   dark    worst
//     navy    #06205c     11.2    4.9     4.9    mover's moves
//     black   #2b2b2b     10.3    4.5     4.5    their replies
//     crimson #6b0a22      9.0    3.9     3.9    the move playing now
//     green   #07451a      8.2    3.6     3.6    the payoff
//     --- for comparison ---
//     orange  #e68f00      1.8    1.2     1.2    what was there before
//
// Orange is gone outright: at 1.2:1 against a dark square it is the board's
// own hue, which is exactly what Mohit saw. The payoff green has the weakest
// ratio of the four, so it carries the thickest line to make up for it, and
// the replies are deliberately thinner and softer -- they are context, not
// the point.
const ENGINE_LINE_BRUSHES = {
  lineMover:  { key: "elm", color: "#06205c", opacity: 1.0, lineWidth: 11 },
  lineReply:  { key: "elr", color: "#2b2b2b", opacity: 0.6, lineWidth: 9 },
  linePayoff: { key: "elp", color: "#07451a", opacity: 1.0, lineWidth: 13 },
  lineLive:   { key: "ell", color: "#6b0a22", opacity: 1.0, lineWidth: 12 },
  // The material you LOSE at the end of their line. Thicker than lineLive so
  // the point of the line is still findable when every arrow in it is red.
  lineLost:   { key: "elo", color: "#8c0b2b", opacity: 1.0, lineWidth: 14 },
};

// Our colour tokens -> the vivid brushes. Same meanings, legible paint.
const VIVID_BRUSH_BY_TOKEN = {
  blue: "lineMover",
  palegrey: "lineReply",
  palegray: "lineReply",
  green: "linePayoff",
  amber: "lineLive",
  yellow: "lineLive",
  // A punishment line is the opponent's plan: their moves are the threat,
  // their last move is what it costs you. Both red, so neither can read as
  // something you are meant to play. `red` had no vivid mapping and fell back
  // to chessground's bright default, which is the one colour in the panel
  // that did not match the rest of the palette.
  red: "lineLive",
  darkred: "lineLost",
};

const chessgroundBrushFor = (color) => {
  if (!color) return "blue";
  const c = String(color).toLowerCase();
  if (c.includes("palegreen")) return "paleGreen";
  if (c.includes("palegrey") || c.includes("palegray")) return "paleGrey";
  if (c.includes("paleblue")) return "paleBlue";
  if (c.includes("palered")) return "paleRed";
  if (c.includes("yellow") || c.includes("amber") || c.includes("255, 200")) return "yellow";
  if (c.includes("red") || c.includes("239")) return "red";
  if (c.includes("green") || c.includes("34,") || c.includes("200, 83")) return "green";
  return "blue";
};

// chessground's own palette, copied from chessground/src/state.ts. Needed
// because passing a `brushes` object REPLACES the defaults rather than
// extending them -- and passing `undefined` wipes them entirely.
//
// Mohit 2026-10-10 saw "Cannot read properties of undefined (reading 'red')"
// on /admin/geometry-gaps. I had written
//     brushes: vividArrows ? ENGINE_LINE_BRUSHES : undefined
// so every board that does NOT ask for the engine-line palette -- which is
// every admin page -- handed chessground `brushes: undefined`, and the first
// arrow coloured "red" crashed the render. React unmounted the tree and the
// page went blank. The engine-line path survived only because its tokens
// happen to map into ENGINE_LINE_BRUSHES; a plain "green" arrow there would
// have crashed too, so this was never a two-page bug.
const CHESSGROUND_DEFAULT_BRUSHES = {
  green:     { key: "g",      color: "#15781B", opacity: 1,    lineWidth: 10 },
  red:       { key: "r",      color: "#882020", opacity: 1,    lineWidth: 10 },
  blue:      { key: "b",      color: "#003088", opacity: 1,    lineWidth: 10 },
  yellow:    { key: "y",      color: "#e68f00", opacity: 1,    lineWidth: 10 },
  paleBlue:  { key: "pb",     color: "#003088", opacity: 0.4,  lineWidth: 15 },
  paleGreen: { key: "pg",     color: "#15781B", opacity: 0.4,  lineWidth: 15 },
  paleRed:   { key: "pr",     color: "#882020", opacity: 0.4,  lineWidth: 15 },
  paleGrey:  { key: "pgr",    color: "#4a4a4a", opacity: 0.35, lineWidth: 15 },
  purple:    { key: "purple", color: "#68217a", opacity: 0.65, lineWidth: 10 },
};

// Always a full set. The engine-line brushes are ADDED to the defaults,
// never swapped in for them.
const BOARD_BRUSHES = {
  ...CHESSGROUND_DEFAULT_BRUSHES,
  ...ENGINE_LINE_BRUSHES,
};

// A 4th tuple slot carries an order number, drawn on the arrow itself.
// chessground 9.2 positions labels along the line and slots them so they do
// not collide, so a five-arrow plan reads 1 2 3 4 5 in place.
// A square painted red, for "this piece is gone". chessground 9.2 has no
// customHighlights, but a shape may carry customSvg, and a 100x100 rect in
// its 0-100 viewBox fills exactly one square. Mohit 2026-10-08: "the piece
// that is under attack should have a red background or something, so we see
// that this is gone".
const LOST_PIECE_SQUARE_SVG =
  '<rect width="100" height="100" fill="#c0262d" opacity="0.42" />';

const chessgroundLostSquareShape = (square) => ({
  orig: square,
  customSvg: { html: LOST_PIECE_SQUARE_SVG, center: "orig" },
});

// Lesson marks, passed as highlights: [{ square, kind }]. A dot like a legal-move
// dot for a square found, a filled square for a piece picked up.
const SQUARE_MARK_SVG = {
  found: '<circle cx="50" cy="50" r="15" fill="#14281c" opacity="0.62" />',
  answer: '<circle cx="50" cy="50" r="17" fill="#1f7a4d" opacity="0.95" />',
  picked: '<rect width="100" height="100" fill="#d8a72c" opacity="0.6" />',
  target: '<rect x="5" y="5" width="90" height="90" rx="6" fill="none" stroke="#1558d6" stroke-width="7" />',
  // Tap reflection (coachplan/ReflectFlow): the move being talked about, a
  // square on the line a piece travels, and a square a piece can land on that
  // holds a piece (lichess draws that as a corner ring, not a dot).
  last: '<rect width="100" height="100" fill="#9bc700" opacity="0.41" />',
  path: '<rect width="100" height="100" fill="#e0a526" opacity="0.32" />',
  occ: '<circle cx="50" cy="50" r="44" fill="none" stroke="#14281c" stroke-width="9" opacity="0.5" />',
};

const chessgroundMarkShape = (mark) => {
  const square = typeof mark === "string" ? mark : mark && mark.square;
  if (!square) return null;
  const html = SQUARE_MARK_SVG[mark.kind];
  return html ? { orig: square, customSvg: { html, center: "orig" } } : chessgroundLostSquareShape(square);
};

const chessgroundShapeFor = ([from, to, color, label], vivid = false) => {
  const token = String(color || "").toLowerCase();
  const brush = vivid && VIVID_BRUSH_BY_TOKEN[token]
    ? VIVID_BRUSH_BY_TOKEN[token]
    : chessgroundBrushFor(color);
  const shape = { orig: from, dest: to, brush };
  if (label !== undefined && label !== null && label !== "") {
    shape.label = { text: String(label) };
  }
  return shape;
};

// chess.js refuses a position with no kings. Rules lessons need them (a lone
// rook on an empty board); those boards are tapped, never moved on by chess.js.
const chessFor = (fen) => {
  try { return new Chess(fen); } catch { return new Chess(fen, { skipValidation: true }); }
};

/** Does this drag promote? chess.js's own move list answers, so the rules do. */
const isPromotion = (chess, orig, dest) => {
  try {
    return chess
      .moves({ square: orig, verbose: true })
      .some((m) => m.to === dest && m.promotion);
  } catch (e) {
    return false;
  }
};

// The four a pawn may become, best first. A student who wants a queen is one
// tap away, the way they are on Lichess.
const PROMOTION_PIECES = [
  { piece: "q", white: "\u2655", black: "\u265b", name: "Queen" },
  { piece: "r", white: "\u2656", black: "\u265c", name: "Rook" },
  { piece: "b", white: "\u2657", black: "\u265d", name: "Bishop" },
  { piece: "n", white: "\u2658", black: "\u265e", name: "Knight" },
];

const LichessBoard = forwardRef(({
  fen: fenProp = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
  orientation = "white",
  onMove,
  onSquareClick,
  interactive = true,
  selectionOnly = false,
  showDests = true,
  arrows = [],
  vividArrows = false,   // engine-line palette; see ENGINE_LINE_BRUSHES
  circles = [],  // [[square, color], ...] — chessground circle-shape on given squares
  highlights = [],
  lastMove = null,
  viewOnly = false,
  planMode = false,
  movableColor = null,
  // Premove, OFF everywhere unless a surface opts in. Set it to the student's
  // own colour and chessground does the rest: on their turn a drag is a move,
  // on the opponent's turn the same drag queues a premove. Verified in
  // chessground 9.2.1 dist/board.js:216-241 -- `isMovable` needs
  // turnColor === piece.color, so this can NEVER let a real move be made out
  // of turn, and `isPremovable` needs turnColor !== piece.color, so a premove
  // can only be your own piece on their clock.
  premoveColor = null,
  onPremoveSet = null,     // (orig, dest) => void, when one is queued
  onPremoveUnset = null,   // () => void, when it is cleared
  moveClassification = null, // { square: "e4", type: "blunder" | "best" | "mistake" | ... }
  showCoordinates = true,    // file letters a-h + rank numbers 1-8 overlay (Parth req 2026-06-03)
  squareTags = false,        // learner boards: every square named on a small tag, at every size
  // Chessground's own edge coordinates (a-h along the bottom, 1-8 up the
  // side), as every chess site shows them. Default OFF so no existing board
  // changes: the per-square BoardCoordinates overlay above is a different
  // thing, for reading annotations off a review board, and it labels all 64
  // squares, which is clutter on a board you are actually playing on.
  edgeCoordinates = false,
  // Hard kill-switch for arrows/circles — every caller (props, the imperative
  // drawArrows/highlightSquares handle, the initial chessground config) is
  // forced empty when true. This is the ONE place that guarantees no coaching
  // shape can ever appear, regardless of which of the many call sites upstream
  // (geometry overlay, candidate-move overlay, chat suggestions, prediction
  // reveals, teaching arrows...) forgot to check the caller's own game mode.
  disableArrows = false,
  sound = true,    // false: a decorative board, always silent
  result = null,   // "correct" | "wrong": the page has judged the answer; heard when it changes
  // Let the student pick the promotion piece, OFF unless a surface opts in.
  // Off, every board behaves exactly as before: a pawn reaching the last rank
  // becomes a queen without being asked. On, the four pieces stand over the
  // square and nothing is played until one is chosen.
  promotionChoice = false,
}, ref) => {
  // Ensure fen is never null/undefined
  const fen = fenProp || "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
  
  const hostRef = useRef(null);
  const boardRef = useRef(null);
  const groundRef = useRef(null);
  const chessRef = useRef(chessFor(fen));
  // v78.3 — in-flight variation playback timer ref. Used by
  // playVariation/cancelVariation in the imperative handle below.
  const variationTimerRef = useRef(null);
  const initializationPropsRef = useRef(null);
  initializationPropsRef.current = {
    fen,
    interactive,
    viewOnly,
    showDests,
    orientation,
    arrows,
  };

  // ── Sound (lib/boardSound.js). soundedFenRef is the position last heard, so a
  // move is heard once: at the drop, and not again when the page catches up.
  const soundedFenRef = useRef(fen);
  const ownMoveRef = useRef(null); // the player's last move here: { before, after, at }
  const soundOnRef = useRef(sound);
  soundOnRef.current = sound;
  const hearPosition = (newFen) => {
    const from = soundedFenRef.current;
    soundedFenRef.current = newFen;
    if (!soundOnRef.current || samePlacement(from, newFen)) return;
    const own = ownMoveRef.current;
    ownMoveRef.current = null;
    if (own && Date.now() - own.at < REFUSED_MS
        && samePlacement(from, own.after) && samePlacement(newFen, own.before)) {
      playOnBoard("snapback", newFen);
      return;
    }
    soundStep(from, newFen);
  };
  useAudibleBoard(sound);
  useEffect(() => {
    if (soundOnRef.current) boardArrived(soundedFenRef.current);
    return () => { if (soundOnRef.current) boardGone(soundedFenRef.current); };
  }, []);
  const prevResultRef = useRef(result);
  useEffect(() => {
    if (prevResultRef.current === result) return;
    prevResultRef.current = result;
    if (sound && (result === "correct" || result === "wrong")) playSound(result);
  }, [result, sound]);

  // Expose methods via ref
  useImperativeHandle(ref, () => ({
    // Play the queued premove, if there is one and it is legal now. Returns
    // false when there was none or it died with the opponent's move, and
    // clears it either way -- chessground's own api.js:40.
    playPremove: () => Boolean(groundRef.current && groundRef.current.playPremove()),
    cancelPremove: () => { if (groundRef.current) groundRef.current.cancelPremove(); },
    setPosition: (newFen) => {
      if (groundRef.current) {
        hearPosition(newFen);
        chessRef.current = chessFor(newFen);
        groundRef.current.set({
          fen: newFen,
          turnColor: getTurnColor(newFen),
          movable: {
            dests: interactive ? getMovableDests(chessRef.current) : new Map(),
          },
        });
      }
    },
    drawArrows: (arrowList) => {
      if (disableArrows) return;
      if (groundRef.current) {
        // Convert to chessground format: [brush, orig, dest]
        const shapes = arrowList.map(([from, to, color]) => ({
          orig: from,
          dest: to,
          brush: color?.includes("green") ? "green" : color?.includes("red") ? "red" : "blue",
        }));
        groundRef.current.setAutoShapes(shapes);
      }
    },
    clearArrows: () => {
      if (groundRef.current) {
        groundRef.current.setAutoShapes([]);
      }
    },
    highlightSquares: (squares) => {
      if (disableArrows) return;
      if (groundRef.current) {
        const shapes = squares.map(sq => ({
          orig: sq,
          brush: "yellow",
        }));
        groundRef.current.setAutoShapes(shapes);
      }
    },
    getGround: () => groundRef.current,
    // v78.3 (2026-05-24) — Mohit: "Play this line" button missing on
    // /lab page (which uses LichessBoard via GameDecryptionV5). Port
    // the playVariation imperative method from ChessBoardViewer so
    // GameDecryptionV5 can drive board animation through engine PV
    // or trap_line. 2-second step delay, cancel-on-next-setPosition.
    playVariation: (startFen, movesArray, options = {}) => {
      if (!startFen || !movesArray || movesArray.length === 0) return;
      const { onStep, onComplete, stepDelayMs = 2000 } = options;
      // Cancel any in-flight playback
      if (variationTimerRef.current) {
        clearTimeout(variationTimerRef.current);
        variationTimerRef.current = null;
      }
      try {
        const tempChess = new Chess(startFen);
        const fens = [startFen];
        const moves = [];
        for (const moveStr of movesArray) {
          const mv = tempChess.move(moveStr);
          if (mv) {
            fens.push(tempChess.fen());
            moves.push({ from: mv.from, to: mv.to, san: mv.san });
          }
        }
        if (!moves.length || !groundRef.current) return;
        // Snap to the start position (a jump, so silent)
        soundedFenRef.current = fens[0];
        chessRef.current = new Chess(fens[0]);
        groundRef.current.set({
          fen: fens[0],
          turnColor: getTurnColor(fens[0]),
          lastMove: undefined,
        });
        if (typeof onStep === "function") onStep(-1, null);
        let idx = 0;
        const playNext = () => {
          variationTimerRef.current = null;
          if (idx >= moves.length || !groundRef.current) return;
          chessRef.current = new Chess(fens[idx + 1]);
          hearPosition(fens[idx + 1]);
          groundRef.current.set({
            fen: fens[idx + 1],
            turnColor: getTurnColor(fens[idx + 1]),
            lastMove: [moves[idx].from, moves[idx].to],
          });
          if (typeof onStep === "function") onStep(idx, moves[idx]);
          idx++;
          if (idx < moves.length) {
            variationTimerRef.current = setTimeout(playNext, stepDelayMs);
          } else if (typeof onComplete === "function") {
            onComplete();
          }
        };
        variationTimerRef.current = setTimeout(playNext, 400);
      } catch (e) {
        console.error("LichessBoard.playVariation failed:", e);
      }
    },
    cancelVariation: () => {
      if (variationTimerRef.current) {
        clearTimeout(variationTimerRef.current);
        variationTimerRef.current = null;
      }
    },
  }));


  // Get turn color from FEN
  const getTurnColor = (fenStr) => {
    if (!fenStr || typeof fenStr !== 'string') return "white";
    return fenStr.includes(" w ") ? "white" : "black";
  };

  // Get legal moves for chessground
  const getMovableDests = (chess) => {
    const dests = new Map();
    const moves = chess.moves({ verbose: true });
    
    for (const move of moves) {
      const from = move.from;
      const to = move.to;
      
      if (dests.has(from)) {
        dests.get(from).push(to);
      } else {
        dests.set(from, [to]);
      }
    }
    
    return dests;
  };

  // Get ALL possible moves for both colors (for plan mode)
  const getAllPossibleDests = (chess) => {
    const dests = new Map();
    
    // Get current turn's moves
    const currentMoves = chess.moves({ verbose: true });
    for (const move of currentMoves) {
      if (dests.has(move.from)) {
        dests.get(move.from).push(move.to);
      } else {
        dests.set(move.from, [move.to]);
      }
    }
    
    // Also add opposite color's moves by switching turn
    const fenStr = chess.fen();
    if (!fenStr) return dests;
    const parts = fenStr.split(' ');
    parts[1] = parts[1] === 'w' ? 'b' : 'w'; // Switch turn
    try {
      const tempChess = new Chess(parts.join(' '));
      const oppMoves = tempChess.moves({ verbose: true });
      for (const move of oppMoves) {
        if (dests.has(move.from)) {
          if (!dests.get(move.from).includes(move.to)) {
            dests.get(move.from).push(move.to);
          }
        } else {
          dests.set(move.from, [move.to]);
        }
      }
    } catch (e) {
      // If switching turns creates invalid position (e.g., king in check), ignore
      console.warn("Could not get opposite color moves:", e);
    }
    
    return dests;
  };

  // Get moves for a specific color (regardless of whose turn it is)
  const getMovesForColor = (chess, color) => {
    const dests = new Map();
    const currentTurn = chess.turn(); // 'w' or 'b'
    const targetTurn = color === 'white' ? 'w' : 'b';
    
    let tempChess = chess;
    
    // If it's not the target color's turn, switch it temporarily
    if (currentTurn !== targetTurn) {
      const currentFen = chess.fen();
      if (!currentFen) return dests;
      const parts = currentFen.split(' ');
      parts[1] = targetTurn;
      try {
        tempChess = new Chess(parts.join(' '));
      } catch (e) {
        console.warn("Could not switch turn for color:", e);
        return dests;
      }
    }
    
    const moves = tempChess.moves({ verbose: true });
    for (const move of moves) {
      if (dests.has(move.from)) {
        dests.get(move.from).push(move.to);
      } else {
        dests.set(move.from, [move.to]);
      }
    }
    
    return dests;
  };

  // The promotion the student has not answered yet: {orig, dest, white}. The
  // four pieces stand over the square and the board waits. Nothing is sent and
  // nothing is committed to our own chess.js until one is picked, so a student
  // who changes their mind has not moved.
  const [promotionAsk, setPromotionAsk] = useState(null);
  const promotionChoiceRef = useRef(promotionChoice);
  promotionChoiceRef.current = promotionChoice;

  /** One path for a move made on the board: a drag, or a promotion picked. */
  const playFromBoard = (orig, dest, promotion) => {
    const currentOnMove = onMoveRef.current;
    if (!currentOnMove) return;
    const chess = chessRef.current;
    const fenBefore = chess.fen();

    // Ask before taking the pawn off the board. chess.js's own move list says
    // whether this move promotes -- cheaper to read than rank, colour and turn
    // separately, and it cannot disagree with the rules.
    if (!promotion && promotionChoiceRef.current && isPromotion(chess, orig, dest)) {
      setPromotionAsk({ orig, dest, white: chess.turn() === "w" });
      // The pawn goes back to its own square until a piece is picked: the
      // board must not show a move that has not been made.
      if (groundRef.current) groundRef.current.set({ fen: fenBefore });
      return;
    }
    let move = null;

    // Try to make the move normally
    try {
      move = chess.move({ from: orig, to: dest, promotion: promotion || "q" });
    } catch (e) {
      // If move fails (wrong turn), try switching turn in plan mode
      if (planMode) {
        const currentFen = chess.fen();
        if (currentFen) {
          const parts = currentFen.split(' ');
          parts[1] = parts[1] === 'w' ? 'b' : 'w';
          try {
            chessRef.current = new Chess(parts.join(' '));
            move = chessRef.current.move({ from: orig, to: dest, promotion: promotion || "q" });
          } catch (e2) {
            console.warn("Could not make move in plan mode:", e2);
          }
        }
      }
    }

    if (move) {
      const fenAfter = chessRef.current.fen();
      ownMoveRef.current = { before: fenBefore, after: fenAfter, at: Date.now() };
      soundedFenRef.current = fenAfter;
      if (soundOnRef.current) playOnBoard(kindOfMove(move, chessRef.current), fenAfter);
      currentOnMove({
        from: orig,
        to: dest,
        san: move.san,
        fen: chessRef.current.fen(),
        isCapture: move.captured !== undefined,
        isCheck: chessRef.current.inCheck(),
        isCheckmate: chessRef.current.isCheckmate(),
        // The caller turns the move into UCI, and without this it cannot: a
        // promotion needs its fifth letter or Lichess refuses the move.
        promotion: move.promotion || null,
      });

      // Update board state - in plan mode, show moves for both colors
      const newDests = planMode
        ? getAllPossibleDests(chessRef.current)
        : getMovableDests(chessRef.current);

      if (groundRef.current) {
        groundRef.current.set({
          fen: chessRef.current.fen(),
          turnColor: getTurnColor(chessRef.current.fen()),
          movable: {
            dests: newDests,
          },
          lastMove: [orig, dest],
        });
      }
    } else {
      // Invalid move - reset position
      if (soundOnRef.current) playOnBoard("snapback", chess.fen());
      if (groundRef.current) groundRef.current.set({ fen: chess.fen() });
    }
  };
  const playFromBoardRef = useRef(playFromBoard);
  playFromBoardRef.current = playFromBoard;

  // Use ref for onMove to avoid recreating the board when callback changes
  const onMoveRef = useRef(onMove);
  const onPremoveSetRef = useRef(onPremoveSet);
  const onPremoveUnsetRef = useRef(onPremoveUnset);
  onPremoveSetRef.current = onPremoveSet;
  onPremoveUnsetRef.current = onPremoveUnset;
  const onSquareClickRef = useRef(onSquareClick);
  useEffect(() => {
    onMoveRef.current = onMove;
  }, [onMove]);
  useEffect(() => {
    onSquareClickRef.current = onSquareClick;
  }, [onSquareClick]);
  
  // Key to force re-creation when interactivity changes
  const shouldBeInteractive = selectionOnly || planMode || movableColor || premoveColor || (interactive && !viewOnly);
  
  // Initialize and recreate chessground when interactivity mode changes
  useEffect(() => {
    const { fen, interactive, viewOnly, showDests, orientation, arrows } = initializationPropsRef.current;
    // Destroy existing instance
    if (groundRef.current) {
      groundRef.current.destroy();
      groundRef.current = null;
    }
    
    if (boardRef.current) {
      chessRef.current = chessFor(fen);
      
      // Calculate movable destinations based on mode. showDests hides only the
      // dots: without dests chessground refuses every move.
      let dests = new Map();
      if (shouldBeInteractive) {
        if (movableColor) {
          // Only show moves for the specified color
          dests = getMovesForColor(chessRef.current, movableColor);
        } else if (planMode) {
          // Plan mode: show moves for both colors
          dests = getAllPossibleDests(chessRef.current);
        } else {
          // Normal mode: only current turn's moves
          dests = getMovableDests(chessRef.current);
        }
      }
      
      console.log("LichessBoard dests check:", "size=" + dests.size, "movableColor=" + movableColor);
      
      console.log("LichessBoard creating instance:", { 
        shouldBeInteractive, planMode, interactive, viewOnly, movableColor,
        fen: fen?.substring(0, 50)
      });
      
      groundRef.current = Chessground(boardRef.current, {
        fen: fen,
        orientation: orientation,
        turnColor: getTurnColor(fen),
        viewOnly: !shouldBeInteractive,
        // Tester reported file letters (a-h) overlapping the bottom-rank
        // pieces and rank numbers (1-8) overlapping the a-file pieces.
        // Chessground's default in-square coordinate rendering collided
        // with our piece set's full-square footprint. Disable in-square
        // coords here and render labels outside the board via CSS
        // (see App.css cg-wrap-with-coords block).
        coordinates: edgeCoordinates,
        events: {
          select: (key) => {
            console.log("LichessBoard square selected:", key);
            if (onSquareClickRef.current) onSquareClickRef.current(key);
          }
        },
        movable: {
          free: false,
          color: shouldBeInteractive && !selectionOnly ? (movableColor || (planMode ? "both" : getTurnColor(fen))) : undefined,
          dests: selectionOnly ? new Map() : dests,
          showDests: showDests && shouldBeInteractive && !selectionOnly,
          events: {
            after: (orig, dest, metadata) => {
              console.log("LichessBoard movable.events.after:", { orig, dest, metadata });
              // Through a ref on purpose. Naming the handler itself here would
              // put it in this effect's dependency list, and the board is
              // destroyed and rebuilt whenever those change -- which is how a
              // queued premove used to be thrown away (premove test, 21 Dec).
              playFromBoardRef.current(orig, dest);
            }
          }
        },
        draggable: {
          enabled: shouldBeInteractive && !selectionOnly,
          showGhost: true,
          // No auto-cancel timeout
          distance: 3,
        },
        selectable: {
          enabled: shouldBeInteractive,
        },
        highlight: {
          lastMove: true,
          check: true,
        },
        animation: {
          enabled: true,
          // Locked piece-slide timing (motion.js BOARD_PIECE_MS = 200ms).
          duration: BOARD_PIECE_MS,
        },
        premovable: {
          enabled: Boolean(premoveColor),
          showDests: true,
          castle: true,
          events: {
            set: (orig, dest) => {
              if (onPremoveSetRef.current) onPremoveSetRef.current(orig, dest);
            },
            unset: () => {
              if (onPremoveUnsetRef.current) onPremoveUnsetRef.current();
            },
          },
        },
        predroppable: {
          enabled: false,
        },
        drawable: {
          enabled: true,
          visible: true,
          brushes: BOARD_BRUSHES,
          autoShapes:
            !disableArrows && arrows.length > 0
              ? arrows.map((a) => chessgroundShapeFor(a, vividArrows))
              : [],
        },
      });
    }

    // A piece dragged to a square it cannot go to: chessground puts it back
    // without an event, so look just before it lets go.
    const onDrop = () => {
      const drag = groundRef.current?.state?.draggable?.current;
      if (!soundOnRef.current || !drag?.started || drag.newPiece) return;
      const over = groundRef.current.getKeyAtDomPos?.(drag.pos);
      const allowed = groundRef.current.state.movable?.dests?.get(drag.orig) || [];
      if (over && over !== drag.orig && !allowed.includes(over)) {
        playOnBoard("snapback", chessRef.current.fen());
      }
    };
    const DROPS = ["mouseup", "touchend"];
    DROPS.forEach((type) => document.addEventListener(type, onDrop, true));

    return () => {
      DROPS.forEach((type) => document.removeEventListener(type, onDrop, true));
      if (groundRef.current) {
        groundRef.current.destroy();
        groundRef.current = null;
      }
    };
  }, [shouldBeInteractive, planMode, movableColor, premoveColor, selectionOnly, disableArrows]);  // Re-create only when interactivity mode changes

  // Track the previous fen to detect if we need to update it
  const prevFenRef = useRef(fen);
  const prevInteractiveRef = useRef(interactive);
  const prevViewOnlyRef = useRef(viewOnly);
  const prevPlanModeRef = useRef(planMode);
  const prevShowDestsRef = useRef(showDests);
  const prevMovableColorRef = useRef(movableColor);
  
  // Update position when fen changes AND update interactivity
  // Combined effect to avoid race conditions between fen updates and interactivity changes
  useEffect(() => {
    if (groundRef.current) {
      const shouldBeInteractive = selectionOnly || planMode || movableColor || premoveColor || (interactive && !viewOnly);
      const fenChanged = prevFenRef.current !== fen;
      const interactivityChanged = prevInteractiveRef.current !== interactive || 
                                   prevViewOnlyRef.current !== viewOnly ||
                                   prevPlanModeRef.current !== planMode ||
                                   prevShowDestsRef.current !== showDests ||
                                   prevMovableColorRef.current !== movableColor;
      
      console.log("LichessBoard update effect:", {
        fenChanged,
        interactivityChanged,
        prevFen: prevFenRef.current?.substring(0, 30),
        newFen: fen?.substring(0, 30)
      });
      
      // If nothing changed, don't update the board (this preserves selection state)
      if (!fenChanged && !interactivityChanged && !lastMove) {
        return;  // Early return WITHOUT updating refs
      }
      
      // NOW update refs AFTER we know we're proceeding with the update
      prevFenRef.current = fen;
      prevInteractiveRef.current = interactive;
      prevViewOnlyRef.current = viewOnly;
      prevPlanModeRef.current = planMode;
      prevShowDestsRef.current = showDests;
      prevMovableColorRef.current = movableColor;
      
      // If nothing changed, don't update the board (this preserves selection state)
      if (!fenChanged && !interactivityChanged && !lastMove) {
        return;
      }
      
      // Update chess instance with current FEN only if FEN actually changed
      if (fenChanged) {
        try {
          if (fen) {
            chessRef.current = chessFor(fen);
          }
        } catch (e) {
          console.warn("Could not sync chess instance:", e);
        }
      }
      
      // For plan mode, get moves for BOTH colors
      // For normal mode, only get moves for current turn
      const dests = shouldBeInteractive && !selectionOnly
        ? (movableColor
          ? getMovesForColor(chessRef.current, movableColor)
          : planMode
            ? getAllPossibleDests(chessRef.current)
            : getMovableDests(chessRef.current))
        : new Map();
      
      // Build config - only include properties that need updating
      const config = {};
      
      // Set fen if it changed OR if interactivity changed (board may need FEN re-applied)
      if (fenChanged || interactivityChanged) {
        hearPosition(fen);
        config.fen = fen;
        config.turnColor = getTurnColor(chessRef.current.fen());
      }
      
      // Only update movable/draggable if interactivity changed or fen changed
      if (interactivityChanged || fenChanged) {
        config.viewOnly = !shouldBeInteractive;
        config.movable = {
          free: false,
          color: shouldBeInteractive && !selectionOnly
            ? (movableColor || (planMode ? "both" : getTurnColor(fen)))
            : undefined,
          dests: selectionOnly ? new Map() : dests,
          showDests: showDests && shouldBeInteractive && !selectionOnly,
        };
        config.draggable = {
          enabled: shouldBeInteractive && !selectionOnly,
          showGhost: true,
        };
        config.selectable = {
          enabled: shouldBeInteractive,
        };
      }
      
      // Only set lastMove if it changed
      if (lastMove) {
        config.lastMove = lastMove;
      }
      
      // Only call set if we have something to update
      if (Object.keys(config).length > 0) {
        // A piece picked up stays picked up while it stands on its square (the
        // opponent may move meanwhile). A jump to another position drops it:
        // the empty square kept its mark.
        const { selected, pieces } = groundRef.current.state || {};
        const held = selected && pieces?.get(selected);
        groundRef.current.set(config);
        const there = held && groundRef.current.state.pieces.get(selected);
        if (held && !(there && there.role === held.role && there.color === held.color)) {
          groundRef.current.selectSquare(null);
        }
      }
    }
  }, [fen, interactive, viewOnly, showDests, lastMove, planMode, movableColor, selectionOnly]);

  // Update orientation
  useEffect(() => {
    if (groundRef.current) {
      groundRef.current.set({ orientation });
    }
  }, [orientation]);

  // Track previous arrows/circles to avoid unnecessary updates
  const prevArrowsRef = useRef([]);
  const prevCirclesRef = useRef([]);

  // Helper: normalize color string → chessground brush name
  const brushFor = chessgroundBrushFor;

  // Update arrows + circles — only when either changes
  useEffect(() => {
    if (disableArrows) {
      // Kill-switch: force-clear regardless of what the caller passed, and
      // skip tracking prevArrows/prevCircles so a later re-enable (e.g. a
      // mode switch mid-session) always re-applies from a clean slate.
      const clear = () => {
        if (!groundRef.current) { setTimeout(clear, 50); return; }
        groundRef.current.setAutoShapes([]);
      };
      clear();
      return;
    }

    const arrowsKey = JSON.stringify([arrows, highlights]);
    const circlesKey = JSON.stringify(circles);
    const prevArrowsKey = JSON.stringify(prevArrowsRef.current);
    const prevCirclesKey = JSON.stringify(prevCirclesRef.current);

    if (arrowsKey === prevArrowsKey && circlesKey === prevCirclesKey) return;

    prevArrowsRef.current = [arrows, highlights];
    prevCirclesRef.current = circles;

    const applyShapes = () => {
      if (!groundRef.current) {
        setTimeout(applyShapes, 50);
        return;
      }
      const arrowShapes = (arrows || []).map((a) => chessgroundShapeFor(a, vividArrows));
      // `highlights` has been accepted as a prop and silently dropped since
      // this component was written -- declared, never read, so every
      // caption_highlight_squares value computed upstream went nowhere.
      const lostShapes = (highlights || []).map(chessgroundMarkShape).filter(Boolean);
      // Circles are chessground shapes with no `dest` — they draw as a ring on the square.
      const circleShapes = (circles || []).map(([square, color]) => ({
        orig: square,
        brush: brushFor(color),
      }));
      const combined = [...lostShapes, ...arrowShapes, ...circleShapes];
      groundRef.current.setAutoShapes(combined);
    };

    applyShapes();
  }, [arrows, circles, highlights, disableArrows, vividArrows]);

  /* Chessground floors the board to a whole number of squares: given a
     358px box it sets cg-container to 352 and leaves 6px of the host
     showing down the right edge and along the bottom. Every page that
     noticed painted over it (three copies of
     `[&_.board-stage-board]:!bg-transparent`), which hides the strip and
     keeps the board 6px smaller than its frame.

     Snap the host to a whole number of squares instead, so chessground's floor is a
     no-op and the board fills its own box exactly. Everything anchored to
     the host -- the coordinates overlay, the classification icon -- stays
     in register, which it would not if only the inner board shrank. */
  const [snappedWidth, setSnappedWidth] = useState(null);

  useLayoutEffect(() => {
    const host = hostRef.current;
    const parent = host?.parentElement;
    if (!host || !parent) return undefined;

    const measure = () => {
      const style = window.getComputedStyle(parent);
      const inner =
        parent.clientWidth -
        (parseFloat(style.paddingLeft) || 0) -
        (parseFloat(style.paddingRight) || 0);
      if (!(inner > 0)) return;
      // Chessground floors in real screen pixels, so a page zoomed to 125%
      // needs the same sum or the strip comes back. The sliver added to a
      // fractional width stops the browser's own rounding (1/64px) from
      // dropping the board a whole step below it.
      const dpr = window.devicePixelRatio || 1;
      const fit = (Math.floor((inner * dpr) / 8) * 8) / dpr;
      const next = Math.max(8, Number.isInteger(fit) ? fit : fit + 0.02);
      setSnappedWidth((prev) => (prev === next ? prev : next));
    };

    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(parent);
    return () => observer.disconnect();
  }, []);

  // Compute icon position for move classification
  const classIcon = moveClassification && CLASSIFICATION_ICONS[moveClassification.type];
  const classSquare = moveClassification?.square;

  let iconStyle = null;
  if (classIcon && classSquare && classSquare.length === 2) {
    const file = classSquare.charCodeAt(0) - 97; // a=0, h=7
    const rank = parseInt(classSquare[1]) - 1;    // 1=0, 8=7

    // Position depends on orientation
    const x = orientation === "white" ? file : 7 - file;
    const y = orientation === "white" ? 7 - rank : rank;

    iconStyle = {
      left: `${x * 12.5}%`,
      top: `${y * 12.5}%`,
    };
  }

  return (
    <div
      ref={hostRef}
      className="board-stage-board relative w-full aspect-square"
      style={{ maxWidth: "100%", width: snappedWidth ? `${snappedWidth}px` : undefined, marginInline: "auto" }}
    >
      <div
        ref={boardRef}
        className="w-full h-full rounded-lg overflow-hidden"
      />
      {showCoordinates && <BoardCoordinates orientation={orientation} tagged={squareTags} />}
      {promotionAsk && (
        <div
          className="absolute inset-0 z-20 bg-black/40"
          data-testid="promotion-choice"
          onClick={() => {
            // Clicking off it takes the move back. Nothing was played.
            setPromotionAsk(null);
            if (groundRef.current) groundRef.current.set({ fen: chessRef.current.fen() });
          }}
        >
          <div
            className="absolute flex flex-col"
            style={{
              width: "12.5%",
              left: `${12.5 * (orientation === "white"
                ? promotionAsk.dest.charCodeAt(0) - 97
                : 7 - (promotionAsk.dest.charCodeAt(0) - 97))}%`,
              // The promoting side is always the side the board faces here, so
              // the squares grow down from the far rank. Flipped boards and the
              // opponent's own promotion are handled by the same two cases.
              ...((orientation === "white") === (promotionAsk.dest[1] === "8")
                ? { top: 0 }
                : { bottom: 0, flexDirection: "column-reverse" }),
            }}
          >
            {PROMOTION_PIECES.map(({ piece, white, black, name }) => (
              <button
                key={piece}
                type="button"
                aria-label={name}
                data-testid={`promote-${piece}`}
                className="w-full aspect-square bg-white text-black rounded-sm shadow-md border border-black/20 flex items-center justify-center hover:bg-amber-100"
                style={{ fontSize: "min(6vw, 2.2rem)", lineHeight: 1 }}
                onClick={(event) => {
                  event.stopPropagation();
                  const { orig, dest } = promotionAsk;
                  setPromotionAsk(null);
                  playFromBoardRef.current(orig, dest, piece);
                }}
              >
                {promotionAsk.white ? white : black}
              </button>
            ))}
          </div>
        </div>
      )}
      {classIcon && iconStyle && (
        <div
          className="absolute pointer-events-none"
          style={{
            ...iconStyle,
            width: "12.5%",
            height: "12.5%",
          }}
        >
          {/* Move-quality chip pops in with a subtle spring; re-keyed per
              square+type so each new verdict pops again. */}
          <motion.div
            key={`${classSquare}-${moveClassification.type}`}
            variants={springPop}
            initial="initial"
            animate="animate"
            className={`absolute -top-3 -right-2 px-2 py-1 rounded-md ${classIcon.bg} ${classIcon.text} flex items-center justify-center text-xs font-bold shadow-lg z-10 border border-white/40 whitespace-nowrap`}
          >
            {classIcon.symbol}
          </motion.div>
        </div>
      )}
    </div>
  );
});

LichessBoard.displayName = "LichessBoard";

export default LichessBoard;
