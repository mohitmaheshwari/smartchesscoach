/**
 * WatchWithCoach -- replay the game with the coach beside you.
 * docs/coach_session_engine_scope.md (signed 2026-12-03).
 *
 * The board plays the game quickly and the coach is silent, except at up to
 * three stops. At a stop the coach asks what you would play, then plays out on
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
 * It renders nothing unless the user has the watch_with_coach flag.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chess } from "chess.js";
import { Pause, Play, RotateCcw, SkipForward, Volume2, VolumeX, X } from "lucide-react";

import { API } from "@/App";
import LichessBoard from "@/components/LichessBoard";
import { Button } from "@/components/ui/button";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";

import spokenChess from "./spokenChess";

const GAME_STEP_MS = 420;
const LINE_STEP_MS = 750;
const POLL_MS = 20000;
const NOTE_MS = 4000;
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

// Label and arrow brush per line. Brush NAMES only: a hex colour turns blue.
const LINE_STYLE = {
  played: { label: "In the game", brush: "blue", chip: "bg-blue-500/15 text-blue-600 dark:text-blue-300" },
  your_level: { label: "Natural at your level", brush: "red", chip: "bg-red-500/15 text-red-600 dark:text-red-300" },
  your_level_2: { label: "Another natural move", brush: "red", chip: "bg-red-500/15 text-red-600 dark:text-red-300" },
  stronger: { label: "Stronger players", brush: "green", chip: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" },
  trap: { label: "Trap", brush: "yellow", chip: "bg-amber-500/15 text-amber-700 dark:text-amber-300" },
  book: { label: "Main move", brush: "green", chip: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" },
  known_trap: { label: "The trap", brush: "yellow", chip: "bg-amber-500/15 text-amber-700 dark:text-amber-300" },
  looks_free: { label: "Looks free", brush: "red", chip: "bg-red-500/15 text-red-600 dark:text-red-300" },
  best: { label: "Best move", brush: "green", chip: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" },
};

const STOP_KIND = { opening: "the opening", known_trap: "a known trap", looks_free: "looks free" };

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
  looks_free: "That capture looks free.",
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

function replaySan(startFen, sans) {
  const chess = new Chess(startFen);
  const fens = [chess.fen()];
  const squares = [];
  for (const s of sans) {
    let mv;
    try {
      mv = chess.move(s);
    } catch {
      break;
    }
    fens.push(chess.fen());
    squares.push([mv.from, mv.to]);
  }
  return { fens, squares };
}

function useVoice(on) {
  useEffect(() => () => window.speechSynthesis?.cancel(), []);
  return useCallback((text) => {
    const synth = window.speechSynthesis;
    if (!on || !synth || !text) return;
    synth.cancel();
    synth.speak(new SpeechSynthesisUtterance(spokenChess(text)));
  }, [on]);
}

/** The opening note, from the server's facts only. */
function noteText(note) {
  if (!note) return "";
  const who = note.is_user ? "You" : "Your opponent";
  return `${note.name}. A main move here is ${note.main_san}. ${who} played ${note.played_san}.`;
}

export default function WatchWithCoach({ gameId, userColor }) {
  const [available, setAvailable] = useState(false);
  const [open, setOpen] = useState(false);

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
  return (
    <div className="flex justify-center">
      <Button
        onClick={() => setOpen(true)}
        className="gap-2"
        data-testid="watch-open"
      >
        <Play className="w-4 h-4" /> Watch with coach
      </Button>
      {open && <WatchOverlay gameId={gameId} userColor={userColor} onClose={() => setOpen(false)} />}
    </div>
  );
}

function WatchOverlay({ gameId, userColor, onClose }) {
  const [data, setData] = useState(null); // {state, session?}
  const [error, setError] = useState(false);

  useEffect(() => {
    let alive = true;
    let timer = null;
    const load = async (method) => {
      try {
        const res = await fetch(`${API}/coach/watch/${gameId}`, { method, credentials: "include" });
        if (!res.ok) throw new Error(String(res.status));
        const body = await res.json();
        if (!alive) return;
        setData(body);
        if (body.state === "preparing") timer = setTimeout(() => load("GET"), POLL_MS);
      } catch {
        if (alive) setError(true);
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

  const ready = data && (data.state === "ready" || data.state === "no_moment") && data.session;

  return (
    <div className="fixed inset-0 z-50 bg-background overflow-y-auto" role="dialog" aria-label="Watch with coach"
         data-testid="watch-overlay">
      {ready ? (
        <WatchPlayer session={data.session} userColor={userColor} onClose={onClose} />
      ) : (
        <div className="max-w-xl mx-auto px-4 py-10 space-y-6">
          <Header onClose={onClose} />
          <p className="text-body leading-relaxed" data-testid="watch-status">
            {data?.state === "unsupported"
              ? "Watch with coach works on standard chess games only."
              : error || data?.state === "failed"
                ? "Your coach could not prepare this game. Please try again later."
                : "Your coach is preparing this game. It is usually ready in a few minutes."}
          </p>
          {!error && data?.state === "preparing" && (
            <div className="h-1 w-full overflow-hidden rounded bg-muted">
              <div className="h-full w-1/3 animate-pulse rounded bg-primary" />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Header({ onClose, voice, onVoice }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <div className="text-meta font-semibold uppercase text-primary">
        Watch with coach
      </div>
      <div className="flex items-center gap-1">
        {onVoice && (
          <Button variant="ghost" size="sm" onClick={onVoice} className="gap-1" data-testid="watch-voice">
            {voice ? <Volume2 className="w-4 h-4" /> : <VolumeX className="w-4 h-4" />}
            <span className="text-meta">{voice ? "Voice on" : "Voice off"}</span>
          </Button>
        )}
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close" data-testid="watch-close">
          <X className="w-5 h-5" />
        </Button>
      </div>
    </div>
  );
}

function WatchPlayer({ session, userColor, onClose }) {
  const stops = session.stops || [];
  const game = useMemo(() => replayUci(null, session.moves || []), [session.moves]);
  const lastPly = game.fens.length - 1;

  const [ply, setPly] = useState(0);
  const [phase, setPhase] = useState("running"); // running | stop | end
  const [stopIdx, setStopIdx] = useState(0);
  const [beatIdx, setBeatIdx] = useState(0);
  const [answering, setAnswering] = useState(false);
  const [answer, setAnswer] = useState(null); // {san, key}
  const [paused, setPaused] = useState(false);
  const [voice, setVoice] = useState(false);
  const [lineStep, setLineStep] = useState(0);
  const [answerFen, setAnswerFen] = useState(null);
  const speak = useVoice(voice);
  const reached = useRef(new Set());
  const finished = useRef(false);
  const note = session.opening_note || null;
  const [noteActive, setNoteActive] = useState(false);
  const noteDone = useRef(false);
  const trapToKnow = session.trap_to_know || null;
  const [trapStep, setTrapStep] = useState(null); // null = not showing the trap line
  const trapFrames = useMemo(
    () => (trapToKnow ? replaySan(START_FEN, trapToKnow.moves || []) : null), [trapToKnow],
  );

  const stop = stops[stopIdx] || null;
  const beats = stop?.beats || [];
  const beat = phase === "stop" ? beats[beatIdx] : null;
  const line = beat && beat.board !== "position" ? stop.lines[beat.board] : null;
  const lineFrames = useMemo(() => (line ? replaySan(stop.fen, line.moves) : null), [line, stop]);

  useEffect(() => {
    track(ANALYTICS_EVENTS.WATCH_STARTED, { stop_count: stops.length });
  }, [stops.length]);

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
    if (note && !noteDone.current && ply === note.ply && (!stop || stop.ply > note.ply)) {
      setNoteActive(true);
      return undefined;
    }
    const target = stop ? stop.ply : lastPly;
    if (ply >= target) {
      if (stop) {
        setPhase("stop");
        setBeatIdx(0);
        setAnswer(null);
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
  }, [phase, paused, noteActive, ply, stop, stopIdx, lastPly, stops.length, note]);

  // The closing card's trap line plays from the start position.
  useEffect(() => {
    if (trapStep === null || !trapFrames) return undefined;
    if (trapStep >= trapFrames.fens.length - 1) return undefined;
    const t = setTimeout(() => setTrapStep((s) => s + 1), LINE_STEP_MS);
    return () => clearTimeout(t);
  }, [trapStep, trapFrames]);

  // A beat plays its line from where the previous beat left the same line.
  const prevBeat = phase === "stop" && beatIdx > 0 ? beats[beatIdx - 1] : null;
  useEffect(() => {
    if (!beat) return;
    const from = prevBeat && prevBeat.board === beat.board ? Math.min(prevBeat.upto, beat.upto) : 0;
    setLineStep(from);
    speak(beat.say);
  }, [stopIdx, beatIdx, phase]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!beat || !lineFrames) return undefined;
    const upto = Math.min(beat.upto, lineFrames.fens.length - 1);
    if (lineStep >= upto) return undefined;
    const t = setTimeout(() => setLineStep((s) => s + 1), LINE_STEP_MS);
    return () => clearTimeout(t);
  }, [beat, lineFrames, lineStep]);

  useEffect(() => {
    if (phase === "end" && !finished.current) {
      finished.current = true;
      track(ANALYTICS_EVENTS.WATCH_FINISHED, { stop_count: stops.length });
    }
  }, [phase, stops.length]);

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
  if (phase === "running" && noteActive && note) {
    const sq = squaresOf(game.fens[Math.min(note.ply, lastPly)], note.main_san);
    if (sq) arrows = [[...sq, LINE_STYLE.book.brush]];
  }
  if (phase === "end" && trapStep !== null && trapFrames) {
    const step = Math.min(trapStep, trapFrames.fens.length - 1);
    fen = trapFrames.fens[step];
    lastMove = step > 0 ? trapFrames.squares[step - 1] : null;
    if (trapFrames.squares[step]) arrows = [[...trapFrames.squares[step], LINE_STYLE.known_trap.brush]];
  }
  if (phase === "stop" && stop) {
    fen = stop.fen;
    lastMove = null;
    if (answering && answerFen) fen = answerFen;
    if (line && lineFrames) {
      const style = LINE_STYLE[beat.board] || LINE_STYLE.played;
      const step = Math.min(lineStep, lineFrames.fens.length - 1);
      fen = lineFrames.fens[step];
      if (step > 0) lastMove = lineFrames.squares[step - 1];
      const next = lineFrames.squares[step] && step < beat.upto ? lineFrames.squares[step] : null;
      if (step === 0 && lineFrames.squares[0]) arrows = [[...lineFrames.squares[0], style.brush]];
      else if (next) arrows = [[...next, style.brush]];
    }
  }

  const onAnswer = (m) => {
    const key = Object.keys(stop.lines).find(
      (k) => k !== "trap" && k !== "known_trap" && bare(stop.lines[k].san) === bare(m.san),
    );
    setAnswer({ san: m.san, key: key || null });
    setAnswerFen(m.fen);
    track(ANALYTICS_EVENTS.WATCH_STOP_ANSWERED, { stop_index: stopIdx + 1, action: "moved" });
    setTimeout(() => {
      setAnswering(false);
      setAnswerFen(null);
      setBeatIdx(1);
    }, 900);
  };

  const showMe = () => {
    track(ANALYTICS_EVENTS.WATCH_STOP_ANSWERED, { stop_index: stopIdx + 1, action: "show_me" });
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
    setLineStep(0);
  };

  const skip = () => {
    if (phase !== "running") return;
    if (noteActive) {
      setNoteActive(false);
      noteDone.current = true;
      return;
    }
    setPly(stop ? stop.ply : lastPly);
  };

  const showTrapLine = () => {
    track(ANALYTICS_EVENTS.WATCH_TRAP_LINE_SHOWN, { stop_count: stops.length });
    setTrapStep(0);
  };

  const lastBeat = phase === "stop" && beatIdx >= beats.length - 1 && beatIdx > 0;
  const orientation = userColor === "black" ? "black" : "white";

  return (
    <div className="max-w-5xl mx-auto px-4 py-4 space-y-4">
      <Header onClose={close} voice={voice} onVoice={() => {
        if (voice) window.speechSynthesis?.cancel();
        setVoice((v) => !v);
      }} />
      <div className="flex flex-col lg:flex-row gap-6">
        <div className="lg:w-1/2 w-full">
          <div className="aspect-square w-full max-w-[520px] mx-auto">
            <LichessBoard
              fen={fen}
              orientation={orientation}
              arrows={arrows}
              lastMove={lastMove}
              interactive={answering}
              viewOnly={!answering}
              movableColor={answering ? stop?.mover : null}
              onMove={answering ? onAnswer : undefined}
            />
          </div>
          {phase === "running" && (
            <div className="flex items-center justify-center gap-2 mt-3">
              <Button variant="outline" size="sm" onClick={() => setPaused((p) => !p)} className="gap-1"
                      data-testid="watch-pause">
                {paused ? <Play className="w-4 h-4" /> : <Pause className="w-4 h-4" />}
                {paused ? "Play" : "Pause"}
              </Button>
              <Button variant="outline" size="sm" onClick={skip} className="gap-1" data-testid="watch-skip">
                <SkipForward className="w-4 h-4" /> {stop ? "Skip to the stop" : "Skip to the end"}
              </Button>
            </div>
          )}
        </div>

        <div className="lg:w-1/2 w-full min-w-0 space-y-4" aria-live="polite">
          {session.opening && phase !== "end" && (
            <div className="text-meta text-muted-foreground" data-testid="watch-opening">
              <span className="font-semibold uppercase">Opening</span> · {session.opening}
            </div>
          )}

          {phase === "running" && noteActive && note && (
            <div className="rounded-card border-l-4 border-primary bg-muted/60 px-4 py-3" data-testid="watch-note">
              <div className="text-meta font-semibold uppercase text-muted-foreground mb-1">
                Move {note.move_number} · the opening
              </div>
              <p className="text-body leading-relaxed">{noteText(note)}</p>
            </div>
          )}

          {phase === "running" && !noteActive && (
            <p className="text-note text-muted-foreground" data-testid="watch-running">
              {stops.length === 0
                ? "This game had no moment worth stopping for. You played what stronger players play."
                : stop
                  ? `Playing on to stop ${stopIdx + 1} of ${stops.length}…`
                  : "Playing on to the end of the game…"}
            </p>
          )}

          {phase === "stop" && stop && (
            <div className="space-y-4" data-testid="watch-stop">
              <div className="flex items-center gap-2 text-meta font-semibold uppercase">
                <span className="inline-block w-2 h-2 rounded-full bg-primary" />
                Stop {stopIdx + 1} of {stops.length} · move {stop.move_number}
                {(stop.kinds || []).map((k) => STOP_KIND[k]).filter(Boolean).map((label) => ` · ${label}`)}
              </div>
              <p className="text-lead font-medium leading-snug" style={{ textWrap: "balance" }}>{beats[0]?.say}</p>

              {beatIdx === 0 && !answering && (
                <div className="flex flex-wrap gap-2">
                  <Button variant="outline" onClick={() => setAnswering(true)} data-testid="watch-answer-move">
                    I'll move a piece
                  </Button>
                  <Button onClick={showMe} data-testid="watch-show-me">Show me</Button>
                </div>
              )}
              {answering && !answer && (
                <p className="text-note text-muted-foreground">Move a piece on the board.</p>
              )}
              {answer && (
                <p className="text-note" data-testid="watch-answer">
                  You chose <span className="font-semibold">{answer.san}</span>.{" "}
                  {answer.key ? ANSWER_NOTE[answer.key] : "Let's see what the coach looked at."}
                </p>
              )}

              {beatIdx > 0 && (
                <ol className="space-y-3">
                  {beats.slice(1, beatIdx + 1).map((b, i) => {
                    const style = b.board !== "position" ? LINE_STYLE[b.board] : null;
                    const current = i + 1 === beatIdx;
                    const newLabel = style && (i === 0 || beats[i].board !== b.board);
                    return (
                      <li key={i} className={current ? "" : "opacity-60"}>
                        {newLabel && (
                          <span className={`inline-block mb-1 rounded-control px-2 py-0.5 text-meta font-semibold uppercase ${style.chip}`}>
                            {style.label}
                          </span>
                        )}
                        <p className="text-body leading-relaxed">{b.say}</p>
                      </li>
                    );
                  })}
                </ol>
              )}

              {beatIdx > 0 && !lastBeat && (
                <Button onClick={() => setBeatIdx((i) => i + 1)} className="gap-1" data-testid="watch-next-beat">
                  Next <SkipForward className="w-4 h-4" />
                </Button>
              )}

              {lastBeat && (
                <>
                  {stop.remember && (
                    <div className="rounded-card border-l-4 border-primary bg-muted/60 px-4 py-3"
                         data-testid="watch-remember">
                      <div className="text-meta font-semibold uppercase text-muted-foreground mb-1">
                        Remember
                      </div>
                      <p className="text-body leading-relaxed">{stop.remember}</p>
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <Button variant="outline" onClick={replayStop} className="gap-1" data-testid="watch-replay">
                      <RotateCcw className="w-4 h-4" /> Replay stop
                    </Button>
                    <Button onClick={nextStop} className="gap-1" data-testid="watch-next-stop">
                      {stopIdx + 1 < stops.length ? "Next stop" : "Finish the game"} <SkipForward className="w-4 h-4" />
                    </Button>
                  </div>
                </>
              )}
            </div>
          )}

          {phase === "end" && (
            <div className="space-y-4" data-testid="watch-end">
              <div className="text-meta font-semibold uppercase text-muted-foreground">
                {stops.length ? "What to remember from this game" : "End of the game"}
              </div>
              {stops.length === 0 && (
                <p className="text-body">This game had no moment worth stopping for. You played what stronger players play.</p>
              )}
              <ul className="space-y-3">
                {stops.filter((s) => s.remember).map((s, i) => (
                  <li key={i} className="rounded-card border-l-4 border-primary bg-muted/60 px-4 py-3">
                    <div className="text-meta text-muted-foreground mb-1">Move {s.move_number}</div>
                    <p className="text-body leading-relaxed">{s.remember}</p>
                  </li>
                ))}
              </ul>
              {trapToKnow && (
                <div className="rounded-card border border-border px-4 py-3 space-y-2" data-testid="watch-trap-to-know">
                  <div className="text-meta font-semibold uppercase text-muted-foreground">
                    {trapToKnow.family ? `A trap to know in the ${trapToKnow.family}` : "A trap to know"}
                  </div>
                  <p className="text-body font-medium">{trapToKnow.name}</p>
                  <Button variant="outline" onClick={showTrapLine} className="gap-1" data-testid="watch-trap-line">
                    <Play className="w-4 h-4" /> {trapStep === null ? "Show me the line" : "Play it again"}
                  </Button>
                </div>
              )}
              <Button onClick={close} data-testid="watch-back">Back to the review</Button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
