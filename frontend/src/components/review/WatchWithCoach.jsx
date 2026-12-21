/**
 * WatchWithCoach -- replay the game with the coach beside you.
 * docs/coach_session_engine_scope.md (signed 2026-12-03).
 *
 * The board plays the game quickly and the coach is silent, except at its
 * stops: every costly move of yours (no cap since 2026-12-08). At a stop the coach asks what you would play, then plays out on
 * the board the moves players at your level naturally choose and where they
 * lead, and ends with one thing to remember.
 *
 * Every sentence comes from the server, written by the worker from board facts
 * and shown only when every check passed. This component adds no chess words of
 * its own: its fixed strings are labels and controls, and the opening note is
 * the server's facts (opening name, a main move, the move played) put in a frame.
 * Section 8: the opening name, the opening note, opening and known-trap stops,
 * and a trap to know from this opening on the closing card.
 *
 * Layout (2026-12-04): a full-screen view portalled to <body>, so the app's
 * sidebar, phone header and phone nav never cover it. Top bar with a progress
 * track marking each stop; board and coach panel side by side on desktop,
 * stacked on a phone with the actions pinned to the bottom of the screen.
 *
 * It renders nothing if /coach/watch/availability says no (open to every student since 2026-12-09).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Chess } from "chess.js";
import { MotionConfig, motion } from "framer-motion";
import {
  ArrowLeft, ArrowRight, Lightbulb, MessageSquareOff, MessageSquareText, Pause, Play, RotateCcw, SkipForward, X,
} from "lucide-react";

import { API } from "@/App";
import BoardSoundToggle from "@/components/BoardSoundToggle";
import LichessBoard from "@/components/LichessBoard";
import { Button } from "@/components/ui/button";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { EXPERIENCE_V1_ENABLED } from "@/lib/experience";

import spokenChess from "./spokenChess";
import EvalBar from "@/components/EvalBar";
import useBrowserEngine from "@/hooks/useBrowserEngine";
import useIsPhone from "@/hooks/useIsPhone";
import useLineBoard from "@/hooks/useLineBoard";
import LineBoardPanel, { LineBoardButtons, LineBoardHint } from "./LineBoardPanel";
import PreparingCard from "./watchPreparing";
import { CaptureTray, GlowCard, LineGlow, Reveal, StopFlash, TiltCard } from "./watchEffects";
import { beatPieces, lineAt, planStop, replaySan, stepArrows, stepsOfLine } from "./watchSteps";

const GAME_STEP_MS = 420;
const LINE_STEP_MS = 750;
const POLL_MS = 5000;
// While the student is watching and the coach is still writing the later stops.
const WRITING_POLL_MS = 2500;
const MAX_MISSES = 5;
const NOTE_MS = 4000;
// An empty list clears the board's last-move marks; null leaves the old ones lit.
const NO_MARKS = [];
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

// Label, arrow brush and colours per line. Brush NAMES only: a hex colour turns blue.
const TONE = {
  blue: { chip: "bg-blue-500/15 text-blue-700 dark:text-blue-300", dot: "bg-blue-500" },
  red: { chip: "bg-red-500/15 text-red-700 dark:text-red-300", dot: "bg-red-500" },
  green: { chip: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300", dot: "bg-emerald-500" },
  yellow: { chip: "bg-amber-500/15 text-amber-700 dark:text-amber-300", dot: "bg-amber-500" },
};
const line = (label, brush) => ({ label, brush, ...TONE[brush] });
const LINE_STYLE = {
  played: line("In the game", "blue"),
  your_level: line("Natural at your level", "red"),
  your_level_2: line("Another natural move", "red"),
  stronger: line("Stronger players", "green"),
  trap: line("Trap", "yellow"),
  book: line("Main move", "green"),
  known_trap: line("The trap", "yellow"),
  looks_free: line("The capture", "red"),
  best: line("Best move", "green"),
  // The viewer's own move at a stop, read by Stockfish (scope section 12).
  yours: line("Your move", "blue"),
  // At the opponent's stop the viewer guesses their move: it is not "your move" (Step 7).
  guess: line("Your guess", "blue"),
  // Your move was played, but the line after it did not happen: the punishment
  // the opponent missed (2026-12-08). Never labelled "In the game".
  missed: line("What they could have played", "red"),
  // Their mistake, and the punishment you missed (2026-12-09: stops on both sides).
  missed_you: line("What you could have played", "green"),
  // A master game for an opening objective (scope section 16): its moves are the lesson.
  master: line("In the master game", "blue"),
};

const EVAL_MOVETIME_MS = 400;   // under the game's 420 ms per move, so the bar keeps up

/** Stockfish's view of `fen` for the bar, white's point of view. */
async function evalOf(analyse, fen) {
  let board;
  try {
    board = new Chess(fen);
  } catch {
    return null;
  }
  if (board.isCheckmate()) return { cp: null, mate: null, mated: board.turn() === "w" ? "white" : "black" };
  if (board.isGameOver()) return { cp: 0, mate: null, mated: null };
  const res = await analyse(fen, { movetime: EVAL_MOVETIME_MS });
  const s = res?.lines?.[1]?.score;
  if (s == null) return null;
  const white = board.turn() === "w" ? s : -s;
  if (Math.abs(white) >= 9000) {
    const n = 10000 - Math.abs(white);
    return { cp: null, mate: white > 0 ? n : -n, mated: null };
  }
  return { cp: white, mate: null, mated: null };
}

/**
 * The evaluation bar beside the board (Mohit, 2026-12-09: "a Stockfish evaluation bar at
 * the side"). Stockfish in the browser reads whatever the board shows: the game, a line,
 * the player's own move. Only the newest position is searched; positions passed by
 * while a search runs are skipped.
 */
function useLiveEval(fen) {
  const { state, analyse } = useBrowserEngine();
  const [ev, setEv] = useState(null);
  const latest = useRef(fen);
  const busy = useRef(false);
  const mounted = useRef(true);
  useEffect(() => () => { mounted.current = false; }, []);
  useEffect(() => {
    latest.current = fen;
    const t = setTimeout(async () => {
      if (busy.current) return;      // the running search picks up the newest position
      busy.current = true;
      let target;
      do {
        target = latest.current;
        // eslint-disable-next-line no-await-in-loop
        const res = await evalOf(analyse, target);
        if (!mounted.current) return;
        if (res) setEv(res);
      } while (latest.current !== target);
      busy.current = false;
    }, 120);
    return () => clearTimeout(t);
  }, [fen, analyse]);
  return { ev, available: state !== "failed" };
}

/** The style for a beat's board: the played line that did not happen is "missed". */
function styleFor(stop, board, isModel = false) {
  if (board === "position") return null;
  if (board === "yours" && stop?.is_user === false) return LINE_STYLE.guess;
  if (isModel && board === "played") return LINE_STYLE.master;
  // The part of a missed punishment that was really played: your move and their reply.
  if (board === "game") return LINE_STYLE.played;
  if (board === "played" && stop?.lines?.played && stop.lines.played.happened === false) {
    return stop.is_user === false ? LINE_STYLE.missed_you : LINE_STYLE.missed;
  }
  return LINE_STYLE[board] || null;
}

const STOP_KIND = {
  opening: "The opening", known_trap: "A known trap", looks_free: "Why not take?", model: "A master game",
  their_gift: "Their mistake",
};

/**
 * The help this stop showed before the student's move, kept with the answer (Step 6b;
 * the server's answer_memory.watch_help, which never lets it go lower). The first beat is
 * only a question, so the labels above are what can help: "Why not take?" names a move
 * (hint), "A known trap" names the idea, anything else is the stop alone.
 */
export function stopHelp(stop) {
  const kinds = new Set(stop?.kinds || []);
  if (kinds.has("looks_free")) return "hint";
  if (kinds.has("known_trap") || kinds.has("their_gift")) return "idea_named";
  return "stop_cued";
}

const sentenceCase = (t) => (t ? t[0].toUpperCase() + t.slice(1) : "");

/** "move 25", "moves 25 and 30", "moves 25, 30 and 34". */
export function movesList(moves) {
  const n = (moves || []).map(String);
  if (n.length <= 1) return `move ${n[0] || ""}`.trim();
  return `moves ${n.slice(0, -1).join(", ")} and ${n[n.length - 1]}`;
}

/** "Carlsen vs Dubov, Lindores Abbey 2020" from the model game's facts. */
const surname = (name) => (name || "").split(",")[0].trim();
function modelTitle(model) {
  const who = `${surname(model.white)} vs ${surname(model.black)}`;
  const where = [model.event, model.year].filter(Boolean).join(" ");
  return where ? `${who}, ${where}` : who;
}

/** "Dubov won with Black." / "The game was drawn." from the model game's result. */
function modelResult(model) {
  if (model.result === "1-0") return `${surname(model.white)} won with White.`;
  if (model.result === "0-1") return `${surname(model.black)} won with Black.`;
  return model.result === "1/2-1/2" ? "The game was drawn." : "";
}

/** [from, to] of a SAN move in a position, or null. */
function squaresOf(fen, san) {
  try {
    const mv = new Chess(fen).move(san);
    return [mv.from, mv.to];
  } catch {
    return null;
  }
}

const ANSWER_NOTE = {
  played: "That is what was played in the game.",
  your_level: "That is a natural move at your level.",
  your_level_2: "That is another natural move at your level.",
  stronger: "That is the move stronger players look at.",
  book: "That is a main move here.",
  looks_free: "That is the capture nobody played.",
  best: "That is the best move here.",
};

const bare = (san) => (san || "").replace(/[+#]/g, "");

/** fens[i] = the position after i moves; squares[i] = [from, to] of move i. */
function replayUci(startFen, ucis) {
  const chess = startFen ? new Chess(startFen) : new Chess();
  const fens = [chess.fen()];
  const squares = [];
  for (const u of ucis) {
    try {
      chess.move({ from: u.slice(0, 2), to: u.slice(2, 4), promotion: u[4] || "q" });
    } catch {
      break;
    }
    fens.push(chess.fen());
    squares.push([u.slice(0, 2), u.slice(2, 4)]);
  }
  return { fens, squares };
}

/** If the voice has not started this long after a beat begins, the board stops waiting for it. */
const VOICE_START_MS = 2500;

/**
 * speak(text) says a line. speakTimed(chunks, onStep, onDone) says a beat in pieces and
 * calls onStep(step) as each piece starts, so a move lands when the voice names it, and
 * onDone() when the voice ends (or never starts). It returns false when there is no voice.
 */
function useVoice(on) {
  const token = useRef(0);
  useEffect(() => () => window.speechSynthesis?.cancel(), []);
  const speak = useCallback((text) => {
    const synth = window.speechSynthesis;
    token.current += 1;
    if (!on || !synth || !text) return;
    synth.cancel();
    synth.speak(new SpeechSynthesisUtterance(spokenChess(text)));
  }, [on]);
  const speakTimed = useCallback((chunks, onStep, onDone) => {
    const synth = window.speechSynthesis;
    if (!on || !synth || !chunks.length || typeof window.SpeechSynthesisUtterance === "undefined") return false;
    synth.cancel();
    token.current += 1;
    const mine = token.current;
    const live = () => token.current === mine;
    let started = false;
    let done = false;
    const finish = () => {
      if (done || !live()) return;
      done = true;
      onDone();
    };
    const watchdog = setTimeout(() => { if (!started) finish(); }, VOICE_START_MS);
    chunks.forEach((c, k) => {
      const u = new window.SpeechSynthesisUtterance(c.text);
      u.onstart = () => {
        started = true;
        if (live() && !done && c.step !== null) onStep(c.step);
      };
      if (k === chunks.length - 1) {
        u.onend = () => { clearTimeout(watchdog); finish(); };
      }
      u.onerror = () => { clearTimeout(watchdog); finish(); };
      synth.speak(u);
    });
    return true;
  }, [on]);
  return { speak, speakTimed };
}

/** The opening note, from the server's facts only. */
function noteText(note) {
  if (!note) return "";
  const who = note.is_user ? "You" : "Your opponent";
  return `${note.name}. A main move here is ${note.main_san}. ${who} played ${note.played_san}.`;
}

/** How long a piece of the coach's words takes to read. */
const readingMs = (text) => Math.max(500, (text || "").trim().split(/\s+/).length * 170);

/** Move number of the position after `ply` half-moves (ply 0 = before move 1). */
const moveNumberAt = (ply) => Math.max(1, Math.ceil(ply / 2));

// ── Shared pieces of the look ──────────────────────────────────────────────

const PILL = "h-11 rounded-full px-5 text-note font-semibold gap-2";
const EYEBROW = "text-meta font-semibold uppercase tracking-[0.14em]";

function Eyebrow({ children, className = "" }) {
  return <div className={`${EYEBROW} text-muted-foreground ${className}`}>{children}</div>;
}

function Chip({ children, className = "", ...rest }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-meta font-semibold uppercase tracking-[0.08em] ${className}`}
          {...rest}>
      {children}
    </span>
  );
}

/** The coach's words, a piece at a time: the ones still to come keep their place, unseen. */
function SpokenPieces({ pieces, upto }) {
  return (
    <p className="text-body" data-testid="watch-say">
      {pieces.map((p, n) => (n <= upto
        ? <Reveal key={n} as="span" text={p.text} />
        : <span key={n} className="invisible">{p.text}</span>))}
    </p>
  );
}

/** Locks page scroll while the view is open. */
function useScrollLock() {
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, []);
}

/** The game page's address with one search parameter taken out (the history entry is kept). */
function dropParam(name) {
  try {
    const url = new URL(window.location.href);
    if (!url.searchParams.has(name)) return;
    url.searchParams.delete(name);
    window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  } catch {
    /* The address stays as it is. */
  }
}

const SAME_IDEA_KEY = (gameId) => `watch-same-idea:${gameId}`;

/** The "another game" offers this Watch viewing has made: {plies, games}. Kept for the tab so a
 *  student who opened one and came back is not offered more than two in all (scope part B). */
export function sameIdeaShown(gameId) {
  try {
    const v = JSON.parse(window.sessionStorage.getItem(SAME_IDEA_KEY(gameId)) || "null");
    if (v && Array.isArray(v.plies) && Array.isArray(v.games)) return v;
  } catch {
    /* Nothing kept. */
  }
  return { plies: [], games: [] };
}

function keepSameIdeaShown(gameId, value) {
  try {
    if (value) window.sessionStorage.setItem(SAME_IDEA_KEY(gameId), JSON.stringify(value));
    else window.sessionStorage.removeItem(SAME_IDEA_KEY(gameId));
  } catch {
    /* Not kept: at worst the limit counts from zero again. */
  }
}

/** Where this game page was opened from: Watch of another game, at a stop (the "Show me" of an
 *  "another game" card). The ids come from the address, so they are checked before use. */
function cameFromWatch() {
  const p = new URLSearchParams(window.location.search);
  const game = p.get("from_watch");
  const ply = p.get("from_ply");
  if (!game || !/^[\w:.-]{1,120}$/.test(game) || !/^\d{1,4}$/.test(ply || "")) return null;
  return { game, ply: Number(ply) };
}

export default function WatchWithCoach({ gameId, userColor, compact = false, navigate = null }) {
  const [available, setAvailable] = useState(false);
  const [open, setOpen] = useState(false);
  // Back from another game: Watch opens again and goes on after the stop it was at.
  const [resumePly, setResumePly] = useState(null);
  const [back, setBack] = useState(null);

  // The address keeps ?watch= until Watch is closed: the review page remounts its header while
  // it loads the game, and a note already taken out of the address would be lost.
  useEffect(() => {
    const w = new URLSearchParams(window.location.search).get("watch");
    if (w && /^\d{1,4}$/.test(w)) {
      setResumePly(Number(w));
      setOpen(true);
    } else {
      setResumePly(null);
      setOpen(false);
    }
    setBack(cameFromWatch());
  }, [gameId]);

  const go = useCallback((to) => {
    if (navigate) navigate(to);
    else window.location.assign(to);
  }, [navigate]);
  const openGame = useCallback((to) => {
    setOpen(false);
    go(to);
  }, [go]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`${API}/coach/watch/availability`, { credentials: "include" });
        const body = res.ok ? await res.json() : null;
        if (alive) setAvailable(Boolean(body?.available));
      } catch {
        /* The review renders without Watch. */
      }
    })();
    return () => { alive = false; };
  }, []);

  if (!available || !gameId) return null;
  if (back) {
    return (
      <div className={compact ? "ml-auto shrink-0" : "flex justify-center"}>
        <Button onClick={() => go(`/game/${encodeURIComponent(back.game)}?watch=${back.ply}`)}
                variant={compact ? "ghost" : "default"}
                className={compact ? "h-11 gap-2 px-3 text-note font-semibold" : PILL}
                data-testid="watch-back-to-watch">
          <ArrowLeft className="w-4 h-4" /> Back to Watch
        </Button>
      </div>
    );
  }
  const start = () => {
    setResumePly(null);
    setOpen(true);
  };
  return (
    <div className={compact ? "ml-auto shrink-0" : "flex justify-center"}>
      <Button onClick={start} variant={compact ? "ghost" : "default"}
              className={compact ? "h-11 gap-2 px-3 text-note font-semibold" : PILL}
              aria-label="Watch with coach" data-testid="watch-open">
        <Play className="w-4 h-4 fill-current" /> {compact ? "Watch" : "Watch with coach"}
      </Button>
      {open && createPortal(
        <WatchOverlay gameId={gameId} userColor={userColor} onClose={() => { setOpen(false); dropParam("watch"); }}
                      resumePly={resumePly} onOpenGame={openGame} />,
        document.body,
      )}
    </div>
  );
}

/**
 * Is there something to watch yet? A finished session, or a game whose stops are being written
 * now: the board plays to the first one meanwhile. Not when the coach's computer is off and no
 * stop is written, since then nothing is coming.
 */
function watchable(body) {
  if (!body?.session) return false;
  if (body.state === "ready" || body.state === "no_moment") return true;
  if (body.state !== "preparing" || !body.session.partial) return false;
  return body.progress?.worker_online !== false || body.session.stops.length > 0;
}

/**
 * What to watch after the server's next answer. More stops may come, but none is taken away from
 * a student who is already past it (a game built again starts with none).
 */
function nextSession(was, next) {
  if (!was?.partial || !next.partial) return next;
  if (next.stops.length < was.stops.length) return was;
  return next.stops.length === was.stops.length && next.next_ply === was.next_ply ? was : next;
}

/** The later stops are not coming: the game plays on with the ones written, if there are any. */
function cutShort(was) {
  if (!was?.partial) return was;
  return was.stops.length ? { ...was, partial: false, next_ply: null, cut: true } : null;
}

export function WatchOverlay({ gameId, userColor, onClose, backLabel = "Back to the review", resumePly = null,
                              onOpenGame = null }) {
  const [data, setData] = useState(null); // {state, session?}
  const [error, setError] = useState(false);
  // What the student is watching. An answer without a session never takes the board away.
  const [session, setSession] = useState(null);
  useScrollLock();

  useEffect(() => {
    let alive = true;
    let timer = null;
    let misses = 0;
    const load = async (method) => {
      try {
        const res = await fetch(`${API}/coach/watch/${gameId}`, { method, credentials: "include" });
        if (!res.ok) throw new Error(String(res.status));
        const body = await res.json();
        if (!alive) return;
        misses = 0;
        setData(body);
        if (watchable(body)) setSession((was) => nextSession(was, body.session));
        else if (body.state === "no_lesson") setSession(null);
        else if (body.state === "failed") setSession(cutShort);
        // A ready lesson can be partial too: old stops the server is still checking (R155).
        if (body.state === "preparing" || (body.state === "ready" && body.session?.partial)) {
          timer = setTimeout(() => load("GET"), body.session?.partial ? WRITING_POLL_MS : POLL_MS);
        }
      } catch {
        if (!alive) return;
        // A slow server answers 504 now and then; one bad answer must not freeze the
        // card for good (2026-12-07: polling stopped at the first 504). A failed
        // press is retried as a press (the route returns the state if already queued).
        misses += 1;
        if (misses >= MAX_MISSES) {
          setError(true);
          setSession(cutShort);
        } else timer = setTimeout(() => load(method), POLL_MS * 2);
      }
    };
    load("POST");
    return () => { alive = false; clearTimeout(timer); };
  }, [gameId]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const preparing = !error && (!data || data.state === "preparing");

  return (
    // Portalled outside the app root, so it carries the app's theme scope itself.
    <div className={`fixed inset-0 z-[100] flex flex-col bg-background text-foreground ${EXPERIENCE_V1_ENABLED ? "experience-v1" : ""}`}
         role="dialog" aria-modal="true" aria-label="Watch with coach" data-testid="watch-overlay">
      <MotionConfig reducedMotion="user">
      {session ? (
        <WatchPlayer session={session} userColor={userColor} onClose={onClose} backLabel={backLabel}
                     followUp={data?.follow_up} offline={data?.progress?.worker_online === false}
                     resumePly={resumePly} onOpenGame={onOpenGame} />
      ) : (
        <>
          <TopBar onClose={onClose} />
          <div className="flex flex-1 items-center justify-center px-4 py-10">
            <div className="w-full max-w-md rounded-panel border border-border bg-card p-6 shadow-xl shadow-black/5 md:p-8">
              <Eyebrow className="text-primary">Watch with coach</Eyebrow>
              {preparing ? (
                <PreparingCard progress={data?.progress} />
              ) : (
                <p className="mt-3 font-serif text-title text-foreground" style={{ textWrap: "balance" }}
                   data-testid="watch-status">
                  {data?.state === "unsupported"
                    ? "Watch with coach works on standard chess games only."
                    : data?.state === "no_lesson"
                    ? "Your coach can't show this lesson properly, so there is nothing to watch for this game. The review is still there for you."
                    : "Your coach could not prepare this game. Please try again later."}
                </p>
              )}
              <Button variant="outline" onClick={onClose} className={`${PILL} mt-6`}>
                {backLabel}
              </Button>
            </div>
          </div>
        </>
      )}
      </MotionConfig>
    </div>
  );
}

/**
 * A master game for an opening objective (scope section 16): the game that reached the
 * lesson's position, watched with the same player. Open to every student; the server finds
 * and builds it on the first ask, in seconds.
 */
export function ModelWatchOverlay({ fen, move, color, onClose, backLabel = "Back to the lesson" }) {
  const [data, setData] = useState(null); // {state, session} | {failed: 404|503|...}
  useScrollLock();

  useEffect(() => {
    let alive = true;
    const qs = new URLSearchParams({ fen, color });
    if (move) qs.set("move", move);
    fetch(`${API}/coach/watch/model?${qs}`, { credentials: "include" })
      .then((res) => (res.ok ? res.json() : Promise.reject(res.status)))
      .then((body) => alive && setData(body))
      .catch((status) => alive && setData({ failed: typeof status === "number" ? status : 0 }));
    return () => { alive = false; };
  }, [fen, move, color]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const ready = data?.state === "ready" && data.session;
  return (
    <div className={`fixed inset-0 z-[100] flex flex-col bg-background text-foreground ${EXPERIENCE_V1_ENABLED ? "experience-v1" : ""}`}
         role="dialog" aria-modal="true" aria-label="Watch a master game" data-testid="watch-model-overlay">
      <MotionConfig reducedMotion="user">
      {ready ? (
        <WatchPlayer session={data.session} userColor={color} onClose={onClose} backLabel={backLabel} />
      ) : (
        <>
          <TopBar onClose={onClose} />
          <div className="flex flex-1 items-center justify-center px-4 py-10">
            <div className="w-full max-w-md rounded-panel border border-border bg-card p-6 shadow-xl shadow-black/5 md:p-8">
              <Eyebrow className="text-primary">A master game</Eyebrow>
              <p className="mt-3 font-serif text-title text-foreground" style={{ textWrap: "balance" }}
                 data-testid="watch-status">
                {!data
                  ? "Finding a master game that reached this position..."
                  : data.failed === 404
                    ? "No master game reached this position yet."
                    : "The master games could not be reached. Please try again later."}
              </p>
              <Button variant="outline" onClick={onClose} className={`${PILL} mt-6`}>
                {backLabel}
              </Button>
            </div>
          </div>
        </>
      )}
      </MotionConfig>
    </div>
  );
}

/** Top bar: title and opening on the left, voice and close on the right. */
function TopBar({ onClose, voice, onVoice, opening, progress }) {
  return (
    <header className="relative shrink-0 border-b border-border bg-background/95 backdrop-blur"
            style={{ paddingTop: "env(safe-area-inset-top, 0px)" }}>
      <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4 lg:px-8">
        <div className="min-w-0 flex-1">
          <div className={`${EYEBROW} text-primary`}>Watch with coach</div>
          {opening && (
            <div className="truncate text-note text-muted-foreground" data-testid="watch-opening">
              {opening}
            </div>
          )}
        </div>
        {onVoice && (
          <BoardSoundToggle testId="watch-sound"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-foreground hover:bg-accent" />
        )}
        {onVoice && (
          <Button variant="ghost" size="sm" onClick={onVoice} aria-pressed={voice}
                  aria-label={voice ? "Turn the coach's voice off" : "Turn the coach's voice on"}
                  className="h-10 gap-2 rounded-full px-3 text-note" data-testid="watch-voice">
            {voice ? <MessageSquareText className="w-4 h-4" /> : <MessageSquareOff className="w-4 h-4" />}
            <span className="hidden sm:inline">{voice ? "Voice on" : "Voice off"}</span>
          </Button>
        )}
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close"
                className="h-10 w-10 rounded-full" data-testid="watch-close">
          <X className="w-5 h-5" />
        </Button>
      </div>
      {progress}
    </header>
  );
}

/** How far through the game the board is, with a marker at each stop. */
function ProgressTrack({ ply, lastPly, stops, stopIdx, phase }) {
  const pct = (p) => (lastPly > 0 ? Math.min(100, (p / lastPly) * 100) : 0);
  return (
    <div className="absolute inset-x-0 -bottom-px h-1 bg-border/60" aria-hidden="true">
      <div className="h-full bg-gradient-to-r from-primary/20 via-primary/70 to-primary transition-[width] duration-300 ease-out"
           style={{ width: `${pct(ply)}%` }} />
      <span className="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary shadow-[0_0_14px_4px_hsl(var(--primary)/0.65)] transition-[left] duration-300 ease-out"
            style={{ left: `${pct(ply)}%` }} />
      {stops.map((s, i) => {
        const done = i < stopIdx || (i === stopIdx && phase !== "running") || phase === "end";
        const here = i === stopIdx && phase === "stop";
        return (
          <span key={i} className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2" style={{ left: `${pct(s.ply)}%` }}>
            <motion.span
              className={`block h-3 w-3 rounded-full border-2 border-background ${
                done ? "bg-primary" : "bg-muted-foreground/50"} ${here ? "ring-4 ring-primary/30" : ""}`}
              animate={done ? { scale: [1, 1.7, 1] } : { scale: 1 }}
              transition={{ duration: 0.5 }} />
          </span>
        );
      })}
    </div>
  );
}

function WatchPlayer({ session, userColor, onClose, backLabel = "Back to the review", followUp = null, offline = false,
                      resumePly = null, onOpenGame = null }) {
  const stops = session.stops || [];
  const model = session.model || null;
  const game = useMemo(() => replayUci(null, session.moves || []), [session.moves]);
  const lastPly = game.fens.length - 1;
  // The move the board must not pass yet: the first stop the coach is still writing.
  const holdPly = session.partial && session.next_ply != null ? session.next_ply : null;

  const isPhone = useIsPhone();
  // Back from another game (the "another game" card): the game goes on after the stop it was at.
  const resumeAt = resumePly != null ? Math.min(Math.max(resumePly, 0), lastPly) : null;
  const [ply, setPly] = useState(resumeAt ?? 0);
  const [phase, setPhase] = useState("running"); // running | stop | end
  const [stopIdx, setStopIdx] = useState(() => (resumeAt == null ? 0 : stops.filter((s) => s.ply <= resumeAt).length));
  const [beatIdx, setBeatIdx] = useState(0);
  const [answering, setAnswering] = useState(false);
  const [answer, setAnswer] = useState(null); // {san, key}
  // The coach's reading of the viewer's own move: {loading} | {say, line, tier, ...} | {failed}.
  const [tried, setTried] = useState(null);
  // Step 7, a hint before the answer: the first wrong try gets a hint and one more try.
  const [attempt, setAttempt] = useState(1);
  const [hint, setHint] = useState(null);
  const answerRef = useRef(null);
  const [paused, setPaused] = useState(false);
  // Pause and try your own idea (docs/watch_explore_and_other_games_scope.md, phase 2 of
  // docs/intelligent_watch_scope.md): while the replay is paused, the student's own game takes
  // moves through the review page's line board. Model games never have session.explore.
  const lb = useLineBoard(session.game_id, { source: "watch" });
  const [voice, setVoice] = useState(false);
  // How far the beat on screen has got: which piece of its words is out, and how many
  // board steps have been played. `key` says which beat it is for.
  const [progress, setProgress] = useState({ key: "", piece: 0, step: 0 });
  const [replays, setReplays] = useState(0);
  const [answerFen, setAnswerFen] = useState(null);
  const { speak, speakTimed } = useVoice(voice);
  const stopIdxRef = useRef(0);
  // True while the voice is driving the board's moves for this beat (the timer waits).
  const [voiceLed, setVoiceLed] = useState(false);
  const reached = useRef(new Set());
  const finished = useRef(false);
  const note = session.opening_note || null;
  const [noteActive, setNoteActive] = useState(false);
  const noteDone = useRef(resumeAt != null);
  const trapToKnow = session.trap_to_know || null;
  const [trapStep, setTrapStep] = useState(null); // null = not showing the trap line
  const trapFrames = useMemo(
    () => (trapToKnow ? replaySan(START_FEN, trapToKnow.moves || []) : null), [trapToKnow],
  );
  const scrollRef = useRef(null);
  const currentBeatRef = useRef(null);
  const rememberRef = useRef(null);

  const stop = stops[stopIdx] || null;
  stopIdxRef.current = stopIdx;
  const beats = stop?.beats || [];
  const beat = phase === "stop" ? beats[beatIdx] : null;
  const plans = useMemo(() => (stop ? planStop(stop) : []), [stop]);
  const tryPlan = useMemo(() => {
    if (!stop || !tried?.say || !tried.line) return null;
    const own = stepsOfLine(tried.say, stop.fen, tried.line, 0, tried.line.length, "yours");
    return { base: own.base, baseMove: null, steps: own.steps, pieces: beatPieces(tried.say, own.steps) };
  }, [stop, tried]);
  const trying = phase === "stop" && beatIdx === 0 && tryPlan !== null;
  const plan = phase !== "stop" ? null : trying ? tryPlan : plans[beatIdx] || null;
  const planKey = plan ? `${stopIdx}|${beatIdx}|${trying ? "try" : "coach"}|${replays}` : "";
  const at = progress.key === planKey ? progress : { key: planKey, piece: 0, step: 0 };

  useEffect(() => {
    track(ANALYTICS_EVENTS.WATCH_STARTED, { stop_count: stops.length });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- once: more stops may still arrive

  // The opening note: the board waits on it for a moment while the game plays.
  useEffect(() => {
    if (!noteActive) return undefined;
    speak(noteText(note));
    const t = setTimeout(() => { setNoteActive(false); noteDone.current = true; }, NOTE_MS);
    return () => clearTimeout(t);
  }, [noteActive]); // eslint-disable-line react-hooks/exhaustive-deps

  // The game plays on until the next stop or the end.
  useEffect(() => {
    if (phase !== "running" || paused || noteActive) return undefined;
    if (note && !noteDone.current && ply === note.ply && (stop?.ply ?? holdPly ?? Infinity) > note.ply) {
      setNoteActive(true);
      return undefined;
    }
    const target = stop?.ply ?? holdPly ?? lastPly;
    if (ply >= target) {
      if (!stop && holdPly != null) return undefined;   // the coach is still writing this stop
      if (stop) {
        setPhase("stop");
        setBeatIdx(0);
        setAnswer(null);
        setTried(null);
        setAttempt(1);
        setHint(null);
        setAnswering(false);
        if (!reached.current.has(stopIdx)) {
          reached.current.add(stopIdx);
          track(ANALYTICS_EVENTS.WATCH_STOP_REACHED, { stop_index: stopIdx + 1, stop_count: stops.length });
        }
      } else {
        setPhase("end");
      }
      return undefined;
    }
    const t = setTimeout(() => setPly((p) => p + 1), GAME_STEP_MS);
    return () => clearTimeout(t);
  }, [phase, paused, noteActive, ply, stop, stopIdx, lastPly, stops.length, note, holdPly]);

  // The closing card's trap line plays from the start position.
  useEffect(() => {
    if (trapStep === null || !trapFrames) return undefined;
    if (trapStep >= trapFrames.fens.length - 1) return undefined;
    const t = setTimeout(() => setTrapStep((s) => s + 1), LINE_STEP_MS);
    return () => clearTimeout(t);
  }, [trapStep, trapFrames]);

  // The next piece of the words comes out, and the move it names lands with it.
  const showPiece = (key, pieces, n) => setProgress((was) => {
    const p = was.key === key ? was : { key, piece: 0, step: 0 };
    if (n <= p.piece) return p.key === was.key ? was : p;
    return { key, piece: n, step: Math.min(p.step + 1, pieces[n].upto) };
  });

  // With the voice on, the voice leads: each piece comes out as it is said (Mohit, 2026-12-09).
  useEffect(() => {
    if (!plan) return;
    setProgress({ key: planKey, piece: 0, step: 0 });
    const said = plan.pieces.map((p, n) => ({ text: p.spoken, step: n })).filter((p) => p.text.trim());
    const led = speakTimed(said, (n) => showPiece(planKey, plan.pieces, n), () => setVoiceLed(false));
    setVoiceLed(Boolean(led));
  }, [planKey, voice]); // eslint-disable-line react-hooks/exhaustive-deps

  // Moves play one at a time. With no voice, the words come out at reading speed and wait
  // for the moves they name, so the board always shows what the words on screen say.
  useEffect(() => {
    if (!plan) return undefined;
    const piece = plan.pieces[at.piece];
    let t;
    if (piece && at.step < piece.upto) {
      t = setTimeout(() => setProgress((was) => {
        const p = was.key === planKey ? was : at;
        return { ...p, step: Math.min(p.step + 1, plan.pieces[p.piece].upto) };
      }), LINE_STEP_MS);
    } else if (!voiceLed && at.piece < plan.pieces.length - 1) {
      t = setTimeout(() => showPiece(planKey, plan.pieces, at.piece + 1), readingMs(piece?.text));
    }
    return () => clearTimeout(t);
  }, [planKey, at.piece, at.step, voiceLed]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (phase === "end" && !finished.current) {
      finished.current = true;
      track(ANALYTICS_EVENTS.WATCH_FINISHED, { stop_count: stops.length });
    }
  }, [phase, stops.length]);

  // Keep the newest coach line, then the Remember card, in view (on a phone
  // they scroll beneath the pinned board).
  useEffect(() => {
    if (phase !== "stop" || beatIdx === 0) return;
    const el = (beatIdx >= beats.length - 1 && rememberRef.current) || currentBeatRef.current;
    el?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }, [phase, beatIdx, beats.length]);

  // A new stop or the end card starts at the top of the panel.
  useEffect(() => {
    if (phase !== "running") scrollRef.current?.scrollTo?.({ top: 0 });
  }, [phase, stopIdx]);

  const close = () => {
    if (phase !== "end") {
      track(ANALYTICS_EVENTS.WATCH_CLOSED, {
        exited_early: true, stop_index: reached.current.size, stop_count: stops.length,
      });
    }
    window.speechSynthesis?.cancel();
    onClose();
  };

  // What the board shows.
  let fen = game.fens[Math.min(ply, lastPly)];
  let lastMove = ply > 0 ? game.squares[Math.min(ply, lastPly) - 1] : null;
  let arrows = [];
  let boardLabel = null; // which line the board is playing, shown under it
  // The pieces taken are always counted from the start of the game. They were counted from the
  // stop itself while the coach talked, so the same board said "two pawns", then nothing.
  const trayBase = game.fens[0];
  if (phase === "running" && noteActive && note) {
    const sq = squaresOf(game.fens[Math.min(note.ply, lastPly)], note.main_san);
    if (sq) arrows = [[...sq, LINE_STYLE.book.brush]];
    boardLabel = LINE_STYLE.book;
  }
  if (phase === "end" && trapStep !== null && trapFrames) {
    const step = Math.min(trapStep, trapFrames.fens.length - 1);
    fen = trapFrames.fens[step];
    lastMove = step > 0 ? trapFrames.squares[step - 1] : null;
    if (trapFrames.squares[step]) arrows = [[...trapFrames.squares[step], LINE_STYLE.known_trap.brush]];
    boardLabel = LINE_STYLE.known_trap;
  }
  if (phase === "stop" && stop) {
    fen = stop.fen;
    lastMove = null;
    if (answering && answerFen) fen = answerFen;
    else if (plan) {
      const done = Math.min(at.step, plan.steps.length);
      const now = done > 0 ? plan.steps[done - 1] : null;
      fen = now ? now.fen : plan.base;
      lastMove = now ? now.move : plan.baseMove;
      const key = lineAt(plan.steps, done) || (trying ? "yours" : beat?.board);
      boardLabel = key ? styleFor(stop, key, Boolean(model)) : null;
      arrows = plan.steps.length ? stepArrows(plan.steps, done, stop.fen, (boardLabel || LINE_STYLE.played).brush) : [];
    }
  }

  // The game's own position at the paused move, and whether the student may play from it.
  const pausedFen = game.fens[Math.min(ply, lastPly)];
  const canExplore = Boolean(session.explore) && phase === "running" && paused && !noteActive
    && !(!stop && holdPly != null && ply >= holdPly);
  if (canExplore && lb.active) {
    fen = lb.fen;
    lastMove = lb.lastMove;
    arrows = lb.arrows;
    boardLabel = null;
  }
  // Play again (or a stop, or the end): the student's line goes, the game goes on from its move.
  const lbExit = lb.exit;
  // lb.prefetch is a new function on every render (it closes over the engine object): read it
  // through a ref so the search below runs once per paused position, not once per render.
  const lbPrefetch = useRef(lb.prefetch);
  lbPrefetch.current = lb.prefetch;
  useEffect(() => {
    if (!canExplore) lbExit();
  }, [canExplore, lbExit]);
  // While paused, the browser engine reads the position so the first reply comes at once.
  useEffect(() => {
    if (canExplore) lbPrefetch.current(pausedFen);
  }, [canExplore, pausedFen]);
  // On a phone the board is pinned and fills most of the screen: bring the hint, and then each
  // answer, in under the pinned board with its words first (the margins are the stop lines').
  // A wide screen has the panel beside the board: only scroll if it is out of view.
  const exploreRef = useRef(null);
  const lbSteps = lb.steps || [];
  const lbStepCount = lbSteps.length;
  const lbLastWhy = lbStepCount ? lbSteps[lbStepCount - 1].why_state : null;   // the why lands later
  useEffect(() => {
    if (!canExplore) return;
    const wide = typeof window !== "undefined" && window.matchMedia?.("(min-width: 1024px)")?.matches;
    exploreRef.current?.scrollIntoView?.({ block: wide ? "nearest" : "start", behavior: "smooth" });
  }, [canExplore, lb.active, lbStepCount, lbLastWhy]);

  const liveEval = useLiveEval(answering && answerFen ? answerFen : fen);

  const onAnswer = (m) => {
    const key = Object.keys(stop.lines).find(
      (k) => k !== "trap" && k !== "known_trap" && bare(stop.lines[k].san) === bare(m.san),
    );
    setAnswer({ san: m.san, key: key || null });
    setAnswerFen(m.fen);
    track(ANALYTICS_EVENTS.WATCH_STOP_ANSWERED, { stop_index: stopIdx + 1, action: "moved" });
    // Mohit, 2026-12-09: the viewer's own move is where the coach starts (scope section 12).
    setTried({ loading: true });
    const forStop = stopIdx;
    fetch(`${API}/coach/watch/${session.game_id}/try`, {
      method: "POST", credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ply: stop.ply, san: m.san, help: attempt > 1 ? "hint" : stopHelp(stop), attempt }),
    })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(String(res.status)))))
      .then((body) => {
        if (stopIdxRef.current !== forStop) return;
        setAnswering(false);
        setAnswerFen(null);
        setTried(body);
      })
      .catch(() => {
        if (stopIdxRef.current !== forStop) return;
        setTried({ failed: true });
        setTimeout(() => {
          setAnswering(false);
          setAnswerFen(null);
          setBeatIdx(1);
        }, 900);
      });
  };

  // The coach's reply sits under the pinned board on a phone: bring it into view.
  useEffect(() => {
    if (tried?.say) answerRef.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }, [tried]);

  const canRetry = attempt === 1 && Boolean(tried?.hint) && tried?.tier !== "best";

  const tryAgain = () => {
    track(ANALYTICS_EVENTS.WATCH_STOP_ANSWERED, { stop_index: stopIdx + 1, action: "try_again" });
    setAttempt(2);
    setHint(tried?.hint || null);
    setTried(null);
    setAnswer(null);
    setAnswerFen(null);
    setAnswering(true);
  };

  const showMe = () => {
    track(ANALYTICS_EVENTS.WATCH_STOP_ANSWERED, { stop_index: stopIdx + 1, action: "show_me" });
    // Step 6b: the lines were shown before any try at the student's own stop, so a later
    // try here is kept as having seen the answer. Fire and forget: the lesson goes on.
    if (stop?.is_user && !String(session.game_id || "").startsWith("model:")) {
      fetch(`${API}/coach/watch/${session.game_id}/line-shown`, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ply: stop.ply }),
      }).catch(() => {});
    }
    setAnswering(false);
    setBeatIdx(1);
  };

  const nextStop = () => {
    window.speechSynthesis?.cancel();
    setPly(stop.ply);
    setStopIdx((i) => i + 1);
    setPhase("running");
  };

  const replayStop = () => {
    setBeatIdx(1);
    setReplays((n) => n + 1);
  };

  const skip = () => {
    if (phase !== "running") return;
    if (noteActive) {
      setNoteActive(false);
      noteDone.current = true;
      return;
    }
    setPly(stop?.ply ?? holdPly ?? lastPly);
  };

  const showTrapLine = () => {
    track(ANALYTICS_EVENTS.WATCH_TRAP_LINE_SHOWN, { stop_count: stops.length });
    setTrapStep(0);
  };

  const lastBeat = phase === "stop" && beatIdx >= beats.length - 1 && beatIdx > 0;

  // Another game with the same idea (scope part B): asked once at the end of the student's own
  // stop, at most two offers in a viewing. Only the student's own games, never a model game.
  const [offer, setOffer] = useState(null); // {ply, game_id, move, text}
  const asked = useRef(new Set());
  const sameIdeaRef = useRef(null);
  const ownGame = !model && !String(session.game_id || "").startsWith("model:");
  useEffect(() => {
    if (resumeAt == null) keepSameIdeaShown(session.game_id, null);  // a new viewing: its own two offers
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- once, when the viewing starts
  useEffect(() => {
    if (!lastBeat || !stop?.is_user || !session.same_idea || !ownGame) return undefined;
    if (asked.current.has(stop.ply)) return undefined;
    asked.current.add(stop.ply);
    const shown = sameIdeaShown(session.game_id);
    if (shown.plies.length >= 2 || shown.plies.includes(stop.ply)) return undefined;
    let alive = true;
    const exclude = shown.games.map(encodeURIComponent).join(",");
    fetch(`${API}/coach/watch/${session.game_id}/same-idea?ply=${stop.ply}${exclude ? `&exclude=${exclude}` : ""}`,
          { credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .then((body) => {
        const o = body?.offer;
        if (!alive || !o?.game_id || !Number.isInteger(o.move) || !o.text) return;
        const now = sameIdeaShown(session.game_id);
        keepSameIdeaShown(session.game_id, { plies: [...now.plies, stop.ply], games: [...now.games, o.game_id] });
        setOffer({ ply: stop.ply, game_id: o.game_id, move: o.move, text: o.text });
        track(ANALYTICS_EVENTS.WATCH_SAME_IDEA_SHOWN, { stop_index: stopIdx + 1 });
      })
      .catch(() => {});
    return () => { alive = false; };
  }, [lastBeat, stop, session.same_idea, session.game_id, ownGame, stopIdx]);
  const offerHere = lastBeat && offer && offer.ply === stop?.ply ? offer : null;
  useEffect(() => {
    if (offerHere) sameIdeaRef.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }, [offerHere]);
  const openOffer = () => {
    if (!offerHere) return;
    track(ANALYTICS_EVENTS.WATCH_SAME_IDEA_OPENED, { stop_index: stopIdx + 1 });
    window.speechSynthesis?.cancel();
    const to = `/game/${encodeURIComponent(offerHere.game_id)}?move=${offerHere.move}`
      + `&from_watch=${encodeURIComponent(session.game_id)}&from_ply=${offerHere.ply}`;
    if (onOpenGame) onOpenGame(to);
    else window.location.assign(to);
  };
  const orientation = userColor === "black" ? "black" : "white";
  const toggleVoice = () => {
    if (voice) window.speechSynthesis?.cancel();
    setVoice((v) => !v);
  };

  // ── The actions for this moment: one row, pinned to the bottom on a phone ──
  let actions = null;
  // The board has reached a stop that is not written yet: there is nothing to press.
  const waiting = phase === "running" && !stop && holdPly != null && ply >= holdPly && !noteActive;
  if (phase === "running" && !waiting) {
    const playSkip = (
      <>
        <Button variant="outline" onClick={() => setPaused((p) => !p)} className={`${PILL} flex-1 lg:flex-none`}
                data-testid="watch-pause">
          {paused ? <Play className="w-4 h-4" /> : <Pause className="w-4 h-4" />}
          {paused ? "Play" : "Pause"}
        </Button>
        <Button onClick={skip} className={`${PILL} flex-[2] lg:flex-none`} data-testid="watch-skip">
          {stop || holdPly != null ? "Skip to the stop" : "Skip to the end"} <SkipForward className="w-4 h-4" />
        </Button>
      </>
    );
    // A line is open: on a phone the bar holds the line's own buttons (the panel sits under the
    // pinned board, too low for them); Back to the game brings Play and Skip back. A wide
    // screen keeps Play and Skip, and the panel shows the line's buttons.
    actions = canExplore && lb.active ? (
      <>
        <LineBoardButtons lb={lb} gameFen={pausedFen} size="default" className="flex w-full gap-2 lg:hidden"
                          buttonClassName="h-11 min-w-0 flex-1 rounded-full px-2 text-xs font-semibold leading-tight whitespace-normal" />
        <div className="hidden lg:contents">{playSkip}</div>
      </>
    ) : playSkip;
  } else if (phase === "stop" && stop) {
    if (beatIdx === 0 && tried?.loading) {
      actions = null;
    } else if (beatIdx === 0 && tried?.say && canRetry) {
      actions = (
        <>
          <Button onClick={tryAgain} className={`${PILL} flex-1 lg:flex-none`} data-testid="watch-try-again">
            <RotateCcw className="w-4 h-4" /> Try again
          </Button>
          <Button variant="outline" onClick={() => setBeatIdx(1)} className={`${PILL} flex-1 lg:flex-none`}
                  data-testid="watch-try-continue">
            Show me <ArrowRight className="w-4 h-4" />
          </Button>
        </>
      );
    } else if (beatIdx === 0 && tried?.say) {
      actions = (
        <Button onClick={() => setBeatIdx(1)} className={`${PILL} flex-1 lg:flex-none`}
                data-testid="watch-try-continue">
          Now the coach's lines <ArrowRight className="w-4 h-4" />
        </Button>
      );
    } else if (beatIdx === 0 && !answering) {
      actions = (
        <>
          <Button variant="outline" onClick={() => setAnswering(true)} className={`${PILL} flex-1 lg:flex-none`}
                  data-testid="watch-answer-move">
            I'll move a piece
          </Button>
          <Button onClick={showMe} className={`${PILL} flex-1 lg:flex-none`} data-testid="watch-show-me">
            Show me <ArrowRight className="w-4 h-4" />
          </Button>
        </>
      );
    } else if (answering && !answer) {
      actions = (
        <Button variant="outline" onClick={showMe} className={`${PILL} flex-1 lg:flex-none`}>
          Just show me <ArrowRight className="w-4 h-4" />
        </Button>
      );
    } else if (beatIdx > 0 && !lastBeat) {
      actions = (
        <Button onClick={() => setBeatIdx((i) => i + 1)} className={`${PILL} flex-1 lg:flex-none`}
                data-testid="watch-next-beat">
          Next <ArrowRight className="w-4 h-4" />
        </Button>
      );
    } else if (lastBeat) {
      actions = (
        <>
          <Button variant="outline" onClick={replayStop} className={`${PILL} flex-1 lg:flex-none`}
                  data-testid="watch-replay">
            <RotateCcw className="w-4 h-4" /> Replay
          </Button>
          <Button onClick={nextStop} className={`${PILL} flex-[2] lg:flex-none`} data-testid="watch-next-stop">
            {stopIdx + 1 < stops.length || holdPly != null ? "Next stop" : "Finish the game"} <ArrowRight className="w-4 h-4" />
          </Button>
        </>
      );
    }
  } else if (phase === "end") {
    actions = (
      <Button onClick={close} className={`${PILL} flex-1 lg:flex-none`} data-testid="watch-back">
        {backLabel}
      </Button>
    );
  }

  return (
    <>
      <TopBar
        onClose={close}
        voice={voice}
        onVoice={toggleVoice}
        opening={model ? modelTitle(model) : session.opening}
        progress={<ProgressTrack ply={phase === "end" ? lastPly : ply} lastPly={lastPly} stops={stops}
                                 stopIdx={stopIdx} phase={phase} />}
      />
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden overscroll-contain">
        <div className="mx-auto grid max-w-6xl items-start gap-4 px-4 pb-32 lg:grid-cols-[minmax(0,1fr)_minmax(0,440px)] lg:gap-10 lg:px-8 lg:pb-10 lg:pt-8">
          {/* Board: pinned under the top bar on a phone, so the coach's lines
              scroll beneath it and the move being played stays in sight. */}
          <div className="sticky top-0 z-[5] -mx-4 bg-background px-4 pb-1 pt-4 lg:top-8 lg:mx-0 lg:bg-transparent lg:p-0">
          <div className="relative isolate mx-auto w-full max-w-[min(640px,calc(100dvh_-_26rem))] lg:mr-0 lg:max-w-[min(640px,calc(100dvh_-_11rem))]">
            <LineGlow tone={boardLabel?.brush || (phase === "stop" ? "yellow" : "primary")} />
            <div className="flex items-stretch gap-2">
            {liveEval.available && (
              <EvalBar evalCp={liveEval.ev?.cp ?? null} mateIn={liveEval.ev?.mate ?? null}
                       matedSide={liveEval.ev?.mated ?? null} orientation={orientation} />
            )}
            <div className="min-w-0 flex-1">
            <motion.div
              key={phase === "stop" ? `stop-${stopIdx}` : "board"}
              className="relative aspect-square w-full rounded-card shadow-[0_24px_60px_-24px_rgba(0,0,0,0.6)] ring-1 ring-border"
              initial={false}
              animate={phase === "stop" ? { scale: [1, 1.035, 1] } : { scale: 1 }}
              transition={{ duration: 0.7, ease: "easeOut" }}
            >
            <div className="h-full w-full overflow-hidden rounded-card">
              <LichessBoard
                fen={fen}
                orientation={orientation}
                arrows={arrows}
                lastMove={lastMove || (answering ? null : NO_MARKS)}
                interactive={answering || canExplore}
                viewOnly={answering ? false : canExplore ? lb.busy : true}
                movableColor={answering ? stop?.mover : null}
                /* A small board has no room for a name on every square: letters on the edge. */
                showCoordinates={!isPhone}
                edgeCoordinates={isPhone}
                onMove={answering ? onAnswer
                  : canExplore ? (m) => lb.play(pausedFen, m.from, m.to, m.promotion) : undefined}
              />
            </div>
            {phase === "stop" && stop && (
              <StopFlash id={stopIdx} title={`Stop ${stopIdx + 1}`} subtitle={`Move ${stop.move_number}`} />
            )}
            </motion.div>
            </div>
            </div>
            <div className="mt-2 flex min-h-7 items-center justify-between gap-3 lg:mt-3">
              <span className="text-note tabular-nums text-muted-foreground">
                {phase === "stop" && stop ? `Move ${stop.move_number}` : `Move ${moveNumberAt(Math.min(ply, lastPly))}`}
              </span>
              {boardLabel && (
                <motion.span key={boardLabel.label} initial={{ opacity: 0, x: 8 }} animate={{ opacity: 1, x: 0 }}>
                  <Chip className={boardLabel.chip}>
                    <span className={`h-1.5 w-1.5 rounded-full ${boardLabel.dot}`} /> {boardLabel.label}
                  </Chip>
                </motion.span>
              )}
            </div>
            {(phase !== "end" || trapStep !== null) && (
              <div className="mt-2">
                <CaptureTray baseFen={trayBase} fen={fen} userColor={userColor} />
              </div>
            )}
          </div>
          </div>

          {/* Coach panel */}
          <section className="min-w-0 rounded-panel border border-border bg-card p-5 text-card-foreground shadow-xl shadow-black/5 md:p-7"
                   aria-live="polite">
            {phase === "running" && (
              <motion.div className="space-y-5" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
                <div className="flex items-center gap-2">
                  <span className={`h-2 w-2 rounded-full ${paused && !waiting ? "bg-muted-foreground" : "animate-pulse bg-primary"}`} />
                  <Eyebrow>{waiting ? "Your coach is thinking" : paused ? "Paused" : "Playing the game"}</Eyebrow>
                </div>
                {!(noteActive && note) && (
                  <div data-testid="watch-running">
                    <Reveal className="font-serif text-title"
                            text={waiting
                              ? (offline
                                ? "Your coach's computer is off right now. This stop will be ready when it is back on."
                                : "Your coach is getting this stop ready.")
                              : !stop && holdPly != null
                              ? "Your coach is getting the next stop ready while the game plays."
                              : stops.length === 0
                              ? "This game had no moment worth stopping for. You played what stronger players play."
                              : stop
                                ? `Stop ${stopIdx + 1}${session.partial ? "" : ` of ${stops.length}`} is coming up at move ${stop.move_number}.`
                                : "Playing on to the end of the game."} />
                  </div>
                )}
                {canExplore && (
                  <div ref={exploreRef} className="scroll-mt-[calc(min(100vw_-_2rem,100dvh_-_26rem)_+_9rem)] scroll-mb-28 lg:scroll-mt-8 lg:scroll-mb-8"
                       data-testid="watch-explore">
                    {lb.active ? <LineBoardPanel lb={lb} gameFen={pausedFen} buttonsClassName="hidden lg:flex" /> : <LineBoardHint />}
                  </div>
                )}
                {noteActive && note && (
                  <motion.div className="space-y-2" data-testid="watch-note"
                              initial={{ opacity: 0, y: 12, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}>
                    <Eyebrow className="text-primary">Move {note.move_number} · the opening</Eyebrow>
                    <p className="font-serif text-title" style={{ textWrap: "balance" }}>{note.name}</p>
                    <p className="text-body text-muted-foreground">{noteText(note)}</p>
                  </motion.div>
                )}
              </motion.div>
            )}

            {phase === "stop" && stop && (
              <motion.div key={`stop-${stopIdx}`} className="space-y-5" data-testid="watch-stop"
                          initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }}
                          transition={{ delay: 0.9, duration: 0.4 }}>
                <div className="flex flex-wrap items-center gap-2">
                  <Chip className="bg-primary text-primary-foreground">
                    Stop {stopIdx + 1}{session.partial ? "" : ` of ${stops.length}`}
                  </Chip>
                  <Chip className="bg-muted text-muted-foreground">Move {stop.move_number}</Chip>
                  {(stop.kinds || []).map((k) => STOP_KIND[k]).filter(Boolean).map((label) => (
                    <Chip key={label} className="bg-muted text-muted-foreground">{label}</Chip>
                  ))}
                </div>
                <Reveal className="font-serif text-title" text={beats[0]?.say} delay={1.0} />

                {answering && !answer && (
                  <div className="rounded-card bg-muted px-4 py-3">
                    {hint && (
                      <p className="mb-1 flex items-start gap-2 text-body font-medium" data-testid="watch-hint-held">
                        <Lightbulb className="mt-1 h-4 w-4 shrink-0 text-primary" />
                        <span>{hint}</span>
                      </p>
                    )}
                    <p className="text-note text-muted-foreground">
                      {hint ? "Try another move on the board." : "Move a piece on the board."}
                    </p>
                  </div>
                )}
                {answer && tried?.say && (
                  <div ref={answerRef} className="scroll-mb-28 rounded-card bg-muted px-4 py-3 lg:scroll-mb-8" data-testid="watch-answer">
                    <Chip className={`${styleFor(stop, "yours").chip} mb-2`}>{styleFor(stop, "yours").label}</Chip>
                    <p className="text-body leading-relaxed" data-testid="watch-try-say">{tried.say}</p>
                    {canRetry && beatIdx === 0 && (
                      <p className="mt-2 flex items-start gap-2 text-body font-medium" data-testid="watch-try-hint">
                        <Lightbulb className="mt-1 h-4 w-4 shrink-0 text-primary" />
                        <span>{tried.hint}</span>
                      </p>
                    )}
                  </div>
                )}
                {answer && !tried?.say && (
                  <p className="rounded-card bg-muted px-4 py-3 text-note" data-testid="watch-answer">
                    You chose <span className="font-semibold">{answer.san}</span>.{" "}
                    {tried?.loading ? "Your coach is looking at it..."
                      : (answer.key === "played" && model ? "That is what the master played."
                        : answer.key ? ANSWER_NOTE[answer.key] : "Let's see what the coach looked at.")}
                  </p>
                )}

                {beatIdx > 0 && (
                  <ol className="relative space-y-5 border-l border-border pl-5">
                    {beats.slice(1, beatIdx + 1).map((b, i) => {
                      const style = styleFor(stop, b.board, Boolean(model));
                      const current = i + 1 === beatIdx;
                      const newLabel = style && (i === 0 || beats[i].board !== b.board);
                      return (
                        <li key={i} ref={current ? currentBeatRef : null}
                            className={`relative transition-opacity duration-300 scroll-mt-[calc(min(100vw_-_2rem,100dvh_-_26rem)_+_9rem)] scroll-mb-28 lg:scroll-mt-8 lg:scroll-mb-8 ${current ? "" : "opacity-55"}`}>
                          <span className={`absolute -left-[26px] top-2 h-2.5 w-2.5 rounded-full ring-4 ring-card ${
                            style ? style.dot : "bg-muted-foreground"}`} />
                          {newLabel && <Chip className={`mb-2 ${style.chip}`}>{style.label}</Chip>}
                          {current && plan && !trying
                            ? <SpokenPieces pieces={plan.pieces} upto={at.piece} />
                            : <p className="text-body">{b.say}</p>}
                        </li>
                      );
                    })}
                  </ol>
                )}

                {lastBeat && stop.remember && (
                  <motion.div ref={rememberRef} initial={{ opacity: 0, y: 16, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }}
                              transition={{ type: "spring", stiffness: 220, damping: 20, delay: 0.3 }} className="scroll-mt-[calc(min(100vw_-_2rem,100dvh_-_26rem)_+_9rem)] scroll-mb-28 lg:scroll-mt-8 lg:scroll-mb-8" data-testid="watch-remember">
                    <GlowCard innerClassName="bg-[linear-gradient(135deg,hsl(var(--primary)/0.16),hsl(var(--card)))] p-4">
                    <div className="mb-2 flex items-center gap-2">
                      <Lightbulb className="h-4 w-4 text-primary" />
                      <span className={`${EYEBROW} text-primary`}>Remember</span>
                    </div>
                    <p className="text-body font-medium">{stop.remember}</p>
                    </GlowCard>
                  </motion.div>
                )}

                {offerHere && (
                  <motion.div ref={sameIdeaRef} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}
                              transition={{ duration: 0.3, delay: 0.4 }}
                              className="scroll-mt-[calc(min(100vw_-_2rem,100dvh_-_26rem)_+_9rem)] scroll-mb-28 lg:scroll-mt-8 lg:scroll-mb-8"
                              data-testid="watch-same-idea">
                    <div className="flex flex-col gap-3 rounded-2xl border border-border bg-card p-4 sm:flex-row sm:items-center">
                      <p className="min-w-0 flex-1 text-body">{offerHere.text}</p>
                      <Button variant="outline" onClick={openOffer} className={`${PILL} shrink-0`}
                              data-testid="watch-same-idea-open">
                        Show me <ArrowRight className="w-4 h-4" />
                      </Button>
                    </div>
                  </motion.div>
                )}
              </motion.div>
            )}

            {phase === "end" && (
              <div className="space-y-5" data-testid="watch-end">
                <Eyebrow className="text-primary">End of the game</Eyebrow>
                <p className="font-serif text-title" style={{ textWrap: "balance" }}>
                  {stops.length
                    ? "What to remember from this game"
                    : "This game had no moment worth stopping for. You played what stronger players play."}
                </p>
                {session.cut && (
                  <p className="text-body text-muted-foreground" data-testid="watch-cut">
                    Your coach could not finish the later stops of this game. You can open it again to try once more.
                  </p>
                )}
                {model && modelResult(model) && (
                  <p className="text-body text-muted-foreground" data-testid="watch-model-result">{modelResult(model)}</p>
                )}
                {stops.some((s) => s.remember) && (
                  <ul className="space-y-3">
                    {stops.filter((s) => s.remember).map((s, i) => (
                      <TiltCard key={i} index={i}>
                        <div className="flex gap-3">
                          <Lightbulb className="mt-1 h-4 w-4 shrink-0 text-primary" />
                          <div className="min-w-0">
                            <div className="mb-1 text-meta font-semibold uppercase tracking-[0.08em] text-muted-foreground">
                              {model ? "The plan" : `Move ${s.move_number}`}
                            </div>
                            <p className="text-body">{s.remember}</p>
                          </div>
                        </div>
                      </TiltCard>
                    ))}
                  </ul>
                )}
                {!model && Array.isArray(session.more_moments) && session.more_moments.length > 0 && (
                  // Step 8: a topic is taught at most twice a game; the other times it came up are
                  // named here, so nothing that happened in the game is hidden.
                  <div className="space-y-2" data-testid="watch-more-moments">
                    <div className={`${EYEBROW} text-muted-foreground`}>The same ideas came up again</div>
                    <ul className="space-y-1">
                      {session.more_moments.map((m) => (
                        <li key={m.topic} className="text-body" data-testid="watch-more-moment">
                          {sentenceCase(m.words)}: {movesList(m.moves)}.
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {Array.isArray(followUp) && followUp.length > 0 && (
                  // Step 6, F2: one puzzle like each idea the student's own stops proved.
                  <div className="space-y-3" data-testid="watch-follow-up">
                    <div className={`${EYEBROW} text-primary`}>Try one like it</div>
                    <div className="flex flex-wrap gap-2">
                      {followUp.map((f) => (
                        <a key={f.idea} href={f.url} data-testid="watch-follow-up-link"
                           className={`${PILL} inline-flex items-center border border-border bg-card hover:bg-muted`}>
                          {f.title} <ArrowRight className="w-4 h-4" />
                        </a>
                      ))}
                    </div>
                  </div>
                )}
                {trapToKnow && (
                  <motion.div className="space-y-3 rounded-card border border-amber-500/30 bg-amber-500/10 p-4"
                              initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }}
                              transition={{ delay: 0.5, type: "spring", stiffness: 200, damping: 20 }}
                              data-testid="watch-trap-to-know">
                    <div className={`${EYEBROW} text-amber-700 dark:text-amber-300`}>
                      {trapToKnow.family ? `A trap to know in the ${trapToKnow.family}` : "A trap to know"}
                    </div>
                    <p className="text-body font-semibold">{trapToKnow.name}</p>
                    <Button variant="outline" onClick={showTrapLine} className={`${PILL} h-10`}
                            data-testid="watch-trap-line">
                      <Play className="w-4 h-4" /> {trapStep === null ? "Show me the line" : "Play it again"}
                    </Button>
                  </motion.div>
                )}
              </div>
            )}

            {actions && (
              <motion.div key={`${phase}-${stopIdx}-${beatIdx === 0 ? "ask" : "beats"}`}
                          initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
                          transition={{ delay: phase === "stop" && beatIdx === 0 ? 1.4 : 0, duration: 0.3 }}
                          className="fixed inset-x-0 bottom-0 z-10 flex gap-2 border-t border-border bg-background/95 px-4 pt-3 backdrop-blur
                              pb-[max(12px,env(safe-area-inset-bottom,0px))] lg:static lg:z-auto lg:mt-7 lg:flex-wrap lg:border-0 lg:bg-transparent lg:p-0 lg:backdrop-blur-none"
                   data-testid="watch-actions">
                {actions}
              </motion.div>
            )}
          </section>
        </div>
      </div>
    </>
  );
}
