/**
 * The child's reflection on one moment from their own game, answered only by
 * tapping the board. docs/coach_assistant_plan_scope.md, section 2c.
 *
 * Three kinds of moment, one shape:
 *   landing        a piece went where it could be taken (piece safety)
 *   king_attack    his pieces were gathering near the king and the move ignored it
 *   missed_tactic  there was a fork / pin / skewer / mate and the move missed it
 *
 * Steps: what was it for → the check (tap test) → did you see it in the game →
 * what happened → your turn → reflection card and the week's rule.
 *
 * Every option on the board is computed by the server from the board, and every
 * line below is built from those facts. There is no typing and no AI-written
 * text anywhere in this flow. No numbers in what the child reads.
 *
 * mode="review" (docs/review_tap_reflection_scope.md) runs the same flow inside
 * a Game Review chapter: no date line, no "your turn" practice step, no weekly
 * card. The piece that can be taken may not be the piece that moved
 * (`moment.target`). Moves other than the stored best are checked by the
 * server (`checkMove`). The server grades every answer again on submit.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import LichessBoard from "@/components/LichessBoard";
import "./coachplan.css";

const FILES = "abcdefgh";
const NAME = { k: "king", q: "queen", r: "rook", b: "bishop", n: "knight", p: "pawn" };
const VALUE = { pawn: 1, knight: 3, bishop: 3, rook: 5, queen: 9, king: 100 };
const PATTERN_WORDS = {
  fork: "a fork, one piece attacking two at once",
  pin: "a pin, a piece stuck in front of a bigger one",
  skewer: "a skewer, a big piece forced to move and leave the one behind it",
  mate: "a checkmate",
};

export function parseFen(fen) {
  const pos = {};
  String(fen || "").split(" ")[0].split("/").forEach((row, i) => {
    let f = 0;
    for (const c of row) {
      if (/\d/.test(c)) f += Number(c);
      else { pos[FILES[f] + (8 - i)] = c; f += 1; }
    }
  });
  return pos;
}
const isWhitePiece = (p) => p === p.toUpperCase();
const andList = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a[a.length - 1]}`);
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const theirOn = (p, sq) => `their ${p} on ${sq}`;
const your = (p, sq) => `your ${p} on ${sq}`;
const DEVELOP = { kind: "develop" };

function develops(color, piece, from) {
  const origin = { queen: ["d"], king: ["e"], rook: ["a", "h"], bishop: ["c", "f"], knight: ["b", "g"] };
  const home = color === "white" ? "1" : "8";
  return !!from && from[1] === home && (origin[piece] || []).includes(from[0]);
}

function kindWords(t, to) {
  if (t.kind === "knight") return `Knights jump. From ${t.sq} it reaches ${to} in one hop, and nothing can block a jump. Squares a knight can reach often don't look close.`;
  if (t.kind === "near") return "It was right next to the square.";
  const d = (a, b) => Math.max(Math.abs(FILES.indexOf(a[0]) - FILES.indexOf(b[0])), Math.abs(Number(a[1]) - Number(b[1])));
  const mid = (t.path || []).slice().sort((x, y) => d(t.sq, x) - d(t.sq, y));
  return `It's far away, along the ${t.kind === "far_diagonal" ? "diagonal" : "line"} ${[t.sq, ...mid, to].join(", ")}. When we move a piece we look near it, so a piece at the far end of a line is easy to miss.`;
}

function takerKindWords(kind) {
  if (kind === "knight") return "a knight jump";
  if (kind === "near") return "a piece close by";
  return "a long line";
}

/** Where a piece moved from fen A to fen B: the square that gained an enemy-to-A piece. */
function moveDiff(fenA, fenB) {
  const a = parseFen(fenA), b = parseFen(fenB);
  const to = Object.keys(b).find((sq) => a[sq] !== b[sq]);
  return to || null;
}

// ---------------------------------------------------------------------------
// board
// ---------------------------------------------------------------------------
/** FEN placement for a { square: piece } map (pieces moved on a step board included). */
export function placementOf(pos) {
  const rows = [];
  for (let r = 8; r >= 1; r -= 1) {
    let row = ""; let empty = 0;
    for (const f of FILES) {
      const p = pos[f + r];
      if (p) { if (empty) { row += empty; empty = 0; } row += p; } else empty += 1;
    }
    rows.push(row + (empty || ""));
  }
  return rows.join("/");
}

// Mohit 2026-11-11 on the review card: "i want the same playground board, that's
// clean and makes more clarity". The flow keeps its own step logic (pos, marks,
// arrows, which squares answer a tap); the board itself is the app's LichessBoard.
// Rings: his piece it attacks (red), your piece it guards (green). Gold fill:
// your picks. Dot / corner ring: where a piece can go. Red square: can take it.
const ARROW_BRUSH = { A: "red", G: "green", T: "blue" };

function Board({ color, pos, marks, arrows, live }) {
  const liveRef = useRef(live);
  liveRef.current = live;
  const onSquareClick = useCallback((sq) => { const act = liveRef.current[sq]; if (act) act(); }, []);
  const highlights = []; const circles = [];
  Object.entries(marks).forEach(([sq, list]) => {
    const has = (c) => list.includes(c);
    if (has("last")) highlights.push({ square: sq, kind: "last" });
    if (has("path")) highlights.push({ square: sq, kind: "path" });
    if (has("danger")) highlights.push({ square: sq, kind: "danger" });
    if (has("r-tap") || has("r-sel")) highlights.push({ square: sq, kind: "picked" });
    if (has("dest")) highlights.push({ square: sq, kind: has("occ") ? "occ" : "found" });
    if (has("r-attack")) circles.push([sq, "red"]);
    if (has("r-guard")) circles.push([sq, "green"]);
  });
  return (
    <div className="cp-boardbox">
      <LichessBoard
        fen={`${placementOf(pos)} w - - 0 1`}
        orientation={color === "black" ? "black" : "white"}
        selectionOnly
        showDests={false}
        onSquareClick={onSquareClick}
        arrows={arrows.map(([a, z, k]) => [a, z, ARROW_BRUSH[k] || "blue"])}
        circles={circles}
        highlights={highlights}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// the flow
// ---------------------------------------------------------------------------
export default function ReflectFlow({ moment, warningSign, rule, onSubmit, onClose, mode = "plan", checkMove, checkBetter, closeLabel }) {
  const m = moment;
  const review = mode === "review";
  // The piece the landing test is about. On the class page it is always the piece that moved.
  const T = m.target || { sq: m.to, piece: m.moved };
  const movedIsTarget = T.sq === m.to;
  const [busy, setBusy] = useState(false);
  const [saveState, setSaveState] = useState("idle"); // idle | saving | saved | failed
  // Review + a problem of his own before the move: start from that problem,
  // the way a coach would ("what were you worried about here?").
  const P = review ? m.problem : null;
  const [stage, setStage] = useState(P ? "problem" : "intent");
  const [better, setBetter] = useState([]);       // "how else" taps
  const [betterBest, setBetterBest] = useState(null);
  const [log, setLog] = useState([]);
  const [picks, setPicks] = useState([]);
  const [taps, setTaps] = useState([]);           // tap_pieces test
  const [sel, setSel] = useState(null);           // a selected own piece (find_move / practice)
  const [tries, setTries] = useState(0);          // find_move wrong tries
  const [found, setFound] = useState(null);
  const [tapped, setTapped] = useState([]);
  const [seen, setSeen] = useState(null);
  const [graded, setGraded] = useState(false);
  const [practice, setPractice] = useState([]);   // ucis tried
  const [tryView, setTryView] = useState(null);   // {uci, v}
  const [revealView, setRevealView] = useState(null);
  const submitted = useRef(false);
  const logEnd = useRef(null);

  useEffect(() => { logEnd.current?.scrollIntoView?.({ block: "nearest" }); }, [log]);

  const say = (text, who = "coach", extra = {}) => setLog((l) => [...l, { who, text, ...extra }]);
  const sayAll = (items) => setLog((l) => [...l, ...items]);
  const mine = (p) => (m.color === "white" ? isWhitePiece(p) : !isWhitePiece(p));
  const dateWords = useMemo(() => {
    try { return new Date(`${m.date}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }); }
    catch { return m.date; }
  }, [m.date]);
  const tapTest = m.test?.kind === "tap_pieces";
  // "development" (scope amendment A) is a find-the-move moment like a missed tactic.
  const findKind = m.kind === "missed_tactic" || m.kind === "development";
  const homePieces = (m.test?.explain?.home || []);
  const homeWords = andList(homePieces.map((h) => `${h.piece} on ${h.sq}`));
  const testFen = m.kind === "king_attack" || findKind ? m.fen_before : m.fen_after;

  // ---------- opening ----------
  useEffect(() => {
    const pace = m.think_s == null ? "" : m.think_s >= 15 ? " You took your time over it." : m.think_s <= 5 ? " You played it quickly." : "";
    const options = (m.intents || []).some((x) => x.kind === "defend")
      ? "Red rings: their pieces it now attacks. Green rings: your pieces it now guards."
      : (m.intents || []).length ? "Red rings: their pieces it now attacks." : "";
    if (P) {
      setLog([
        { who: "coach", text: `You played ${m.san}.${pace}` },
        { who: "ask", text: `Before ${m.san}, what were you worried about? Tap the piece you wanted to look after.`,
          small: "Or press a button below." },
      ]);
      return;
    }
    setLog([
      { who: "coach", text: review ? `You played ${m.san}.${pace}` : `Your game from ${dateWords}. You had ${m.color}, and you played ${m.san}.${pace}` },
      { who: "ask", text: `What was ${m.san} for? Tap everything it was about, then press Done.`,
        small: `${options}${options ? " " : ""}Or pick "Bring it into play" below. Tap again to take a pick back.` },
    ]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m.key]);

  const escapeOpt = useMemo(() => ({ kind: "escape", sq: m.from }), [m.from]);
  const intentOptions = () => [...(m.intents || []), ...(m.escape ? [escapeOpt] : [])];
  const togglePick = (it) => setPicks((ps) => (ps.includes(it) ? ps.filter((x) => x !== it) : [...ps, it]));

  // ---------- 0. the player's own problem (review) ----------
  function problemWhy() {
    const a = (P.attackers || [])[0];
    const by = a ? cap(theirOn(a.piece, a.sq)) : "Their piece";
    if (P.issue === "pinned") {
      const g = (P.guards || []).find((x) => x.pinned && x.pinned_by);
      if (g) return `${by} was attacking it, and your ${g.piece} on ${g.sq} couldn't help: ${theirOn(g.pinned_by.piece, g.pinned_by.sq)} pins it to your king.`;
    }
    if (P.issue === "no_guard") return `${by} was attacking it, and nothing guarded it.`;
    if (P.issue === "outnumbered") return `${by} was attacking it, and it had more attackers than guards.`;
    return `${by} was attacking it, and guarding wasn't enough: it's worth less than your ${P.piece}.`;
  }
  function problemCredit() {
    if (!P.solved) return `But ${m.san} didn't help it.`;
    if (P.how === "moved") return `${m.san} moves it away. Good idea.`;
    if (P.how === "breaks_pin") return `${m.san} frees your guard. Good idea.`;
    const att = (m.intents || []).find((it) => it.kind === "attack");
    return `${m.san} guards it${att ? `, and it also attacks ${theirOn(att.piece, att.sq)}` : ""}. Good idea.`;
  }
  function answerProblem(sq, label) {
    const pos = parseFen(m.fen_before);
    const items = [{ who: "child", text: sq ? `My ${NAME[(pos[sq] || "p").toLowerCase()]} on ${sq}.` : label }];
    items.push({ who: "coach", text: `${sq === P.sq ? "Right." : `Look at your ${P.piece} on ${P.sq}.`} ${problemWhy()}` });
    items.push({ who: "coach", text: problemCredit() });
    items.push({ who: "coach", text: "Whatever the plan, there is one check that comes first." });
    items.push(testAsk());
    setPicks(sq ? [{ kind: "worried", sq }] : []);
    sayAll(items);
    setStage("test");
  }

  // ---------- 1. what was it for ----------
  function pickWords(it) {
    if (it.kind === "attack") return `attack ${theirOn(it.piece, it.sq)}`;
    if (it.kind === "defend") return `guard ${your(it.piece, it.sq)}`;
    if (it.kind === "develop") return `bring my ${m.moved} into play`;
    return "get it out of danger";
  }
  function intentReply(it) {
    if (!it || it.kind === "other") return m.kind === "development" ? "Okay." : "Okay. Whatever the plan, there is one check that comes first.";
    if (it.kind === "escape") return "Yes, it was under attack where it stood, so moving it made sense.";
    if (it.kind === "develop") {
      if (!(m.develops ?? develops(m.color, m.moved, m.from))) return `Your ${m.moved} was already in play before this move, so this one wasn't about bringing it out.`;
      if (m.moved === "queen") return "Bringing pieces into play is a good plan. With the queen it's usually best to bring the knights and bishops out first, because their smaller pieces can chase a queen around. Where it lands is the part to check.";
      return "Bringing pieces into play is a good plan. Where it lands is the part to check.";
    }
    if (it.kind === "attack") {
      let t = `Yes. From ${m.to} your ${m.moved} attacks ${theirOn(it.piece, it.sq)}.`;
      if (it.already_attacked) t += " It was already under attack before this move.";
      t += it.guarded_by_them ? " But it's guarded, so they don't have to worry about it yet." : " And nothing guards it, so that's a real threat.";
      return t;
    }
    const a = it.attackers || [];
    const cheapest = a.slice().sort((x, y) => VALUE[x.piece] - VALUE[y.piece])[0];
    if (!cheapest) return `Yes, from ${m.to} it guards ${your(it.piece, it.sq)}.`;
    if (it.verdict === "cheaper_attacker") return `Right, ${theirOn(cheapest.piece, cheapest.sq)} was attacking ${your(it.piece, it.sq)}. But guarding doesn't help against a ${cheapest.piece}. It's worth less than your ${it.piece}, so taking still wins for them.`;
    if (it.verdict === "needed") {
      const stuck = (it.guards || []).find((g) => g.pinned && g.pinned_by);
      let t = `Good eye. ${cap(theirOn(a[0].piece, a[0].sq))} was attacking ${your(it.piece, it.sq)}.`;
      if (stuck) t += ` Your ${stuck.piece} on ${stuck.sq} couldn't help: it was stuck in front of your king, on the line of ${theirOn(stuck.pinned_by.piece, stuck.pinned_by.sq)}.`;
      return `${t} So ${it.sq} really did need a guard.`;
    }
    const g = (it.guards || [])[0];
    return g ? `${cap(theirOn(a[0].piece, a[0].sq))} was attacking ${your(it.piece, it.sq)}, but ${your(g.piece, g.sq)} already guarded it.`
      : `${cap(theirOn(a[0].piece, a[0].sq))} was attacking ${your(it.piece, it.sq)}.`;
  }
  function finishIntent(chosen, label) {
    const real = (chosen || []).filter((it) => ["attack", "defend", "escape", "develop"].includes(it.kind));
    const items = [];
    if (label) items.push({ who: "child", text: label });
    else if (real.length) items.push({ who: "child", text: `To ${andList(real.map(pickWords))}.` });
    else items.push({ who: "child", text: "None of these." });
    (real.length ? real : [chosen && chosen[0]]).forEach((it) => items.push({ who: "coach", text: intentReply(it) }));
    if (real.length && !findKind) items.push({ who: "coach", text: "Whatever the plan, there is one check that comes first." });
    if (m.kind === "missed_tactic") items.push({ who: "coach", text: "There was something better on the board, though." });
    if (m.kind === "development") items.push({ who: "coach", text: `There was a better plan, though. Look at your back row: your ${homeWords} ${homePieces.length > 1 ? "were" : "was"} still at home.` });
    items.push(testAsk());
    setPicks(real.length ? real : (chosen || []));
    sayAll(items);
    setStage("test");
  }

  // ---------- 2. the check ----------
  function testAsk() {
    if (m.kind === "landing") return { who: "ask", text: movedIsTarget ? `Now the check. With your ${m.moved} on ${m.to}, which of their pieces could take it?` : `Now the check. After ${m.san}, which of their pieces could take your ${T.piece} on ${T.sq}?`, small: "Tap every piece you think can reach it, then press Done. If none can, just press Done." };
    if (m.kind === "king_attack") return { who: "ask", text: "Back to the position before your move. Which of their pieces were aiming at the squares around your king?", small: "Tap them, then press Done." };
    if (m.kind === "development") return { who: "ask", text: "Back to the position before your move. Which piece should come out, and where?", small: "Tap the piece, then where it goes." };
    return { who: "ask", text: "Back to the position before your move. There was a move here that wins something. Find it.", small: "Tap the piece, then where it goes." };
  }
  function gradeTaps() {
    const answer = m.test.answer || [];
    const right = new Set(answer.map((a) => a.sq));
    const pos = parseFen(testFen);
    const nm = (sq) => `${NAME[(pos[sq] || "p").toLowerCase()]} on ${sq}`;
    const wrong = taps.filter((s) => !right.has(s));
    const hit = taps.filter((s) => right.has(s));
    const items = [{ who: "child", text: taps.length ? `The ${andList(taps.map(nm))}.` : "None of them." }];
    let ok;
    if (m.kind === "landing") {
      const missed = answer.filter((a) => !taps.includes(a.sq));
      ok = missed.length === 0;
      if (ok) items.push({ who: "coach", text: `Yes, ${andList(answer.map((a) => theirOn(a.piece, a.sq)))}. You saw it.${wrong.length ? ` (The ${andList(wrong.map(nm))} can't reach ${T.sq}.)` : ""}` });
      else {
        const l = missed[0];
        items.push({ who: "coach", text: `${wrong.length ? `Not ${andList(wrong.map(nm))}: ${wrong.length > 1 ? "they" : "it"} can't reach ${T.sq}. ` : ""}The piece that can take it is ${theirOn(l.piece, l.sq)}.` });
        items.push({ who: "coach", text: kindWords(l, T.sq) });
        const both = movedIsTarget && (m.intents || []).find((it) => it.kind === "attack" && it.sq === l.sq);
        if (both) items.push({ who: "coach", text: `And look: your ${m.moved} was attacking that ${l.piece}. A line works both ways. If your ${m.moved} can see ${l.sq}, the ${l.piece} on ${l.sq} can see ${m.to}.` });
      }
    } else {
      ok = hit.length >= Math.ceil(answer.length / 2) && wrong.length <= 1;
      const list = andList(answer.map((a) => theirOn(a.piece, a.sq)));
      items.push({ who: "coach", text: ok ? `Yes. ${cap(list)} ${answer.length > 1 ? "were" : "was"} aiming at the squares around your king.` : `These were aiming at the squares around your king: ${list}.` });
      items.push({ who: "coach", text: "When several squares next to your king are under fire, the next move should help the king first." });
    }
    setFound(ok); setTapped(taps.slice()); setGraded(true);
    const story = review ? (m.story?.lines || []) : [];
    story.forEach((t) => items.push({ who: "coach", text: t }));
    if (review && m.seen_from_game) {
      // He left it there on his next move(s): the game already answers
      // "did you see it?", so the coach says it instead of asking.
      setSeen("no");
      items.push({ who: "coach", text: seenFromGameText(ok) });
      sayAll(items);
      afterSeen();
      return;
    }
    items.push(seenAsk());
    sayAll(items);
    setStage("seen");
  }
  function seenFromGameText(foundIt) {
    const left = m.story?.left_there || 0;
    const more = left === 1 ? "one more move" : `${left === 2 ? "two" : "three"} more moves`;
    const t = `In the game you left your ${T.piece} there for ${more}, so you didn't see it.`;
    if (foundIt) return `${t} But you found it just now when you looked. So the job isn't learning something new, it's doing the look every time.`;
    return `${t} It's ${takerKindWords((m.test.answer || [])[0]?.kind)}, and that's what we'll practise.`;
  }
  function afterSeen() {
    if (P && checkBetter) { startBetter(); return; }
    finish();
  }

  // ---------- 2c. how else could you look after it (review) ----------
  function startBetter() {
    say(`Your turn. Back to the position before ${m.san}. How else could you look after your ${P.piece} on ${P.sq}?`, "ask",
      { small: "Tap a piece, then where it goes. Or press Show me." });
    setSel(null);
    setStage("better");
  }
  async function tryBetter(uci) {
    if (busy) return;
    setSel(null);
    setBusy(true);
    let r = null;
    try { r = await checkBetter(uci); } catch { r = null; }
    setBusy(false);
    const san = m.practice?.moves?.[uci]?.san || uci;
    const n = better.length + 1;
    setBetter((b) => [...b, uci]);
    if (!r || r.words == null) { sayAll([{ who: "child", text: san }, { who: "coach", text: "I couldn't check that just now." }]); finish(); return; }
    const items = [{ who: "child", text: san }, { who: "coach", text: r.words }];
    if (r.ok) {
      if (r.best && r.best.uci !== uci) items.push({ who: "coach", text: `Another good way: ${r.best.words}` });
      setBetterBest(r.ok ? uci : r.best?.uci);
      sayAll(items); finish(); return;
    }
    if (n >= 2 && r.best) {
      items.push({ who: "coach", text: `Here's one: ${r.best.words}` });
      setBetterBest(r.best.uci);
      sayAll(items); finish(); return;
    }
    items.push({ who: "coach", text: "Have another look." });
    sayAll(items);
  }
  async function showBetter() {
    if (busy) return;
    setBusy(true);
    let r = null;
    try { r = await checkBetter(null); } catch { r = null; }
    setBusy(false);
    const items = [{ who: "child", text: "Show me." }];
    if (r?.best) { items.push({ who: "coach", text: `Here's one: ${r.best.words}` }); setBetterBest(r.best.uci); }
    else items.push({ who: "coach", text: "I couldn't check that just now." });
    sayAll(items);
    finish();
  }
  function explainBest() {
    const ex = m.test?.explain || {};
    const t = ex.targets || [];
    if (m.kind === "development") {
      const p = homePieces.find((h) => h.sq === (m.test.best.uci || "").slice(0, 2));
      return `It brings your ${p ? p.piece : "piece"} into the game. A piece at home can't attack or defend anything.`;
    }
    if (ex.mate || m.pattern === "mate") return "It leads to checkmate.";
    if (m.pattern === "fork" && t.length >= 2) return `It attacks ${andList(t.map((x) => theirOn(x.piece, x.sq)))} at once.`;
    if ((m.pattern === "pin" || m.pattern === "skewer") && t.length >= 2) return `It lines up ${theirOn(t[0].piece, t[0].sq)} and ${theirOn(t[1].piece, t[1].sq)}.`;
    if (ex.wins?.piece && ex.wins?.sq) return ex.wins.first ? `It takes ${theirOn(ex.wins.piece, ex.wins.sq)}.` : `Keep going after it, and you take ${theirOn(ex.wins.piece, ex.wins.sq)}.`;
    return "It wins something for you.";
  }
  async function tryFind(uci) {
    if (busy) return;
    const best = m.test.best;
    const san = m.practice?.moves?.[uci]?.san || uci;
    setSel(null);
    let good = (m.test.accept || []).includes(uci);
    if (!good && checkMove && m.kind !== "development") {
      setBusy(true);
      try { good = !!(await checkMove(uci)); } catch { good = false; }
      setBusy(false);
    }
    if (good) {
      const isBest = uci === best.uci;
      setFound(true); setTapped((t) => [...t, uci]); setGraded(true);
      sayAll([{ who: "child", text: san }, { who: "coach", text: isBest ? `Yes, ${san}. ${explainBest()}` : `Yes, ${san} works too. The engine's first choice was ${best.san}. ${explainBest()}` }, seenAsk()]);
      setStage("seen");
      return;
    }
    const n = tries + 1;
    setTries(n); setTapped((t) => [...t, uci]);
    if (n >= 2) {
      setFound(false); setGraded(true);
      sayAll([{ who: "child", text: san }, { who: "coach", text: `Not that one. Here it is: ${best.san}. ${explainBest()}` }, seenAsk()]);
      setStage("seen");
    } else {
      sayAll([{ who: "child", text: san }, { who: "coach", text: "Not that one. Have another look." }]);
    }
  }

  // ---------- 2b. did you see it in the game ----------
  function seenAsk() {
    if (review && m.story?.lines?.length && m.kind === "landing") {
      const l = (m.test.answer || [])[0];
      return { who: "ask", text: `One honest question. When you played ${m.san}, did you see ${l ? theirOn(l.piece, l.sq) : "the piece that could take it"}?`, small: "There is no wrong answer here. It tells us what to practise." };
    }
    let what;
    if (m.kind === "landing") { const l = (m.test.answer || [])[0]; what = l ? theirOn(l.piece, l.sq) : "the piece that could take it"; }
    else if (m.kind === "king_attack") what = "their pieces gathering near your king";
    else if (m.kind === "development") what = `that your ${homeWords} ${homePieces.length > 1 ? "were" : "was"} still at home`;
    else what = m.test.best.san;
    return { who: "ask", text: `One honest question. In the game, before you played ${m.san}, did you see ${what}?`, small: "There is no wrong answer here. It tells us what to practise." };
  }
  function answerSeen(v) {
    setSeen(v);
    const label = { no: "No, I didn't see it.", ok: "I saw it, but thought it was fine.", unsure: "Not sure." }[v];
    let t;
    if (v === "no") {
      if (found) t = "That's useful. You found it just now when you looked for it. So the job isn't learning something new, it's doing the look every time.";
      else if (m.kind === "landing") t = `That's the most common reason, and it can be trained. It's ${takerKindWords((m.test.answer || [])[0]?.kind)}, and that's what we'll practise.`;
      else if (m.kind === "king_attack") t = "That's what we'll practise: before each move, a look at the squares around your king.";
      else if (m.kind === "development") t = "That's what we'll learn: in the opening, each move brings a new piece out.";
      else t = `That's what we'll practise: spotting ${PATTERN_WORDS[m.pattern] || "moves that win something"}.`;
    } else if (v === "ok") {
      t = m.kind === "development"
        ? "Then the idea to learn: in the opening, bringing a new piece out is usually worth more than moving one that is already out."
        : m.kind === "missed_tactic"
        ? "Then the habit to build is trusting what you see: when you spot a move like that, look at it properly before playing something else."
        : "Then the gap is the next question: if they take, is that okay for me? Let's see what happened.";
    } else t = "That's fine. Most players don't remember. The look we practise covers it either way.";
    const items = [{ who: "child", text: label }, { who: "coach", text: t }];
    if (findKind) { sayAll(items); finish(); return; }
    if (review) { sayAll([...items, ...(m.story?.lines?.length ? [] : replyLines())]); afterSeen(); return; }
    sayAll([...items, ...replyLines()]);
    setStage("reply");
  }

  // ---------- 3. what happened ----------
  function replyLines() {
    if (!m.reply_san) return [];
    let cost = "";
    if (m.cost) cost = m.cost.can_recapture ? ` You can take back, but that's your ${m.cost.lost} for their ${m.cost.won}.` : ` Nothing of yours can take back, so your ${m.cost.lost} is simply gone.`;
    return [{ who: "coach", text: `What happened next: ${m.reply_san}.${cost}` }];
  }
  function job() {
    const real = picks.filter((it) => it.kind === "attack" || it.kind === "defend");
    return real.find((it) => it.kind === "defend" && it.verdict === "needed") || real[0] || null;
  }
  function startPractice() {
    if (!m.practice || !Object.keys(m.practice.moves || {}).length) { finish(); return; }
    const j = job();
    let ask;
    if (m.kind === "king_attack") ask = { who: "ask", text: "Your turn. Back to the position before your move. Find a move that looks after your king.", small: "Tap a piece, then where it goes." };
    else {
      const want = j ? (j.kind === "defend" && j.verdict !== "cheaper_attacker" ? ` Try to find one where it still guards ${j.sq} and can't be taken.`
        : j.kind === "attack" ? ` Try to find one where it still attacks ${theirOn(j.piece, j.sq)} and can't be taken.` : " Try to find one where it can't be taken.")
        : " Try to find one where it can't be taken.";
      ask = { who: "ask", text: `Your turn. Back to the position before your move. Where else could your ${m.moved} go?${want}`, small: "Tap a dotted square. I will do the check with you." };
    }
    say(ask.text, "ask", { small: ask.small });
    setStage("practice");
  }
  function showMe() {
    setFound(false); setGraded(true); setSel(null);
    sayAll([{ who: "child", text: "Show me." }, { who: "coach", text: `Here it is: ${m.test.best.san}. ${explainBest()}` }, seenAsk()]);
    setStage("seen");
  }
  function tryPractice(uci) {
    const v = m.practice.moves[uci];
    const to = uci.slice(2, 4);
    const j = job();
    const n = practice.length + 1;
    setPractice((p) => [...p, uci]);
    setSel(null);
    setTryView({ uci, v });
    let t; let good = false;
    if (m.kind === "king_attack") {
      good = v.loss <= 80;
      t = good ? "That's a good move here. It keeps you safe." : "There's a stronger move here.";
      if ((v.takers || []).length) t = `Do the check: ${andList(v.takers.map((x) => theirOn(x.piece, x.sq)))} can take it on ${to}. ${good ? "Still, the engine likes this move." : "Not safe."}`;
    } else {
      const keeps = j && (j.kind === "defend" ? (v.guards || []).includes(j.sq) : (v.attacks || []).includes(j.sq));
      if ((v.takers || []).length) t = `Do the check: ${andList(v.takers.map((x) => theirOn(x.piece, x.sq)))} can take it on ${to}. Not safe.`;
      else if (j && j.verdict === "cheaper_attacker") {
        const low = (j.attackers || []).slice().sort((x, y) => VALUE[x.piece] - VALUE[y.piece])[0];
        good = v.loss <= 120;
        t = `Safe. ${keeps ? `It still guards your ${j.piece}, but remember, guarding doesn't stop ${theirOn(low.piece, low.sq)} from taking it.` : `But your ${j.piece} is still under attack.`}${good ? " Still, the engine likes this move." : " The engine finds something much stronger here."}`;
      } else if (j && !keeps) t = `Safe. But from ${to} it no longer ${j.kind === "defend" ? `guards ${j.sq}` : `attacks ${theirOn(j.piece, j.sq)}`}.`;
      else {
        good = v.loss <= 120;
        t = `Safe. Nothing of theirs can reach ${to}.${j ? ` And it still ${j.kind === "defend" ? `guards ${j.sq}` : `attacks ${theirOn(j.piece, j.sq)}`}.` : ""}${good ? " That's a good move." : " There's a stronger move here, though."}`;
      }
    }
    sayAll([{ who: "child", text: v.san }, { who: "coach", text: t }]);
    if (good || n >= 3) reveal();
  }
  function reveal() {
    const b = m.best || {};
    const freed = (b.frees || []).find((f) => (f.now_guards || []).length);
    const sameJob = (m.intents || []).find((it) => it.kind === "attack" && (b.attacks || []).includes(it.sq));
    const bFrom = (b.uci || "").slice(0, 2);
    const bPiece = NAME[(parseFen(m.fen_before)[bFrom] || "p").toLowerCase()];
    const alsoDevelops = picks.includes(DEVELOP) && develops(m.color, bPiece, bFrom);
    let t;
    if (freed) t = `The strongest move here was ${b.san}.${alsoDevelops ? " It brings a piece into play too, like you wanted." : ""} After it, your ${freed.piece} on ${freed.sq} is no longer stuck in front of your king, so it guards ${andList(freed.now_guards)} again. And nothing is left where it can be taken.`;
    else if (sameJob && b.safe) t = `The strongest move here was ${b.san}. It attacks the same ${sameJob.piece} on ${sameJob.sq}, from a square none of their pieces can reach.`;
    else if (b.san && m.kind === "king_attack") t = `The strongest move here was ${b.san}.`;
    else t = "The strongest move here is a hard one, and it isn't today's lesson. Today's lesson is the check you just did.";
    setRevealView({ freed, sameJob });
    say(t);
    finish();
  }

  // ---------- 4. the card and the rule ----------
  // The answers are read after the last state change has rendered, so the
  // final "seen" / "found" / practice taps are all in them.
  function finish() { setStage("done"); }
  useEffect(() => {
    if (stage !== "done" || submitted.current) return;
    submitted.current = true;
    const answers = {
      picks: picks.map((it) => (it.sq ? { kind: it.kind, sq: it.sq } : { kind: it.kind })),
      found_when_asked: !!found,
      tapped,
      seen_in_game: seen,
      practice,
      better,
    };
    if (review) {
      if (onSubmit) save(answers);
      return;
    }
    const R = cardLines(answers);
    const items = [{ who: "card", title: "Your reflection", text: R.join("\n") }];
    if (warningSign?.text) items.push({ who: "card", title: warningSign.title || "Before you move", text: warningSign.text });
    if (rule?.text) items.push({ who: "card", title: "Your rule this week", text: rule.text });
    items.push({ who: "coach", text: "Next week I'll look through your new games for this, and tell you whether it happened less." });
    sayAll(items);
    if (onSubmit) Promise.resolve(onSubmit(answers)).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage]);

  function save(answers) {
    setSaveState("saving");
    Promise.resolve(onSubmit(answers)).then(() => setSaveState("saved")).catch(() => setSaveState("failed"));
  }
  const lastAnswers = () => ({
    picks: picks.map((it) => (it.sq ? { kind: it.kind, sq: it.sq } : { kind: it.kind })),
    found_when_asked: !!found, tapped, seen_in_game: seen, practice, better,
  });

  function cardLines(a) {
    const wanted = picks.filter((it) => ["attack", "defend", "escape", "develop"].includes(it.kind)).map(pickWords);
    let missed;
    if (m.kind === "landing") { const l = (m.test.answer || [])[0]; missed = l ? `Could be taken by: ${theirOn(l.piece, l.sq)}, ${takerKindWords(l.kind)}.` : ""; }
    else if (m.kind === "king_attack") missed = `Pieces near your king: ${andList((m.test.answer || []).map((x) => theirOn(x.piece, x.sq)))}.`;
    else if (m.kind === "development") missed = `The better move: ${m.test.best.san}, bringing a piece out. Still at home: ${homeWords}.`;
    else missed = `The better move: ${m.test.best.san}, ${PATTERN_WORDS[m.pattern] || "a move that wins something"}.`;
    return [
      `Wanted: ${wanted.length ? andList(wanted) : "not sure"}.`,
      missed,
      `Found it when asked: ${a.found_when_asked ? "yes" : "no"}.`,
      `In the game: ${{ no: "didn't see it", ok: "saw it, thought it was fine", unsure: "not sure" }[a.seen_in_game] || "not asked"}.`,
    ].filter(Boolean);
  }

  // ---------- board for the current step ----------
  const board = (() => {
    const marks = {}; const arrows = []; const live = {};
    const mark = (sq, c) => { (marks[sq] = marks[sq] || []).push(c); };
    let fen = m.fen_after; let pos;
    if (stage === "problem") {
      fen = m.fen_before; pos = parseFen(fen);
      Object.entries(pos).forEach(([sq, p]) => { if (mine(p)) live[sq] = () => answerProblem(sq); });
    } else if (stage === "better") {
      fen = m.fen_before; pos = parseFen(fen);
      if (!busy) Object.entries(pos).forEach(([sq, p]) => { if (mine(p)) live[sq] = () => setSel(sq === sel ? null : sq); });
      if (P) mark(P.sq, "path");
      if (sel && !busy) {
        mark(sel, "r-sel");
        Object.keys(m.practice?.moves || {}).filter((u) => u.slice(0, 2) === sel).forEach((u) => {
          const to = u.slice(2, 4); mark(to, "dest"); if (pos[to]) mark(to, "occ"); live[to] = () => tryBetter(u);
        });
      }
    } else if (stage === "done" && review && betterBest) {
      fen = m.fen_before; pos = parseFen(fen);
      const from = betterBest.slice(0, 2), to = betterBest.slice(2, 4);
      pos = { ...pos }; pos[to] = pos[from]; delete pos[from];
      mark(from, "last"); mark(to, "last"); arrows.push([from, to, "G"]);
    } else if (stage === "intent") {
      mark(m.from, "last"); mark(m.to, "last");
      intentOptions().forEach((it) => {
        mark(it.sq, it.kind === "attack" ? "r-attack" : "r-guard");
        if (picks.includes(it)) { mark(it.sq, "r-tap"); if (it.kind !== "escape") arrows.push([m.to, it.sq, it.kind === "attack" ? "A" : "G"]); }
        live[it.sq] = () => togglePick(it);
      });
    } else if ((stage === "test" || stage === "seen" || stage === "reply") && tapTest) {
      fen = stage === "reply" && m.fen_reply ? m.fen_reply : testFen;
      pos = parseFen(fen);
      if (stage === "reply" && m.fen_reply) {
        const dest = moveDiff(m.fen_after, m.fen_reply);
        if (m.reply_from) mark(m.reply_from, "last");
        if (dest) mark(dest, "last");
      } else if (!graded) {
        if (m.kind === "landing") { mark(m.from, "last"); mark(m.to, "last"); if (!movedIsTarget) mark(T.sq, "last"); }
        Object.entries(pos).forEach(([sq, p]) => {
          if (mine(p)) return;
          if (taps.includes(sq)) mark(sq, "r-tap");
          live[sq] = () => setTaps((t) => (t.includes(sq) ? t.filter((x) => x !== sq) : [...t, sq]));
        });
      } else {
        if (m.kind === "landing") {
          mark(m.from, "last"); mark(m.to, "last");
          if (!movedIsTarget) mark(T.sq, "last");
          (m.test.answer || []).forEach((l) => { mark(l.sq, "danger"); (l.path || []).forEach((p) => mark(p, "path")); arrows.push([l.sq, T.sq, "A"]); });
        } else {
          (m.test.ring || []).forEach((sq) => mark(sq, "path"));
          if (m.test.king) mark(m.test.king, "last");
          (m.test.answer || []).forEach((l) => mark(l.sq, "danger"));
        }
      }
    } else if ((stage === "test" || stage === "seen") && !tapTest) {
      fen = m.fen_before; pos = parseFen(fen);
      if (stage === "test") {
        Object.entries(pos).forEach(([sq, p]) => { if (mine(p)) live[sq] = () => setSel(sq === sel ? null : sq); });
        if (sel) {
          mark(sel, "r-sel");
          Object.keys(m.practice?.moves || {}).filter((u) => u.slice(0, 2) === sel).forEach((u) => {
            const to = u.slice(2, 4); mark(to, "dest"); if (pos[to]) mark(to, "occ"); live[to] = () => tryFind(u);
          });
        }
      } else {
        const b = m.test.best.uci;
        mark(b.slice(0, 2), "last"); mark(b.slice(2, 4), "last"); arrows.push([b.slice(0, 2), b.slice(2, 4), "G"]);
        (m.test.explain?.targets || []).forEach((t) => arrows.push([b.slice(2, 4), t.sq, "A"]));
      }
    } else if (stage === "practice") {
      fen = m.fen_before; pos = parseFen(fen);
      if (tryView) {
        const from = tryView.uci.slice(0, 2), to = tryView.uci.slice(2, 4);
        pos = { ...pos }; pos[to] = pos[from]; delete pos[from];
        mark(from, "last"); mark(to, "last");
        (tryView.v.takers || []).forEach((t) => { mark(t.sq, "danger"); arrows.push([t.sq, to, "A"]); });
      } else {
        const fromSq = m.practice?.from || sel;
        if (m.practice?.from) mark(m.practice.from, "last");
        else Object.entries(pos).forEach(([sq, p]) => { if (mine(p)) live[sq] = () => setSel(sq === sel ? null : sq); });
        if (fromSq) {
          if (!m.practice?.from) mark(fromSq, "r-sel");
          Object.keys(m.practice?.moves || {}).filter((u) => u.slice(0, 2) === fromSq).forEach((u) => {
            const to = u.slice(2, 4); mark(to, "dest"); if (pos[to]) mark(to, "occ"); live[to] = () => tryPractice(u);
          });
        }
      }
    } else if (stage === "reply") {
      fen = m.fen_reply || m.fen_after;
    } else if (stage === "done") {
      const b = m.best || {};
      if (revealView && b.uci) {
        fen = m.fen_before; pos = parseFen(fen);
        const from = b.uci.slice(0, 2), to = b.uci.slice(2, 4);
        pos = { ...pos }; pos[to] = pos[from]; delete pos[from];
        mark(from, "last"); mark(to, "last");
        if (revealView.freed) revealView.freed.now_guards.forEach((g) => arrows.push([revealView.freed.sq, g, "G"]));
        else if (revealView.sameJob) arrows.push([to, revealView.sameJob.sq, "A"]);
      } else if (findKind) {
        fen = m.fen_before; const bu = m.test.best.uci; mark(bu.slice(0, 2), "last"); mark(bu.slice(2, 4), "last");
        arrows.push([bu.slice(0, 2), bu.slice(2, 4), "G"]);
      } else { fen = m.fen_reply || m.fen_after; }
    }
    return { pos: pos || parseFen(fen), marks, arrows, live };
  })();

  const key = stage === "intent"
    // Same paint as the board (LichessBoard brushes and square marks).
    ? [["box-shadow:inset 0 0 0 3px #882020;border-radius:50%", "their piece it attacks"], ["box-shadow:inset 0 0 0 3px #15781B;border-radius:50%", "your piece it guards"], ["background:rgba(216,167,44,.6);border-radius:3px", "your picks"]]
    : stage === "practice" || (stage === "test" && !tapTest)
      ? [["background:radial-gradient(circle,rgba(20,40,28,.62) 0 35%,transparent 36%)", "squares it can go to"]]
      : graded && tapTest && stage !== "reply" ? [["background:rgba(192,38,45,.42);border-radius:3px", m.kind === "landing" ? "can take it" : "aiming at your king"]] : [];

  // ---------- buttons under the conversation ----------
  let bar = null;
  if (stage === "problem") {
    bar = (
      <>
        <button type="button" className="cp-chip" onClick={() => answerProblem(null, "Nothing, I had a plan.")}>Nothing, I had a plan</button>
        <button type="button" className="cp-chip" onClick={() => answerProblem(null, "Not sure.")}>Not sure</button>
      </>
    );
  } else if (stage === "better") {
    bar = (
      <>
        <span className="cp-hint">{busy ? "Checking..." : sel ? "Now tap where it goes." : "Tap one of your pieces."}</span>
        <button type="button" className="cp-chip" disabled={busy} onClick={showBetter}>Show me</button>
      </>
    );
  } else if (stage === "intent") {
    bar = (
      <>
        <button type="button" className="cp-chip" aria-pressed={picks.includes(DEVELOP)} onClick={() => togglePick(DEVELOP)}>Bring it into play</button>
        <button type="button" className="cp-chip go" onClick={() => finishIntent(picks.slice())}>Done</button>
        <button type="button" className="cp-chip" onClick={() => finishIntent(null, "Not sure.")}>Not sure</button>
        <button type="button" className="cp-chip" onClick={() => finishIntent([{ kind: "other" }], "Something else.")}>Something else</button>
      </>
    );
  } else if (stage === "test" && tapTest) {
    bar = <button type="button" className="cp-chip go" onClick={gradeTaps}>Done</button>;
  } else if (stage === "test") {
    bar = (
      <>
        <span className="cp-hint">{busy ? "Checking..." : sel ? "Now tap where it goes." : "Tap one of your pieces."}</span>
        {review && <button type="button" className="cp-chip" disabled={busy} onClick={showMe}>Show me</button>}
      </>
    );
  } else if (stage === "seen") {
    bar = (
      <>
        <button type="button" className="cp-chip" onClick={() => answerSeen("no")}>No, I didn't see it</button>
        <button type="button" className="cp-chip" onClick={() => answerSeen("ok")}>I saw it, but thought it was fine</button>
        <button type="button" className="cp-chip" onClick={() => answerSeen("unsure")}>Not sure</button>
      </>
    );
  } else if (stage === "reply") {
    bar = <button type="button" className="cp-chip go" onClick={startPractice}>Your turn</button>;
  } else if (stage === "practice") {
    bar = (
      <>
        {tryView && <button type="button" className="cp-chip go" onClick={() => setTryView(null)}>Try another square</button>}
        <button type="button" className="cp-chip" onClick={reveal}>Show me</button>
      </>
    );
  } else if (stage === "done" && review) {
    bar = saveState === "failed"
      ? (
        <>
          <span className="cp-hint" role="alert">I couldn't save that.</span>
          <button type="button" className="cp-chip go" onClick={() => save(lastAnswers())}>Try again</button>
        </>
      )
      : <button type="button" className="cp-chip go" disabled={saveState !== "saved"} onClick={onClose}>{saveState === "saved" ? (closeLabel || "Continue") : "Saving..."}</button>;
  } else if (stage === "done" && onClose) {
    bar = <button type="button" className="cp-chip go" onClick={onClose}>Back to this week</button>;
  }

  return (
    <div className={review ? "cp cp-review" : "cp"} data-stage={stage}>
      <div className="cp-boardcol">
        <div className="cp-meta"><span>{review ? `You had ${m.color}` : `${dateWords} · you had ${m.color}`}</span><span>you played {m.san}</span></div>
        <Board color={m.color} {...board} />
        {key.length > 0 && (
          <div className="cp-key">
            {key.map(([style, t]) => (
              <span key={t}><i style={Object.fromEntries(style.split(";").filter(Boolean).map((d) => { const [k, ...v] = d.split(":"); return [k.trim().replace(/-([a-z])/g, (_, c) => c.toUpperCase()), v.join(":").trim()]; }))} />{t}</span>
            ))}
          </div>
        )}
      </div>
      <section className="cp-talk" aria-label="Coach">
        <div className="cp-log" aria-live="polite">
          {log.map((x, i) => (x.who === "card" ? (
            <div key={i} className="cp-card"><b>{x.title}</b>{x.text}</div>
          ) : (
            <div key={i} className={`cp-msg ${x.who}`}>{x.text}{x.small && <small>{x.small}</small>}</div>
          )))}
          <div ref={logEnd} />
        </div>
        <div className="cp-bar">{bar}</div>
      </section>
    </div>
  );
}
