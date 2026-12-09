/**
 * GuidedOpeningLesson.jsx - Interactive Guided Opening Walkthrough
 * 
 * This replaces the static text dump with an engaging, coach-led experience.
 * The coach walks you through each move, explaining WHY it's played.
 * 
 * Features:
 * - Auto-play mode with move-by-move narration
 * - Coach voice explains each move naturally
 * - "Why?" button for deeper explanations
 * - Stops and asks: where the lesson has a question for the student's own
 *   move, the board waits and the student plays it
 * - Position-aware context from our coaching engine
 */

import { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { Chess } from "chess.js";
import { motion, AnimatePresence } from "framer-motion";
import {
  Play,
  Pause,
  SkipForward,
  SkipBack,
  RotateCcw,
  MessageCircle,
  Volume2,
  ChevronRight,
  Brain,
  Lightbulb,
  Target,
  HelpCircle,
  Loader2
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Slider } from "@/components/ui/slider";
import LichessBoard from "@/components/LichessBoard";
import { pawnShape } from "@/components/openings/pawnShape";
import { walk, START_FEN } from "@/components/openings/openingStory";
import { API } from "@/App";

// Coach personality messages for different situations
const COACH_INTROS = {
  white: [
    "Let me show you how to play this opening as White. Watch the board and I'll explain each move.",
    "Ready to learn? I'll walk you through every move and tell you exactly why we play it.",
    "This is one of my favorite openings to teach. Let's go through it together, move by move."
  ],
  black: [
    "When your opponent opens, here's how you respond. Watch closely!",
    "Playing Black means reacting smartly. Let me show you the key ideas.",
    "Defense doesn't mean passive - I'll show you how to fight back effectively."
  ]
};

const COACH_TRANSITIONS = [
  "Now watch this...",
  "Here's the key idea...",
  "This is important...",
  "Pay attention here...",
  "Notice how we...",
  "The reason for this move..."
];

// A student who asked their device for less motion steps through the line by
// hand; the lesson does not play itself.
const prefersStill = () =>
  typeof window !== "undefined" &&
  Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);

// A move with nothing to say is on the way to one that has: do not dwell on it.
const QUIET_MOVE_MS = 900;
const WRONG_MOVE_MS = 900;
// A try is judged by the engine. Past this we stop waiting, and a move we could
// not judge is never called wrong.
const JUDGE_MS = 8000;
const CANNOT_TELL = {
  verdict: "also_good",
  message: "That may be good too. Here I am looking for a different move.",
};

async function judgeTry(fen, tried, expected, knownWrong) {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), JUDGE_MS);
  try {
    const game = new Chess(fen);
    const move = game.move({ from: tried.from, to: tried.to, promotion: "q" });
    const res = await fetch(`${API}/openings/lesson/try`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      signal: stop.signal,
      body: JSON.stringify({
        fen,
        move: `${move.from}${move.to}${move.promotion || ""}`,
        expected,
        known_wrong: knownWrong,
      }),
    });
    const data = res.ok ? await res.json() : null;
    return data?.verdict ? data : CANNOT_TELL;
  } catch {
    return CANNOT_TELL;
  } finally {
    clearTimeout(timer);
  }
}
const NO_MARKS = [];

/* Every chapter carries a move list from the first move. The chapter built
   from the student's own mistakes is the exception: it carries the mistakes,
   and the board has to be led to the first one that can be played. */
const movesOf = (chapter) => {
  if (chapter.play?.length) return chapter.play;
  const spot = (chapter.mistakes || []).find((m) => m.moves_before?.length && m.best_move);
  if (!spot) return [];
  const line = [...spot.moves_before, spot.best_move];
  if (walk(START_FEN, line).length !== line.length) return [];
  return [
    ...spot.moves_before.map((move) => ({ move, say: "" })),
    { move: spot.best_move, say: "", ask: chapter.ask },
  ];
};

const GuidedOpeningLesson = ({
  openingKey,
  opening,
  plan,
  onComplete,
  onChapterComplete,
  onStartPractice
}) => {
  const boardRef = useRef(null);
  const chessRef = useRef(new Chess());
  const completionTimerRef = useRef(null);
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;
  const onChapterCompleteRef = useRef(onChapterComplete);
  onChapterCompleteRef.current = onChapterComplete;
  
  const [currentMoveIndex, setCurrentMoveIndex] = useState(-1);
  const [isPlaying, setIsPlaying] = useState(false);
  const [playSpeed, setPlaySpeed] = useState(3000); // 3 seconds per move
  const [coachMessage, setCoachMessage] = useState(null);
  const [showingWhy, setShowingWhy] = useState(false);
  const [deeperExplanation, setDeeperExplanation] = useState(null);
  const [loadingDeeper, setLoadingDeeper] = useState(false);
  const [lastMoveSquares, setLastMoveSquares] = useState(null);
  const [showIntro, setShowIntro] = useState(true);
  const [currentFen, setCurrentFen] = useState("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
  // Questions: which moves of this chapter were found or shown, the one the
  // student has just found, and the try that was not it.
  const [answered, setAnswered] = useState(() => new Set());
  const [foundIndex, setFoundIndex] = useState(null);
  const [wrongTry, setWrongTry] = useState(null); // { fen | null, verdict, message }
  const tryRef = useRef(0); // the try now being judged; older answers are dropped
  const wrongTimerRef = useRef(null);
  const [showPawns, setShowPawns] = useState(false);
  
  // The coach's running order. Each chapter carries a move list that starts
  // from the initial position, because a trap or a variation begins part-way
  // down a branch and the board replays from move zero.
  const [chapterIndex, setChapterIndex] = useState(0);
  const chapters = useMemo(() => plan?.chapters || [], [plan]);
  const chapter = chapters.length ? chapters[Math.min(chapterIndex, chapters.length - 1)] : null;

  const mainLine = useMemo(() => {
    if (chapter) {
      return movesOf(chapter).map((m) => ({
        move: m.move,
        explanation: m.say || "",
        ask: m.ask || null,
        ifWrong: m.if_wrong || null,
        knownWrong: m.known_wrong || null,
      }));
    }
    // No plan yet, or an opening without one: fall back to the plain line
    // rather than show an empty board.
    return opening?.main_line || [];
  }, [chapter, opening?.main_line]);

  const isLastChapter = !chapters.length || chapterIndex >= chapters.length - 1;

  const goToChapter = useCallback((index) => {
    const next = Math.max(0, Math.min(index, Math.max(chapters.length - 1, 0)));
    setChapterIndex(next);
    setCurrentMoveIndex(-1);
    setShowIntro(true);
    setIsPlaying(false);
  }, [chapters.length]);

  // The spine unlocks as you go, so something has to do the unlocking.
  // goToChapter was the only writer of chapterIndex and its only caller is a
  // spine button guarded by `reached` (i <= chapterIndex) -- so the index
  // could never rise above 0 and every chapter after the first was
  // unreachable in all 36 multi-chapter openings. Finishing a chapter is what
  // earns the next one.
  const goToNextChapter = useCallback(() => {
    setChapterIndex((prev) => {
      const next = Math.min(prev + 1, Math.max(chapters.length - 1, 0));
      return next;
    });
    setCurrentMoveIndex(-1);
    setShowIntro(true);
    setIsPlaying(false);
  }, [chapters.length]);

  const nextChapterTitle = !isLastChapter
    ? String(chapters[chapterIndex + 1]?.title || "").trim()
    : "";

  const keyIdeas = opening?.key_ideas || [];
  // The side the student plays, which is not always the side the opening is
  // named for: a Black player studies the Italian Game from Black's side.
  const userColor = plan?.player_color || opening?.player_color || opening?.color || "white";
  const introMessage = useMemo(() => {
    const messages = COACH_INTROS[userColor] || COACH_INTROS.white;
    return messages[Math.floor(Math.random() * messages.length)];
  }, [userColor]);
  
  // Update board position
  const updateBoard = useCallback((moveIndex) => {
    chessRef.current.reset();
    let lastMove = null;
    
    for (let i = 0; i <= moveIndex && i < mainLine.length; i++) {
      const moveData = mainLine[i];
      const move = chessRef.current.move(moveData.move);
      if (move) {
        lastMove = { from: move.from, to: move.to };
      }
    }
    
    setCurrentFen(chessRef.current.fen());
    setLastMoveSquares(lastMove ? [lastMove.from, lastMove.to] : null);
    
    // Update coach message
    if (moveIndex >= 0 && moveIndex < mainLine.length) {
      const moveData = mainLine[moveIndex];
      const moveNum = Math.floor(moveIndex / 2) + 1;
      const isWhite = moveIndex % 2 === 0;
      
      setCoachMessage({
        move: moveData.move,
        moveNumber: moveNum,
        isWhite,
        explanation: moveData.explanation || "",
        transition: COACH_TRANSITIONS[Math.floor(Math.random() * COACH_TRANSITIONS.length)]
      });
    } else {
      setCoachMessage(null);
    }
    
    setDeeperExplanation(null);
    setShowingWhy(false);
    if (wrongTimerRef.current) clearTimeout(wrongTimerRef.current);
    tryRef.current += 1;
    setWrongTry(null);
  }, [mainLine]);

  // Every chapter starts from its own beginning.
  useEffect(() => {
    setCurrentMoveIndex(-1);
    setShowIntro(true);
    setIsPlaying(false);
    setAnswered(new Set());
    setFoundIndex(null);
    setShowPawns(false);
    updateBoard(-1);
  }, [mainLine, updateBoard]);

  // Ask only for a move the student's own side makes. The line starts from the
  // first move of the game, so an even index is White's.
  const asksAt = (index) =>
    Boolean(mainLine[index]?.ask) &&
    (index % 2 === 0 ? "white" : "black") === userColor &&
    !answered.has(index);
  const nextIndex = currentMoveIndex + 1;
  const asking = !showIntro && asksAt(nextIndex);
  const nextMove = mainLine[nextIndex];

  // A chapter with no moves is the closing word.
  const closing = Boolean(chapter) && mainLine.length === 0;
  const closingFen = useMemo(() => {
    if (!closing) return null;
    const line = chapters.find((c) => c.key === "main_line")?.play || [];
    const played = walk(START_FEN, line.map((m) => m.move));
    return played.length ? played[played.length - 1].fen : null;
  }, [closing, chapters]);
  const closingShape = useMemo(
    () => (closingFen ? pawnShape(closingFen, userColor) : null),
    [closingFen, userColor]
  );
  useEffect(() => {
    if (closing && isLastChapter) onCompleteRef.current?.();
  }, [closing, isLastChapter]);
  
  // Go to specific move
  const goToMove = useCallback((index) => {
    const newIndex = Math.max(-1, Math.min(index, mainLine.length - 1));
    setCurrentMoveIndex(newIndex);
    setShowIntro(newIndex === -1);
    updateBoard(newIndex);
    
    // Reaching the end of a chapter is not the end of the lesson. Only the
    // last one finishes; the rest hand over to the next.
    if (newIndex === mainLine.length - 1 && mainLine.length > 0) {
      if (chapter) onChapterCompleteRef.current?.(chapter);
      if (completionTimerRef.current) clearTimeout(completionTimerRef.current);
      completionTimerRef.current = setTimeout(() => {
        setIsPlaying(false);
        completionTimerRef.current = null;
        if (isLastChapter && onCompleteRef.current) {
          onCompleteRef.current();
        }
      }, 1000);
    }
  }, [mainLine.length, updateBoard, isLastChapter, chapter]);
  
  const answer = useCallback((index, found) => {
    setAnswered((prev) => new Set(prev).add(index));
    setFoundIndex(found ? index : null);
    goToMove(index);
  }, [goToMove]);

  const handleAnswer = useCallback((tried) => {
    if (wrongTry?.fen || !nextMove) return;
    const expected = walk(currentFen, [nextMove.move])[0];
    if (expected && expected.lastMove[0] === tried.from && expected.lastMove[1] === tried.to) {
      answer(nextIndex, true);
      return;
    }
    // Let the student see their move land, say what it was worth, then give
    // the position back. A different move is not a wrong one until it is judged.
    setIsPlaying(true);
    setWrongTry({ fen: tried.fen });
    if (wrongTimerRef.current) clearTimeout(wrongTimerRef.current);
    const mine = (tryRef.current += 1);
    judgeTry(currentFen, tried, nextMove.move, nextMove.knownWrong).then((judged) => {
      if (tryRef.current !== mine) return;
      if (judged.verdict === "found") {
        answer(nextIndex, true);
        return;
      }
      setWrongTry({ fen: tried.fen, ...judged });
      wrongTimerRef.current = setTimeout(
        () => setWrongTry((t) => (t ? { ...t, fen: null } : t)),
        WRONG_MOVE_MS
      );
    });
  }, [answer, currentFen, nextIndex, nextMove, wrongTry]);

  useEffect(() => () => {
    tryRef.current += 1;
    clearTimeout(wrongTimerRef.current);
    clearTimeout(completionTimerRef.current);
  }, []);

  // Auto-play logic
  useEffect(() => {
    if (!isPlaying || showIntro || asking) return undefined;
    if (currentMoveIndex >= mainLine.length - 1) {
      setIsPlaying(false);
      return undefined;
    }
    const quiet = !mainLine[currentMoveIndex]?.explanation;
    const timer = setTimeout(
      () => goToMove(currentMoveIndex + 1),
      quiet ? Math.min(QUIET_MOVE_MS, playSpeed) : playSpeed
    );
    return () => clearTimeout(timer);
  }, [isPlaying, showIntro, asking, currentMoveIndex, mainLine, playSpeed, goToMove]);

  // Start lesson
  const startLesson = () => {
    setShowIntro(false);
    if (!asksAt(0)) goToMove(0);
    setIsPlaying(!prefersStill());
  };
  
  const isComplete = currentMoveIndex === mainLine.length - 1;

  // Toggle play/pause
  const togglePlay = () => {
    if (currentMoveIndex === -1) {
      startLesson();
    } else if (isComplete) {
      reset();
      startLesson();
    } else {
      setIsPlaying(!isPlaying);
    }
  };
  
  // Get deeper explanation from AI
  const getWhyExplanation = async () => {
    if (!coachMessage || loadingDeeper) return;
    
    setLoadingDeeper(true);
    setShowingWhy(true);
    
    try {
      // Try to get a deeper explanation from thinking coach
      const res = await fetch(`${API}/thinking-coach/mindset-prompt`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          fen: chessRef.current.fen(),
          move_history: mainLine.slice(0, currentMoveIndex + 1).map(m => m.move),
          user_color: userColor,
          context: {
            opening_name: opening?.name,
            move_just_played: coachMessage.move
          }
        })
      });
      
      if (res.ok) {
        const data = await res.json();
        setDeeperExplanation({
          question: data.question || "What's the idea behind this move?",
          insight: data.insight || coachMessage.explanation,
          keyPoint: data.key_point || null
        });
      } else {
        // Fallback to basic explanation
        setDeeperExplanation({
          question: "Why this move?",
          insight: coachMessage.explanation,
          keyPoint: keyIdeas[0] || null
        });
      }
    } catch (err) {
      console.error("Error getting deeper explanation:", err);
      setDeeperExplanation({
        question: "Why this move?",
        insight: coachMessage.explanation,
        keyPoint: null
      });
    } finally {
      setLoadingDeeper(false);
    }
  };
  
  // Reset to beginning
  const reset = () => {
    setIsPlaying(false);
    setCurrentMoveIndex(-1);
    setShowIntro(true);
    setCoachMessage(null);
    setDeeperExplanation(null);
    setShowingWhy(false);
    setAnswered(new Set());
    setFoundIndex(null);
    updateBoard(-1);
  };
  
  const questionCard = asking ? (
    <div className="rounded-xl border border-primary/40 bg-primary/10 p-4" data-testid="lesson-question">
      <p className="text-sm font-semibold text-foreground">Your move</p>
      <p className="mt-1 text-base leading-relaxed text-foreground" data-testid="lesson-ask">{nextMove.ask}</p>
      {wrongTry && (
        <p
          className="mt-3 text-sm leading-relaxed text-foreground/90"
          role="status"
          data-testid={
            { wrong: "lesson-wrong", also_good: "lesson-also-good" }[wrongTry.verdict] || "lesson-judging"
          }
        >
          {wrongTry.verdict === "wrong"
            ? nextMove.ifWrong || "That is not the move I had in mind. Try once more, or let me show you."
            : wrongTry.message || "Let me look at that move."}
        </p>
      )}
      <div className="mt-3 flex items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">Play it on the board.</p>
        <Button variant="ghost" size="sm" className="h-11" onClick={() => answer(nextIndex, false)} data-testid="lesson-show-me">
          Show me
        </Button>
      </div>
    </div>
  ) : null;

  return (
    <div className="guided-opening-lesson space-y-4">
      {/* The spine. It shows where the student is and what is coming, and it
          is deliberately not a menu: a chapter only becomes clickable once it
          has been reached, so you can go back over something but you are
          never asked to choose between lines you have not seen yet. */}
      {chapters.length > 1 && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-2" data-testid="lesson-spine">
          {chapters.map((c, i) => {
            const reached = i <= chapterIndex;
            const current = i === chapterIndex;
            return (
              <button
                key={c.key || i}
                type="button"
                disabled={!reached}
                onClick={() => reached && goToChapter(i)}
                data-testid={`lesson-chapter-${i}`}
                className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-[11px] transition-colors sm:text-xs ${
                  current
                    ? "border-primary bg-primary/10 text-primary"
                    : reached
                    ? "border-border bg-background/60 text-foreground hover:border-primary/45"
                    : "border-border/50 bg-background/30 text-muted-foreground/50 cursor-default"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    reached ? "bg-primary" : "bg-muted-foreground/40"
                  }`}
                />
                {c.title}
              </button>
            );
          })}
        </div>
      )}

      <div className="grid min-w-0 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(340px,0.72fr)] lg:gap-7">
      <div className="min-w-0 space-y-3">
        {/* Board */}
        <Card className="experience-board-stage [&_.board-stage-board]:!bg-transparent max-w-full overflow-hidden border-border/70 bg-card p-1.5 shadow-[0_24px_64px_hsl(var(--experience-shadow)/0.18)] sm:p-3">
          <CardContent className="p-0">
            <div className="relative overflow-hidden rounded-md sm:rounded-lg">
              <div className="aspect-square w-full max-w-full">
                <LichessBoard
                  ref={boardRef}
                  fen={
                    closing && closingFen
                      ? showPawns && closingShape ? closingShape.fen : closingFen
                      : wrongTry?.fen || currentFen
                  }
                  orientation={userColor}
                  lastMove={closing ? NO_MARKS : lastMoveSquares}
                  highlights={closing && showPawns && closingShape ? closingShape.marks : NO_MARKS}
                  viewOnly={!asking}
                  interactive={asking}
                  movableColor={asking ? userColor : null}
                  onMove={handleAnswer}
                />
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Progress bar */}
        {!closing && <div className="flex items-center gap-3 px-1">
          <span className="text-xs font-medium tabular-nums text-muted-foreground">
            {currentMoveIndex + 1} / {mainLine.length}
          </span>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
            <motion.div
              className="h-full bg-primary"
              initial={{ width: 0 }}
              animate={{
                width: `${((currentMoveIndex + 1) / mainLine.length) * 100}%`
              }}
              transition={{ duration: 0.3 }}
            />
          </div>
        </div>}
      </div>

      <div className="min-w-0 space-y-4 lg:sticky lg:top-6">
      {/* Coach Message Panel */}
      <Card className="experience-surface overflow-hidden border-border/70 bg-card shadow-[0_18px_48px_hsl(var(--experience-shadow)/0.08)]">
        <div className="border-b border-border/60 bg-muted/40 px-4 py-3 sm:px-5">
          <p className="experience-eyebrow text-[10px] font-bold uppercase">Your coach</p>
        </div>
        <CardContent className="p-4 sm:p-6">
          <AnimatePresence mode="wait">
            {closing ? (
              <motion.div
                key="closing"
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -10 }}
                className="space-y-5"
                data-testid="lesson-closing"
              >
                <div>
                  <h2 className="font-heading text-lead font-semibold">{chapter.title}</h2>
                  {chapter.coach_intro && (
                    <p className="mt-1 text-body text-muted-foreground">{chapter.coach_intro}</p>
                  )}
                </div>
                {chapter.remember?.length > 0 && (
                  <ul className="space-y-3">
                    {chapter.remember.map((idea) => (
                      <li key={idea} className="flex gap-3 text-body text-foreground">
                        <Target className="mt-1 h-4 w-4 shrink-0 text-primary" />
                        {idea}
                      </li>
                    ))}
                  </ul>
                )}
                {closingShape && (
                  <div className="border-t border-border/60 pt-4">
                    <p className="text-body text-foreground">
                      {showPawns
                        ? closingShape.lines.join(" ")
                        : "This is where the middlegame starts. The pawns show you where to play."}
                    </p>
                    <Button
                      variant="outline"
                      className="mt-3 h-11"
                      aria-pressed={showPawns}
                      onClick={() => setShowPawns((v) => !v)}
                      data-testid="lesson-pawn-shape"
                    >
                      {showPawns ? "Put the pieces back" : "Show me the pawns"}
                    </Button>
                  </div>
                )}
                {isLastChapter && onStartPractice ? (
                  <Button onClick={onStartPractice} className="experience-primary h-11 w-full">
                    <Play className="mr-2 h-4 w-4" /> Practice Now
                  </Button>
                ) : !isLastChapter ? (
                  <Button onClick={goToNextChapter} className="experience-primary h-11 w-full" data-testid="lesson-next-chapter">
                    <Play className="mr-2 h-4 w-4" /> Next: {nextChapterTitle || "keep going"}
                  </Button>
                ) : null}
              </motion.div>
            ) : showIntro ? (
              <motion.div
                key="intro"
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -10 }}
                className="space-y-3"
              >
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-full bg-primary/10">
                    <MessageCircle className="h-5 w-5 text-primary" />
                  </div>
                  <div className="min-w-0">
                    <p className="mb-1 text-sm font-semibold text-foreground">{chapter?.title || "Ready when you are"}</p>
                    <p className="experience-coach-copy text-base leading-relaxed text-foreground sm:text-lg" data-testid="chapter-intro">
                      {chapter?.coach_intro || introMessage}
                    </p>
                    {chapter?.plan && (
                      <p className="mt-2 text-sm leading-relaxed text-muted-foreground">The plan: {chapter.plan}</p>
                    )}
                    {chapter?.warning && (
                      <p className="mt-2 text-sm leading-relaxed text-muted-foreground">Watch out: {chapter.warning}</p>
                    )}
                  </div>
                </div>
                
                {keyIdeas.length > 0 && (!chapter || chapter.key === "main_line") && (
                  <div className="mt-4 sm:pl-13">
                    <p className="mb-2 text-xs font-medium text-muted-foreground">Key ideas to watch for</p>
                    <div className="flex flex-wrap gap-2">
                      {keyIdeas.slice(0, 3).map((idea, i) => (
                        <Badge 
                          key={i} 
                          variant="outline" 
                          className="max-w-full border-border bg-muted/60 text-xs font-normal text-foreground"
                        >
                          <Target className="mr-1 h-3 w-3 text-primary" />
                          {idea.length > 40 ? idea.substring(0, 40) + "..." : idea}
                        </Badge>
                      ))}
                    </div>
                  </div>
                )}
                
                <Button 
                  onClick={startLesson} 
                  className="experience-primary mt-4 h-11 w-full"
                >
                  <Play className="w-4 h-4 mr-2" />
                  Start Lesson
                </Button>
              </motion.div>
            ) : asking && !coachMessage ? (
              <motion.div key="ask-first" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                {questionCard}
              </motion.div>
            ) : coachMessage ? (
              <motion.div
                key={`move-${currentMoveIndex}`}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -10 }}
                className="space-y-3"
              >
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-full bg-primary/10">
                    <MessageCircle className="h-5 w-5 text-primary" />
                  </div>
                  <div className="flex-1">
                    {foundIndex === currentMoveIndex ? (
                      <p className="mb-1 text-sm font-semibold text-primary" data-testid="lesson-found">You found it.</p>
                    ) : coachMessage.explanation ? (
                      <p className="mb-1 text-xs font-semibold uppercase tracking-[0.12em] text-primary">{coachMessage.transition}</p>
                    ) : null}
                    <p className="text-lg text-foreground">
                      <span className="font-mono font-bold text-primary">
                        {coachMessage.moveNumber}.{coachMessage.isWhite ? "" : ".."}{coachMessage.move}
                      </span>
                    </p>
                    {coachMessage.explanation && (
                      <p className="experience-coach-copy mt-2 leading-relaxed text-foreground">{coachMessage.explanation}</p>
                    )}
                  </div>
                </div>

                {asking && questionCard}
                
                {/* Deeper explanation */}
                <AnimatePresence>
                  {showingWhy && (
                    <motion.div
                      initial={{ opacity: 0, height: 0 }}
                      animate={{ opacity: 1, height: "auto" }}
                      exit={{ opacity: 0, height: 0 }}
                      className="overflow-hidden"
                    >
                      {loadingDeeper ? (
                        <div className="flex items-center gap-2 p-3 text-muted-foreground">
                          <Loader2 className="w-4 h-4 animate-spin" />
                          <span className="text-sm">Thinking deeper...</span>
                        </div>
                      ) : deeperExplanation && (
                        <div className="mt-2 rounded-xl border border-accent/20 bg-accent/10 p-3 sm:p-4">
                          <div className="flex items-start gap-2">
                            <Brain className="mt-0.5 h-4 w-4 text-accent-foreground" />
                            <div>
                              <p className="mb-1 text-xs font-semibold text-accent-foreground">
                                {deeperExplanation.question}
                              </p>
                              <p className="text-sm leading-relaxed text-foreground">
                                {deeperExplanation.insight}
                              </p>
                              {deeperExplanation.keyPoint && (
                                <p className="mt-2 text-xs text-muted-foreground">
                                  <Lightbulb className="mr-1 inline h-3 w-3 text-primary" />
                                  {deeperExplanation.keyPoint}
                                </p>
                              )}
                            </div>
                          </div>
                        </div>
                      )}
                    </motion.div>
                  )}
                </AnimatePresence>
                
                {/* Why button, and — once the line is done — the way onward.
                    The finish has to live HERE, on the last move's card. The
                    `isComplete` branch below never renders: coachMessage is set
                    for every in-range move including the last one, so the
                    branch above it always wins. Proved by playing a chapter to
                    its end in a test -- what the student is left with is this
                    card and a Replay button, which is why both "Practice Now"
                    and any next-chapter action were invisible. */}
                <div className="flex flex-wrap items-center gap-2">
                  {!showingWhy && !asking && coachMessage.explanation && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={getWhyExplanation}
                      className="text-muted-foreground hover:text-foreground"
                    >
                      <HelpCircle className="w-4 h-4 mr-1" />
                      Why this move?
                    </Button>
                  )}

                  {isComplete && !isLastChapter && chapter?.objective_key && onStartPractice && (
                    <Button
                      size="sm"
                      onClick={onStartPractice}
                      className="experience-primary"
                      data-testid="lesson-try-own-position"
                    >
                      <Target className="mr-1 h-4 w-4" />
                      Try it yourself
                    </Button>
                  )}

                  {isComplete && !isLastChapter && (
                    <Button
                      size="sm"
                      onClick={goToNextChapter}
                      variant={chapter?.objective_key && onStartPractice ? "outline" : "default"}
                      className={chapter?.objective_key && onStartPractice ? "border-border" : "experience-primary"}
                      data-testid="lesson-next-chapter"
                    >
                      <Play className="mr-1 h-4 w-4" />
                      Next: {nextChapterTitle || "keep going"}
                    </Button>
                  )}

                  {isComplete && isLastChapter && onStartPractice && (
                    <Button
                      size="sm"
                      onClick={onStartPractice}
                      className="experience-primary"
                      data-testid="lesson-start-practice"
                    >
                      <Play className="mr-1 h-4 w-4" />
                      Practice Now
                    </Button>
                  )}
                </div>
              </motion.div>
            ) : isComplete ? (
              <motion.div
                key="complete"
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                className="space-y-4"
              >
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-full bg-primary/10">
                    <Target className="h-5 w-5 text-primary" />
                  </div>
                  <div>
                    <p className="font-semibold text-primary">
                      {isLastChapter ? "Lesson complete" : "Section complete"}
                    </p>
                    <p className="mt-1 text-muted-foreground">
                      {isLastChapter
                        ? "That's the whole lesson. Ready to test yourself?"
                        : `Next: ${nextChapterTitle}.`}
                    </p>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <Button
                    onClick={reset}
                    variant="outline"
                    className="w-full border-border"
                  >
                    <RotateCcw className="w-4 h-4 mr-2" />
                    Watch Again
                  </Button>
                  {onStartPractice && (
                    <Button
                      onClick={onStartPractice}
                      className="experience-primary w-full"
                    >
                      <Play className="w-4 h-4 mr-2" />
                      Practice Now
                    </Button>
                  )}
                </div>
              </motion.div>
            ) : null}
          </AnimatePresence>
        </CardContent>
      </Card>
      
      {/* Controls */}
      {!showIntro && !closing && (
        <div className="space-y-3">
          <div className="grid grid-cols-[auto_auto_minmax(0,1fr)_auto] items-center gap-2">
            <Button
              variant="outline"
              size="icon"
              onClick={reset}
              className="border-border"
            >
              <RotateCcw className="h-4 w-4" />
            </Button>

            <Button
              variant="outline"
              size="icon"
              onClick={() => goToMove(currentMoveIndex - 1)}
              disabled={currentMoveIndex <= 0}
              className="border-border"
            >
              <SkipBack className="h-4 w-4" />
            </Button>

            <Button
              onClick={togglePlay}
              disabled={asking}
              className={`min-w-0 px-2 sm:px-4 ${isPlaying || isComplete ? "bg-secondary text-secondary-foreground hover:bg-secondary/90" : "experience-primary"}`}
            >
              {asking ? (
                "Your move"
              ) : isPlaying ? (
                <>
                  <Pause className="mr-1.5 h-4 w-4 sm:mr-2" />
                  Pause
                </>
              ) : (
                <>
                  <Play className="mr-1.5 h-4 w-4 sm:mr-2" />
                  {isComplete ? "Replay" : "Continue"}
                </>
              )}
            </Button>

            <Button
              variant="outline"
              size="icon"
              onClick={() => (asking ? answer(nextIndex, false) : goToMove(currentMoveIndex + 1))}
              disabled={currentMoveIndex >= mainLine.length - 1}
              className="border-border"
            >
              <SkipForward className="h-4 w-4" />
            </Button>
          </div>

          {/* Speed control */}
          <div className="flex items-center justify-end gap-2 rounded-lg border border-border/60 bg-muted/35 px-3 py-2">
            <span className="text-xs text-muted-foreground">Playback speed</span>
            <Volume2 className="h-4 w-4 text-muted-foreground" />
            <Slider
              value={[playSpeed]}
              onValueChange={([val]) => setPlaySpeed(val)}
              min={1000}
              max={5000}
              step={500}
              className="w-24 sm:w-28"
            />
          </div>
        </div>
      )}
      </div>
    </div>
    </div>
  );
};

export default GuidedOpeningLesson;
