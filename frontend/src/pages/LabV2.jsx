/**
 * LabV2.jsx - Game Review Like a Coach
 * 
 * The Lab page redesigned to feel like a coaching session.
 * Top-to-bottom flow: Story → Learning → Action
 * 
 * NO engine dumps. NO cp values. Just coach talk.
 * 
 * Structure:
 * 1. Game Summary - The story
 * 2. Critical Moments - Interactive learning  
 * 3. Strategic Themes - Big picture
 * 4. Missed Tactics - Pattern recognition
 * 5. Habits to Improve - Homework
 */

import { useState, useEffect, useLayoutEffect, useMemo, useRef, useCallback } from "react";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { reviewCoachLine } from "@/lib/reviewCoachLine";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import { Chess } from "chess.js";
import { motion } from "framer-motion";
import LichessBoard from "@/components/LichessBoard";
import ChessLoader from "@/components/ChessLoader";
import { API } from "@/App";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import Layout from "@/components/Layout";
import EvalBadge from "@/components/shared/EvalBadge";
import { InlineFlag } from "@/components/shared/FlagMoveDialog";
import { toast } from "sonner";
import usePuzzleSubmissionIdentity from "@/hooks/usePuzzleSubmissionIdentity";
import {
  ArrowLeft,
  Play,
  Pause,
  ChevronLeft,
  ChevronRight,
  SkipBack,
  SkipForward,
  RotateCcw,
  Loader2,
  Brain,
  Target,
  Zap,
  BookOpen,
  MessageSquare,
  ChevronDown,
  History,
  Check,
  ArrowRight,
  Clock,
  XCircle,
  Flag
} from "lucide-react";

// Import new coach-style components
// import GameSummary from "@/components/lab/GameSummary";
// import CriticalMoments from "@/components/lab/CriticalMoments";
// import StrategicThemes from "@/components/lab/StrategicThemes";
// import MissedTactics from "@/components/lab/MissedTactics";
// import HabitsToImprove from "@/components/lab/HabitsToImprove";
// import OpeningFundamentals from "@/components/lab/OpeningFundamentals";
// import TrapAnalysis from "@/components/lab/TrapAnalysis";
// import DeepMemoryPanel from "@/components/DeepMemoryPanel";

// Feedback modal (reused from Lab.jsx)
import FeedbackModal from "@/components/FeedbackModal";
import GameDecryptionV5 from "@/components/GameDecryptionV5";
import CoachInsightPanel from "@/components/Lab/CoachInsightPanel";
import CoachSession from "@/components/coach/CoachSession";
import CoachAction from "@/components/Lab/CoachAction";
import CoachMovePanel from "@/components/coach/CoachMovePanel";
import CanonicalReviewFocus from "@/components/experience/CanonicalReviewFocus";
import focusAgreesWith from "@/lib/focusAgreesWith";
import WatchWithCoach from "@/components/review/WatchWithCoach";
import FindFirst, { FindResult, findMoment, scrollToReason } from "@/components/review/FindFirst";
import useIsPhone from "@/hooks/useIsPhone";
import usePageTwo from "@/pwc2/usePageTwo";
import useRememberedChoice from "@/hooks/useRememberedChoice";

const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

// Sound effects using Web Audio API for chess moves
const useChessSounds = () => {
  const audioContextRef = useRef(null);
  
  const getAudioContext = useCallback(() => {
    if (!audioContextRef.current) {
      audioContextRef.current = new (window.AudioContext || window.webkitAudioContext)();
    }
    return audioContextRef.current;
  }, []);
  
  // Play a "success" sound for correct moves
  const playSuccessSound = useCallback(() => {
    try {
      const ctx = getAudioContext();
      const oscillator = ctx.createOscillator();
      const gainNode = ctx.createGain();
      
      oscillator.connect(gainNode);
      gainNode.connect(ctx.destination);
      
      // Rising pleasant tone
      oscillator.frequency.setValueAtTime(440, ctx.currentTime);
      oscillator.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.15);
      oscillator.type = 'sine';
      
      gainNode.gain.setValueAtTime(0.2, ctx.currentTime);
      gainNode.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.2);
      
      oscillator.start(ctx.currentTime);
      oscillator.stop(ctx.currentTime + 0.2);
    } catch (e) {
      console.log("Could not play sound:", e);
    }
  }, [getAudioContext]);
  
  // Play a standard move sound (light click)
  const playMoveSound = useCallback(() => {
    try {
      const ctx = getAudioContext();
      const oscillator = ctx.createOscillator();
      const gainNode = ctx.createGain();
      
      oscillator.connect(gainNode);
      gainNode.connect(ctx.destination);
      
      oscillator.frequency.setValueAtTime(600, ctx.currentTime);
      oscillator.type = 'sine';
      
      gainNode.gain.setValueAtTime(0.1, ctx.currentTime);
      gainNode.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.05);
      
      oscillator.start(ctx.currentTime);
      oscillator.stop(ctx.currentTime + 0.05);
    } catch (e) {
      console.log("Could not play sound:", e);
    }
  }, [getAudioContext]);
  
  // Play an error sound for wrong moves
  const playErrorSound = useCallback(() => {
    try {
      const ctx = getAudioContext();
      const oscillator = ctx.createOscillator();
      const gainNode = ctx.createGain();
      
      oscillator.connect(gainNode);
      gainNode.connect(ctx.destination);
      
      // Descending "wrong" tone
      oscillator.frequency.setValueAtTime(300, ctx.currentTime);
      oscillator.frequency.exponentialRampToValueAtTime(150, ctx.currentTime + 0.15);
      oscillator.type = 'sawtooth';
      
      gainNode.gain.setValueAtTime(0.15, ctx.currentTime);
      gainNode.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.15);
      
      oscillator.start(ctx.currentTime);
      oscillator.stop(ctx.currentTime + 0.15);
    } catch (e) {
      console.log("Could not play sound:", e);
    }
  }, [getAudioContext]);
  
  return { playSuccessSound, playMoveSound, playErrorSound };
};

// Helper to convert FEN to position object
const fenToPositionObject = (fen) => {
  const chess = new Chess(fen);
  const board = chess.board();
  const position = {};
  
  for (let row = 0; row < 8; row++) {
    for (let col = 0; col < 8; col++) {
      const piece = board[row][col];
      if (piece) {
        const file = String.fromCharCode(97 + col);
        const rank = 8 - row;
        const square = `${file}${rank}`;
        const pieceCode = piece.color === 'w' 
          ? piece.type.toUpperCase() 
          : piece.type.toLowerCase();
        position[square] = pieceCode;
      }
    }
  }
  return position;
};

// Review completion overlay — shown after clicking "Done reviewing"
const ReviewCompleteOverlay = ({ summary, nextGame, navigate, returnTo = "/lab" }) => {
  const { lesson_label, lesson, takeaway, concepts_learned, drills_solved } = summary || {};
  
  return (
    <motion.div 
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      className="absolute inset-0 z-50 bg-background/95 backdrop-blur-sm flex items-center justify-center"
      data-testid="review-complete-overlay"
    >
      <motion.div 
        initial={{ opacity: 0, y: 20, scale: 0.97 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ delay: 0.1, duration: 0.3 }}
        className="max-w-md w-full mx-4"
      >
        {/* Check circle */}
        <div className="text-center mb-6">
          <div className="w-14 h-14 rounded-full bg-emerald-500/10 border-2 border-emerald-500/30 flex items-center justify-center mx-auto mb-4">
            <Check className="w-7 h-7 text-emerald-500" strokeWidth={2} />
          </div>
          <h2 className="text-xl font-semibold text-foreground tracking-tight" data-testid="review-complete-title">Review complete</h2>
        </div>
        
        {/* What you learned */}
        {(lesson || lesson_label) && (
          <div className="bg-card border border-border rounded-lg p-5 mb-4">
            {lesson_label && (
              <span className="text-meta font-bold uppercase tracking-[0.12em] text-amber-700 dark:text-amber-400 block mb-1.5">
                {lesson_label}
              </span>
            )}
            {lesson && (
              <p className="text-sm text-foreground leading-relaxed">{lesson}</p>
            )}
            {takeaway && (
              <p className="text-xs text-muted-foreground mt-2 leading-relaxed">{takeaway}</p>
            )}
          </div>
        )}
        
        {/* Stats row */}
        {(concepts_learned > 0 || drills_solved > 0) && (
          <div className="flex gap-3 mb-6">
            {concepts_learned > 0 && (
              <div className="flex-1 bg-muted/40 rounded-lg py-3 text-center">
                <p className="text-lg font-bold text-foreground font-mono">{concepts_learned}</p>
                <p className="text-meta text-muted-foreground">concepts learned</p>
              </div>
            )}
            {drills_solved > 0 && (
              <div className="flex-1 bg-muted/40 rounded-lg py-3 text-center">
                <p className="text-lg font-bold text-foreground font-mono">{drills_solved}</p>
                <p className="text-meta text-muted-foreground">drills solved</p>
              </div>
            )}
          </div>
        )}
        
        {/* Actions */}
        <div className="space-y-2.5">
          {nextGame ? (
            <button
              onClick={() => navigate(nextGame.review_url || `/game/${nextGame.game_id}`)}
              className="w-full py-3 rounded-lg bg-foreground text-background font-medium text-sm hover:opacity-90 transition-opacity flex items-center justify-center gap-2"
              data-testid="review-next-game-btn"
            >
              Next game: vs {nextGame.opponent}
              <ArrowRight className="w-4 h-4" />
            </button>
          ) : (
            <button
              onClick={() => navigate(returnTo)}
              className="w-full py-3 rounded-lg bg-foreground text-background font-medium text-sm hover:opacity-90 transition-opacity"
              data-testid="review-back-to-lab-btn"
            >
              {returnTo === "/games" ? "Back to Game Review" : "Back to Lab"}
            </button>
          )}
          
          <button
            onClick={() => navigate(returnTo)}
            className="w-full py-2.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
            data-testid="review-go-lab-btn"
          >
            {returnTo === "/games" ? "See my game library" : "Go to Lab queue"}
          </button>
        </div>
      </motion.div>
    </motion.div>
  );
};

// Result badge with semantic colors
const ResultBadge = ({ result, userColor }) => {
  const isWin = (result.includes("1-0") && userColor === "white") || (result.includes("0-1") && userColor === "black");
  const isDraw = result === "1/2-1/2";
  const label = isWin ? "Won" : isDraw ? "Draw" : "Lost";
  const cls = isWin 
    ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30"
    : isDraw 
      ? "bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30"
      : "bg-red-500/15 text-red-700 dark:text-red-400 border-red-500/30";
  return (
    <span className={`px-2 py-0.5 text-xs font-semibold rounded border ${cls}`} data-testid="result-badge">
      {label}
    </span>
  );
};

const TerminationTag = ({ termination, result, userColor }) => {
  const isWin = (result.includes("1-0") && userColor === "white") || (result.includes("0-1") && userColor === "black");
  const isDraw = result === "1/2-1/2";

  const labels = {
    checkmate: isWin ? "by checkmate" : "by checkmate",
    resignation: isWin ? "by resignation" : "by resignation",
    timeout: isWin ? "on time" : "on time",
    abandonment: "abandoned",
    stalemate: "stalemate",
    draw_agreement: "by agreement",
    repetition: "by repetition",
    insufficient: "insufficient material",
  };

  const label = labels[termination];
  if (!label) return null;

  const isTimeout = termination === "timeout";
  const isAbandoned = termination === "abandonment";

  // Highlight timeout/abandoned losses as they're weaknesses
  const userLost = !isWin && !isDraw;
  if (userLost && isTimeout) {
    return (
      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 text-meta font-medium rounded border text-orange-500 dark:text-orange-400 bg-orange-500/10 border-orange-500/20">
        <Clock className="w-2.5 h-2.5" strokeWidth={2} />
        {label}
      </span>
    );
  }
  if (userLost && isAbandoned) {
    return (
      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 text-meta font-medium rounded border text-gray-500 dark:text-gray-400 bg-gray-500/10 border-gray-500/20">
        <XCircle className="w-2.5 h-2.5" strokeWidth={2} />
        {label}
      </span>
    );
  }

  return (
    <span className="px-1.5 py-0.5 text-meta text-muted-foreground border border-border/50 rounded">
      {label}
    </span>
  );
};

const LabV2 = ({ user }) => {
  const { gameId } = useParams();
  const navigate = useNavigate();
  const reviewTwo = usePageTwo("review_2", user?.user_id);
  const playTwo = usePageTwo("play_2", user?.user_id);
  const isPhone = useIsPhone();
  const [wantsNew, setWantsNew] = useRememberedChoice(
    user?.user_id ? `${isPhone ? "cg-phone-review-2" : "cg-review-2"}:${user.user_id}` : null);
  
  // Sound effects
  const { playSuccessSound, playMoveSound, playErrorSound } = useChessSounds();
  
  // Data states
  const [loading, setLoading] = useState(true);
  const [game, setGame] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [labData, setLabData] = useState(null);
  const [coachReview, setCoachReview] = useState(null);
  const [sessionDismissed, setSessionDismissed] = useState(false); // User explicitly dismissed
  const [deepStrategy, setDeepStrategy] = useState(null);
  const [loadingDeepStrategy, setLoadingDeepStrategy] = useState(false);
  const [focusModule, setFocusModule] = useState(null);
  const [coachingContext, setCoachingContext] = useState(null);
  
  // Board states
  const [moves, setMoves] = useState([]);
  const [allFens, setAllFens] = useState([START_FEN]);
  const [currentMoveIndex, setCurrentMoveIndex] = useState(-1);
  // Mohit 2026-06-01: `?move=N` URL was a no-op because LabV2 (the
  // component routed at /game/:gameId — earlier fix landed on the
  // legacy GameAnalysis.jsx by mistake) never read searchParams.
  // Read the param, then in an effect after game data loads we
  // convert the 1-indexed full move number to a 0-indexed ply and
  // set currentMoveIndex.
  const [searchParams] = useSearchParams();
  const initialMoveParam = searchParams.get("move");
  const prescriptionParam = searchParams.get("prescription");
  const resumeParam = searchParams.get("resume");
  // A link from Home 2 or Progress 2 asks for the new review. Honoured only
  // for an account that has it, and only once: "Back to the usual review"
  // still works after it.
  const askedForNew = searchParams.get("review") === "new";
  useEffect(() => {
    if (askedForNew && reviewTwo === true && !wantsNew) setWantsNew(true);
  }, [askedForNew, reviewTwo]); // eslint-disable-line react-hooks/exhaustive-deps
  const [initialMoveHandled, setInitialMoveHandled] = useState(false);
  // The daily plan's "Find the better move" row adds find=1: the move is
  // asked for before the review shows it (components/review/FindFirst).
  // Without find=1 the page opens exactly as before.
  const askedToFind = searchParams.get("find") === "1" && !!initialMoveParam;
  const [findGuess, setFindGuess] = useState(null);
  // After the guess, a phone scrolls to the card that gives the reason.
  useEffect(() => (findGuess && isPhone ? scrollToReason() : undefined), [findGuess, isPhone]);
  const [positionObject, setPositionObject] = useState(() => fenToPositionObject(START_FEN));
  const [boardOrientation, setBoardOrientation] = useState("white");
  const [lastMoveSquares, setLastMoveSquares] = useState({});
  const [isPlaying, setIsPlaying] = useState(false);
  const [boardArrows, setBoardArrows] = useState([]); // Arrows for the board
  const [isPlayingBestLine, setIsPlayingBestLine] = useState(false); // Auto-playing best line
  const [bestLineIndex, setBestLineIndex] = useState(0); // Current position in best line
  const [currentBestLine, setCurrentBestLine] = useState(null); // Current best line being played
  const [interactiveMoment, setInteractiveMoment] = useState(null); // Current moment user is trying to solve
  const [userAttemptResult, setUserAttemptResult] = useState(null); // Result of user's move attempt
  const [interactiveFen, setInteractiveFen] = useState(null); // FEN for interactive mode (to allow resetting)
  const [puzzleSubmissionId, rotatePuzzleSubmissionId] =
    usePuzzleSubmissionIdentity(
      interactiveMoment ? `${gameId}_m${interactiveMoment.move_number}` : null,
    );
  // Holds the pending "play the right line after a wrong answer" timeout so
  // handleTryAgain can cancel it if the user retries before the line fires.
  const wrongAnswerLineTimeoutRef = useRef(null);

  // UI states
  const [activeTab, setActiveTab] = useState("summary");
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [feedbackContext, setFeedbackContext] = useState(null);
  const [viewMode, setViewMode] = useState("decrypt"); // "decrypt" (primary) or "coach" (overview)
  
  // Review completion tracking
  const [reviewComplete, setReviewComplete] = useState(false);
  const [reviewSummary, setReviewSummary] = useState(null);
  const [completingReview, setCompletingReview] = useState(false);
  const tabsVisitedRef = useRef(new Set(["decrypt"])); // Track which tabs user visited
  
  // Track tab visits
  useEffect(() => { track(ANALYTICS_EVENTS.FUNNEL_REVIEW_OPENED); }, []);

  useEffect(() => {
    tabsVisitedRef.current.add(viewMode);
  }, [viewMode]);
  
  // Derived data
  const userColor = game?.user_color || "white";
  const result = game?.result || "1/2-1/2";
  const accuracy = analysis?.stockfish_analysis?.accuracy || labData?.accuracy;
  // Always show position AFTER the current move (standard behavior)
  // The coaching panel handles the "what should you have done" part
  const currentFen = allFens[currentMoveIndex + 1] || START_FEN;
  const coachSummary = analysis?.coach_summary || null;
  const coreLesson = labData?.core_lesson || null;
  
  // What the page needs before it can open: the game and its analysis, asked
  // for together.
  useEffect(() => {
    let current = true;
    const load = async (path) => {
      const res = await fetch(`${API}${path}`, { credentials: "include" });
      return res.ok ? res.json() : null;
    };
    const loadAnalysis = async () =>
      // The enriched endpoint carries the coach layer; basic is the fallback.
      (await load(`/analysis/${gameId}/enriched`)) || load(`/analysis/${gameId}`);

    const fetchData = async () => {
      try {
        const [gameData, analysisData] = await Promise.all([
          load(`/games/${gameId}`), loadAnalysis(),
        ]);
        if (!current) return;
        if (!gameData) throw new Error("Game not found");
        setGame(gameData);
        setBoardOrientation(gameData.user_color === "black" ? "black" : "white");
        if (analysisData) setAnalysis(analysisData);
        setLoading(false);
      } catch (error) {
        if (!current) return;
        toast.error("Failed to load game");
        navigate("/lab");
        setLoading(false);
      }
    };

    fetchData();
    return () => { current = false; };
  }, [gameId, navigate]);

  // Phases, opening, behaviours, fundamentals, and the story, which quotes the
  // cards. On the first open of an old game the cards are still being built, so
  // the story is left out; it is asked for again when they arrive. Only the
  // latest answer counts, or a slow first one would take the story away again.
  const coachReviewAsk = useRef(0);
  const loadCoachReview = useCallback(async () => {
    const ask = ++coachReviewAsk.current;
    try {
      const res = await fetch(`${API}/games/${gameId}/coach-review`, { credentials: "include" });
      if (!res.ok) return;
      const review = await res.json();
      if (ask === coachReviewAsk.current) setCoachReview(review);
    } catch (e) {
      // the review reads fine without it
    }
  }, [gameId]);

  // Everything else, once the page is open. A parent's effects run after its
  // children's, so the move captions are always asked for before these; and
  // they stay one at a time because the slower ones hold up the server.
  useEffect(() => {
    if (loading) return undefined;
    let current = true;
    const load = async (path, keep) => {
      try {
        const res = await fetch(`${API}${path}`, { credentials: "include" });
        if (!res.ok) return false;
        const data = await res.json();
        if (current) keep(data);
        return true;
      } catch (e) {
        return false; // the review reads fine without any one of these
      }
    };

    (async () => {
      await load(`/lab/${gameId}`, setLabData);
      if (current) await loadCoachReview();
      if (!current) return;
      // Prefer the default-off canonical focus connection. When the endpoint
      // is unavailable, preserve the legacy priority request unchanged.
      const canonical = await load(
        `/coach/coaching-context/review?game_id=${encodeURIComponent(gameId)}`, setCoachingContext);
      if (!canonical && current) {
        await load("/cognitive/training-priority", (d) => {
          if (d.primary_focus) setFocusModule(d.primary_focus);
        });
      }
    })();
    return () => { current = false; coachReviewAsk.current += 1; };
  }, [gameId, loading, loadCoachReview]);

  // Fetch deep strategy (for critical moments detail).
  //
  // One attempt per game, whatever the outcome. This used to list
  // `loadingDeepStrategy` as a dependency and stop only once `deepStrategy`
  // was set — which happens only on a 2xx. So any failure re-armed the
  // effect the instant the `finally` cleared the flag, and it refetched as
  // fast as the network allowed.
  //
  // Measured live on 2026-09-17: 1,061 requests to this endpoint in 129
  // seconds from a single browser. A loop at that rate pegs the tab, and the
  // user sees a page that never finishes loading — reported as "no data
  // anywhere", though the API was answering every other call with 200.
  const deepStrategyAttemptedFor = useRef(null);
  useEffect(() => {
    if (!gameId || deepStrategyAttemptedFor.current === gameId) return;
    deepStrategyAttemptedFor.current = gameId;

    let cancelled = false;
    (async () => {
      setLoadingDeepStrategy(true);
      try {
        const res = await fetch(`${API}/lab/${gameId}/deep-strategy`, { credentials: "include" });
        if (res.ok && !cancelled) {
          setDeepStrategy(await res.json());
        }
      } catch (e) {
        // The page renders without it; this panel is supplementary.
        console.log("Deep strategy not available");
      } finally {
        if (!cancelled) setLoadingDeepStrategy(false);
      }
    })();

    return () => { cancelled = true; };
  }, [gameId]);
  
  // Build moves and FENs from game
  useEffect(() => {
    if (!game?.pgn) return;
    
    try {
      const chess = new Chess();
      chess.loadPgn(game.pgn);
      const history = chess.history({ verbose: true });
      
      // Build FENs
      const fens = [START_FEN];
      const tempChess = new Chess();
      
      history.forEach(move => {
        tempChess.move(move.san);
        fens.push(tempChess.fen());
      });
      
      setMoves(history);
      setAllFens(fens);
      setPositionObject(fenToPositionObject(START_FEN));
    } catch (e) {
      console.error("Failed to parse PGN:", e);
    }
  }, [game?.pgn]);

  // Mohit 2026-06-01: jump to the URL-specified move once PGN parses.
  //
  // URL emitters across the app (EvidenceModal, MasteryPanel, mastery
  // cards, Lab links generated by the game-mirror coach lines) all
  // use the convention ?move=N where N is the 1-indexed FULL move
  // number — same number the player sees in the move list and the
  // same value stored on coach_memory evidence entries.
  //
  // The board uses a 0-indexed PLY index (white moves at even
  // indices, black at odd). Convert by user color so we land on the
  // position AFTER the user's Nth move (which is the move the URL
  // emitter is pointing at — every emitter is about a user move).
  //
  // We fire ONCE after moves have parsed, and only when the value is
  // in range. Otherwise the board would jump again whenever the user
  // navigated manually.
  useEffect(() => {
    if (initialMoveHandled) return;
    if (!moves || moves.length === 0) return;
    if (!initialMoveParam) {
      const resumeIndex = parseInt(resumeParam, 10);
      if (!isNaN(resumeIndex) && resumeIndex >= -1) {
        setCurrentMoveIndex(
          Math.max(-1, Math.min(resumeIndex, moves.length - 1))
        );
      }
      setInitialMoveHandled(true);
      return;
    }
    const moveNum = parseInt(initialMoveParam, 10);
    if (isNaN(moveNum) || moveNum <= 0) {
      setInitialMoveHandled(true);
      return;
    }
    const targetPly = (moveNum - 1) * 2 + (userColor === "black" ? 1 : 0);
    const clamped = Math.max(0, Math.min(targetPly, moves.length - 1));
    setCurrentMoveIndex(clamped);
    setInitialMoveHandled(true);
  }, [
    initialMoveParam,
    resumeParam,
    moves,
    userColor,
    initialMoveHandled,
  ]);

  // Keep a coach-selected review resumable across devices. This records only
  // the last viewed ply; it never claims that the player learned the lesson.
  useEffect(() => {
    if (!prescriptionParam || !initialMoveHandled || reviewComplete) return;
    const timer = window.setTimeout(() => {
      fetch(
        `${API}/game-review/recommendation/${prescriptionParam}/progress`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({ move_index: currentMoveIndex }),
        },
      ).catch(() => {});
    }, 500);
    return () => window.clearTimeout(timer);
  }, [
    prescriptionParam,
    initialMoveHandled,
    currentMoveIndex,
    reviewComplete,
  ]);
  
  // Update position when move index changes — always show AFTER the move
  useEffect(() => {
    const fen = allFens[currentMoveIndex + 1] || START_FEN;
    setPositionObject(fenToPositionObject(fen));

    if (currentMoveIndex >= 0 && moves[currentMoveIndex]) {
      const move = moves[currentMoveIndex];
      setLastMoveSquares({
        [move.from]: { background: "rgba(255, 255, 0, 0.4)" },
        [move.to]: { background: "rgba(255, 255, 0, 0.4)" }
      });
    } else {
      setLastMoveSquares({});
    }
  }, [currentMoveIndex, allFens, moves]);
  
  // Navigation functions
  const goToMove = (index, clearArrows = true) => {
    setCurrentMoveIndex(Math.max(-1, Math.min(index, moves.length - 1)));
    setIsPlaying(false);
    if (clearArrows) {
      setBoardArrows([]); // Clear arrows on manual navigation
    }
  };
  
  const goToStart = () => goToMove(-1);
  const goToEnd = () => goToMove(moves.length - 1);

  // In Coach/Habits view: jump between important moves only
  // In Decrypt view: step through every move (handled by GameDecryptionV5)
  const findEvalForMove = (idx) => {
    const evals = analysis?.stockfish_analysis?.move_evaluations || [];
    if (idx < 0 || idx >= moves.length) return null;
    const m = moves[idx];
    const moveNum = Math.floor(idx / 2) + 1;
    return evals.find(e => e.move_number === moveNum && e.move === m.san)
        || evals.find(e => e.move === m.san)
        || null;
  };

  const isImportantMove = (idx) => {
    // Check user moves via move_evaluations
    const evalData = findEvalForMove(idx);
    if (evalData) {
      const c = (evalData.classification || evalData.evaluation || "").toLowerCase();
      if (c.includes("blunder") || c.includes("mistake") || c.includes("brilliant")) {
        return true;
      }
    }

    // Check opponent moves — detect blunders from cp_loss
    const isUserMove = (userColor === "white" && idx % 2 === 0) || (userColor === "black" && idx % 2 === 1);
    if (!isUserMove && idx < moves.length) {
      // For opponent moves: check if the NEXT user move's eval_before improved significantly
      // compared to the previous user move's eval_after (meaning opponent gave away advantage)
      const evals = analysis?.stockfish_analysis?.move_evaluations || [];
      const moveNum = Math.floor(idx / 2) + 1;

      // Find eval BEFORE this opponent move (from previous user move's eval_after)
      // and eval AFTER (from next user move's eval_before)
      const prevUserEvalIdx = isUserMove ? idx : idx - 1;
      const nextUserEvalIdx = isUserMove ? idx : idx + 1;

      const prevEval = findEvalForMove(prevUserEvalIdx);
      const nextEval = findEvalForMove(nextUserEvalIdx);

      if (prevEval && nextEval) {
        const evalBefore = prevEval.eval_after || 0;
        const evalAfter = nextEval.eval_before || 0;
        // Eval swing in user's favor = opponent blundered
        const userIsWhite = userColor === "white";
        const swingForUser = userIsWhite ? (evalAfter - evalBefore) : (evalBefore - evalAfter);
        // Normalize if float
        const swing = Math.abs(swingForUser) < 100 ? swingForUser * 100 : swingForUser;
        if (swing >= 150) return true; // Opponent lost 150+ cp
      }
    }

    return false;
  };

  const goToPrev = () => {
    if (viewMode === "decrypt") {
      goToMove(currentMoveIndex - 1);
      return;
    }
    // Coach/Habits: if we're on the mistake move, go back to the opponent's move before it
    if (currentMoveIndex >= 1 && isImportantMove(currentMoveIndex)) {
      goToMove(currentMoveIndex - 1);
      return;
    }
    // If we're on the opponent's move before a mistake, jump to the previous important move's opponent move
    let i = currentMoveIndex - 1;
    while (i >= 0 && !isImportantMove(i)) i--;
    if (i >= 1) {
      goToMove(i - 1); // Show opponent's move before the mistake
    } else {
      goToMove(Math.max(-1, i));
    }
  };

  const goToNext = () => {
    if (viewMode === "decrypt") {
      goToMove(currentMoveIndex + 1);
      return;
    }
    // Coach/Habits: two-step navigation per moment
    // Step 1: opponent's move (context) → Step 2: your mistake move (the moment)

    // If we're on the opponent's move before a mistake, advance to the mistake
    if (currentMoveIndex >= 0 && currentMoveIndex < moves.length - 1 && isImportantMove(currentMoveIndex + 1)) {
      goToMove(currentMoveIndex + 1);
      return;
    }

    // Otherwise find the next important move and show the opponent's move before it
    let i = currentMoveIndex + 1;
    while (i < moves.length && !isImportantMove(i)) i++;
    if (i < moves.length) {
      if (i >= 1) {
        goToMove(i - 1); // Show opponent's move first (context)
      } else {
        goToMove(i); // First move of the game
      }
    }
  };

  // Keyboard arrow navigation
  const reviewNavigationRef = useRef({});
  useLayoutEffect(() => {
    reviewNavigationRef.current = { goToNext, goToPrev, goToStart, goToEnd };
  });
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.target.tagName === 'TEXTAREA' || e.target.tagName === 'INPUT') return;
      switch (e.key) {
        case 'ArrowRight': e.preventDefault(); reviewNavigationRef.current.goToNext?.(); break;
        case 'ArrowLeft': e.preventDefault(); reviewNavigationRef.current.goToPrev?.(); break;
        case 'ArrowUp': e.preventDefault(); reviewNavigationRef.current.goToStart?.(); break;
        case 'ArrowDown': e.preventDefault(); reviewNavigationRef.current.goToEnd?.(); break;
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  
  // Navigate to a specific move number (from critical moments) with optional arrows
  const navigateToMoveNumber = (moveNum, yourMove = null, bestMove = null) => {
    // Navigate to show the position where the user needs to make a decision
    // 
    // UI shows "Move X / 67" where X is the half-move count (0 = start, 1 = after White's 1st, etc.)
    // 
    // For move 22 White (it's White's turn at full move 22):
    // - Position is AFTER 21 full moves completed = after 42 half-moves
    // - UI should show "Move 42"
    // - goToMove index = 42 (since we pass the current move count)
    //
    // For move 22 Black (it's Black's turn at full move 22):
    // - Position is AFTER White's 22nd move = after 43 half-moves
    // - UI should show "Move 43"
    // - goToMove index = 43
    
    let targetMoveCount;
    if (userColor === "white") {
      // White's turn at move N: after (N-1) full moves = after 2*(N-1) half-moves
      targetMoveCount = (moveNum - 1) * 2;
    } else {
      // Black's turn at move N: after White's Nth move = after 2*(N-1)+1 = 2*N-1 half-moves
      targetMoveCount = (moveNum * 2) - 1;
    }
    
    // Ensure valid range
    targetMoveCount = Math.max(0, Math.min(targetMoveCount, moves.length));
    
    console.log(`Navigating: move ${moveNum}, userColor=${userColor}, targetMoveCount=${targetMoveCount}, totalMoves=${moves.length}`);
    
    // goToMove expects the index in the moves array, which is moveCount - 1
    // But if moveCount is 0, we want the start position (index -1)
    goToMove(targetMoveCount - 1, false);
    
    // Set arrows if moves are provided
    const newArrows = [];
    if (yourMove && yourMove.length >= 4) {
      // Red arrow for user's move (what they played)
      const from = yourMove.substring(0, 2);
      const to = yourMove.substring(2, 4);
      newArrows.push([from, to, "red"]);
    }
    if (bestMove && bestMove.length >= 4) {
      // Green arrow for best move (what they should have played)
      const from = bestMove.substring(0, 2);
      const to = bestMove.substring(2, 4);
      newArrows.push([from, to, "green"]);
    }
    setBoardArrows(newArrows);
  };
  
  // Complete review — save what was learned, mark as reviewed, get next game
  const completeReview = async (stats = {}) => {
    if (completingReview) return;
    setCompletingReview(true);
    try {
      const res = await fetch(`${API}/lab/${gameId}/complete-review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          concepts_learned: stats.conceptsLearned || 0,
          drills_solved: stats.drillsSolved || 0,
          tabs_visited: Array.from(tabsVisitedRef.current),
          moves_viewed: currentMoveIndex + 1,
          total_moves: moves.length,
          prescription_id: prescriptionParam || undefined,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        if (prescriptionParam) {
          track(ANALYTICS_EVENTS.GAME_REVIEW_PRESCRIPTION_COMPLETED, {
            surface: "game_review",
            state: "completed",
          });
          if (data?.next_game?.review_url) {
            track(ANALYTICS_EVENTS.GAME_REVIEW_NEXT_PRESCRIPTION_SERVED, {
              surface: "game_review",
              state: data.next_game.state || "recommended",
              chapter_count: data.next_game.chapters?.length || 0,
            });
          }
        }
        setReviewSummary(data);
        setReviewComplete(true);
      } else {
        toast.error("Failed to save review");
      }
    } catch (e) {
      toast.error("Failed to save review");
    } finally {
      setCompletingReview(false);
    }
  };
  
  // Play Best Line - Shows the continuation after the best move
  // Compose a brief annotation for a played ply. Per the multi-move-review
  // spec (memory/project_multi_move_review_play_the_line.md): annotate ONLY
  // when the move adds meaning. Honest silence over fluffy commentary per
  // [[no-hollow-coverage]]. Returns string OR empty string.
  //
  // The chess.js move object exposes:
  //   .flags (string of letters: 'n' normal, 'b' bigpawn, 'e' en passant,
  //           'c' capture, 'p' promotion, 'k' kside castle, 'q' qside castle)
  //   .captured (piece letter if capture)
  //   .promotion (piece letter if promotion)
  //   .san (move with #/+ suffix for mate/check)
  const _annotateLineMove = (moveObj, indexInLine, totalMoves) => {
    if (!moveObj) return "";
    const san = moveObj.san || "";
    const flags = moveObj.flags || "";
    const isMate = san.endsWith("#");
    const isCheck = san.endsWith("+");
    const isCapture = flags.includes("c") || flags.includes("e");
    const isPromotion = flags.includes("p");
    const isCastle = flags.includes("k") || flags.includes("q");

    const PIECE_NAMES = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };
    const capturedName = moveObj.captured ? PIECE_NAMES[moveObj.captured] || "piece" : "";

    if (isMate) return "Checkmate.";
    if (isCheck && isCapture) return `Check — takes the ${capturedName}.`;
    if (isCheck) return "Check forces the king.";
    if (isCapture && capturedName) return `Takes the ${capturedName}.`;
    if (isPromotion) return `Promotes to ${PIECE_NAMES[moveObj.promotion] || "queen"}.`;
    if (isCastle) return "Castles to safety.";
    // First move in the line gets a softer marker so the user sees the
    // "this is the engine pick" anchor; downstream silent moves are
    // forced/quiet and don't need annotation.
    if (indexInLine === 0 && totalMoves > 1) return "The better move, and what follows.";
    return "";
  };

  const playBestLine = (moment) => {
    if (!moment || !moment.fen || !moment.best_move) {
      return;
    }

    try {
      const chess = new Chess(moment.fen);
      const lineMoves = [];
      const lineFens = [moment.fen];

      // First, play the best move
      const bestMove = chess.move(moment.best_move, { sloppy: true });
      if (bestMove) {
        lineMoves.push({
          san: bestMove.san || moment.best_move,
          from: bestMove.from,
          to: bestMove.to,
          // Defer annotation — we need to know totalMoves first.
          _moveObj: bestMove,
        });
        lineFens.push(chess.fen());
      } else {
        console.log("Could not play best move:", moment.best_move);
        return;
      }

      // Then play the PV continuation if available
      const pvLine = moment.pv_after_best || moment.best_line?.split(/\s+/) || [];

      for (const moveStr of pvLine.slice(0, 5)) { // Limit to 5 more moves
        try {
          const move = chess.move(moveStr, { sloppy: true });
          if (move) {
            lineMoves.push({
              san: move.san || moveStr,
              from: move.from,
              to: move.to,
              _moveObj: move,
            });
            lineFens.push(chess.fen());
          } else {
            break;
          }
        } catch {
          break;
        }
      }

      // Length-aware behavior per the locked spec: if PV is single-move
      // (just the best move with no continuation), don't auto-animate —
      // the static "best move" display in the existing KeyMomentCard is
      // enough. Auto-animate only when there's a multi-move sequence to
      // demonstrate.
      if (lineMoves.length <= 1) {
        // Still show the best move on the board, but no auto-loop.
        // (Existing callers also use playBestLine for single-move cases;
        // we keep the behavior compatible — show + hold + reset.)
      }

      // Compute annotations now that we know the total length.
      const annotatedMoves = lineMoves.map((m, i) => ({
        san: m.san,
        from: m.from,
        to: m.to,
        note: _annotateLineMove(m._moveObj, i, lineMoves.length),
      }));

      if (annotatedMoves.length > 0) {
        setCurrentBestLine({
          startFen: moment.fen,
          moves: annotatedMoves,
          fens: lineFens,
        });
        setBestLineIndex(0);
        setIsPlayingBestLine(true);
        // Clear arrows while playing line
        setBoardArrows([]);
      }
    } catch (e) {
      console.log("Could not parse best line:", e);
    }
  };
  
  // Legacy blind-solve helper. Active Coach Review cards no longer call this
  // after first displaying the answer; review and practice are kept honest.
  const startInteractiveMoment = (moment) => {
    console.log("Starting interactive moment:", moment);
    console.log("Moment FEN:", moment?.fen);
    
    setInteractiveMoment(moment);
    setUserAttemptResult(null);
    setInteractiveFen(moment.fen); // Set the FEN for interactive mode
    // Stop any playing line
    setIsPlayingBestLine(false);
    setCurrentBestLine(null);
    
    // Find the correct move index for this moment's position
    // The moment has the FEN, we need to find when this FEN appeared
    const momentFenPrefix = moment.fen?.split(' ')[0]; // Just the position part
    
    if (momentFenPrefix) {
      console.log("Looking for FEN prefix:", momentFenPrefix);
      // Find the move index where this position occurs
      for (let i = 0; i < allFens.length; i++) {
        if (allFens[i]?.startsWith(momentFenPrefix)) {
          console.log("Found FEN at index:", i);
          goToMove(i - 1, false); // -1 because allFens[0] is start position
          setBoardArrows([]);
          return;
        }
      }
      console.log("FEN not found in game history, using fallback");
    }
    
    // Fallback: Use move number based navigation
    // Show position BEFORE the user's move
    const baseIndex = (moment.move_number - 1) * 2;
    const targetIndex = userColor === "black" ? baseIndex : baseIndex - 1;
    console.log("Fallback: move number", moment.move_number, "-> index", targetIndex);
    goToMove(Math.max(-1, Math.min(targetIndex, moves.length - 1)), false);
    setBoardArrows([]);
  };
  
  // Handle user's move attempt on a critical moment
  // Now with smarter evaluation - not just "correct/wrong" but nuanced feedback
  const handleUserMoveAttempt = async (from, to) => {
    console.log("handleUserMoveAttempt called:", { from, to, interactiveMoment: !!interactiveMoment });
    if (!interactiveMoment) return false;
    
    const userMoveUci = from + to;
    
    // The server owns the position, answer set and verdict. The browser sends
    // only the stable puzzle id plus the move the learner actually played.
    try {
      const evalResponse = await fetch(`${API}/lab/evaluate-move`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          puzzle_id: `${gameId}_m${interactiveMoment.move_number}`,
          user_move: userMoveUci,
          submission_id: puzzleSubmissionId,
        })
      });
      
      if (evalResponse.ok) {
        const evalResult = await evalResponse.json();
        rotatePuzzleSubmissionId();
        
        // Handle based on move quality
        if (evalResult.is_correct) {
          // Good enough move - play success
          playSuccessSound();
          
          // Determine arrow color based on quality
          const arrowColor = evalResult.quality === "best" ? "green" : 
                            evalResult.quality === "excellent" ? "green" :
                            evalResult.quality === "good" ? "rgb(34,197,94)" : "rgb(234,179,8)";
          
          setUserAttemptResult({
            correct: true,
            quality: evalResult.quality,
            symbol: evalResult.symbol,
            message: evalResult.message,
            feedback: evalResult.feedback,
            comparison: evalResult.comparison_to_original,
            userMove: userMoveUci,
            bestMove: evalResult.best_move_uci || null
          });
          
          setBoardArrows([[from, to, arrowColor]]);
          
          // Store the moment before clearing interactive state
          const momentToPlay = interactiveMoment;
          setInteractiveMoment(null);
          setInteractiveFen(null);
          
          // Play the line after a short delay
          setTimeout(() => playBestLine(momentToPlay), 1500);
          
          // Show appropriate toast
          if (evalResult.quality === "best") {
            toast.success("Perfect! You found the best move!");
          } else if (evalResult.comparison_to_original === "better") {
            toast.success(evalResult.feedback);
          } else {
            toast.info(evalResult.feedback);
          }
        } else {
          // Not good enough - show feedback with punishment
          playErrorSound();
          
          // Determine feedback based on quality
          const isOkay = evalResult.quality === "okay" || evalResult.quality === "inaccuracy";
          
          // Show user's move with appropriate color
          const arrowColor = isOkay ? "rgb(234,179,8)" : "red"; // Yellow for okay, red for bad
          setBoardArrows([[from, to, arrowColor]]);
          
          // Show the learner's legal move. Never invent a punishment in the
          // browser: a plausible check or capture is not verified chess truth.
          try {
            const tempChess = new Chess(interactiveMoment.fen);
            const userMove = tempChess.move({ from, to, promotion: 'q' });
            if (userMove) {
              setInteractiveFen(tempChess.fen());
            }
          } catch (e) {
            console.log("Could not make user move:", e);
          }
          
          setUserAttemptResult({
            correct: false,
            quality: evalResult.quality,
            symbol: evalResult.symbol,
            message: evalResult.message,
            feedback: evalResult.feedback,
            comparison: evalResult.comparison_to_original,
            userMove: userMoveUci,
            bestMove: evalResult.best_move_uci || null,
            showTryAgain: isOkay, // Show try again immediately for okay moves
            showPunishment: false,
            punishingMove: null
          });
          
          // For bad moves, show Try Again after punishment, then auto-replay
          // the right line. Per the locked spec: wrong answers are exactly
          // when users most need to SEE the right line played, not just told.
          if (!isOkay) {
            setTimeout(() => {
              setUserAttemptResult(prev => prev ? ({
                ...prev,
                showTryAgain: true
              }) : null);
            }, 2500);

            const momentForLine = interactiveMoment;
            if (wrongAnswerLineTimeoutRef.current) {
              clearTimeout(wrongAnswerLineTimeoutRef.current);
            }
            // t=4500ms: after the 3s punishment toast clears, reset the board
            // to the original moment FEN and play the correct line.
            wrongAnswerLineTimeoutRef.current = setTimeout(() => {
              wrongAnswerLineTimeoutRef.current = null;
              if (momentForLine) {
                setBoardArrows([]);
                setInteractiveFen(momentForLine.fen);
                playBestLine(momentForLine);
              }
            }, 4500);
          }

          // Show appropriate toast
          if (isOkay) {
            toast.info(evalResult.feedback);
          } else {
            toast.error(evalResult.feedback);
          }
        }
        
        return evalResult.is_correct;
      } else {
        throw new Error(`verified grader returned HTTP ${evalResponse.status}`);
      }
    } catch (e) {
      console.log("Could not verify review move:", e);
      setBoardArrows([]);
      setInteractiveFen(interactiveMoment.fen);
      setUserAttemptResult({
        correct: null,
        quality: "unverified",
        symbol: "retry",
        message: "I couldn't verify that move just now.",
        feedback: "Please try again. This attempt will not count until the coach can verify it.",
        userMove: userMoveUci,
        bestMove: null,
        showTryAgain: true
      });
      toast.error("I couldn't verify that move. Please try again.");
      return false;
    }
  };
  
  // Clear interactive mode
  const clearInteractiveMoment = () => {
    if (wrongAnswerLineTimeoutRef.current) {
      clearTimeout(wrongAnswerLineTimeoutRef.current);
      wrongAnswerLineTimeoutRef.current = null;
    }
    setInteractiveMoment(null);
    setUserAttemptResult(null);
    setInteractiveFen(null);
  };
  
  // Reset for try again - go back to original position
  const handleTryAgain = () => {
    // Cancel any pending or in-flight "play the right line" replay so the
    // user gets their fresh attempt instead of an animation barging in.
    if (wrongAnswerLineTimeoutRef.current) {
      clearTimeout(wrongAnswerLineTimeoutRef.current);
      wrongAnswerLineTimeoutRef.current = null;
    }
    if (isPlayingBestLine) {
      setIsPlayingBestLine(false);
      setCurrentBestLine(null);
      setBestLineIndex(0);
    }
    if (interactiveMoment) {
      setUserAttemptResult(null);
      setBoardArrows([]);
      setInteractiveFen(interactiveMoment.fen);
    }
  };
  
  // Auto-play best line
  useEffect(() => {
    if (!isPlayingBestLine || !currentBestLine) return;
    
    const interval = setInterval(() => {
      setBestLineIndex(prev => {
        if (prev >= currentBestLine.fens.length - 1) {
          // Keep showing the final position for 2 seconds, then reset
          setTimeout(() => {
            setIsPlayingBestLine(false);
            setCurrentBestLine(null);
          }, 2000);
          return prev;
        }
        return prev + 1;
      });
    }, 1200);
    
    return () => clearInterval(interval);
  }, [isPlayingBestLine, currentBestLine]);
  
  // Get the current FEN - either from best line, interactive moment, or game
  const displayFen = isPlayingBestLine && currentBestLine 
    ? currentBestLine.fens[bestLineIndex]
    : interactiveFen || currentFen;
  
  // Debug: Log when interactive mode is active
  if (interactiveFen) {
    console.log("Interactive FEN active:", interactiveFen.substring(0, 50));
    console.log("Display FEN:", displayFen.substring(0, 50));
    console.log("Current FEN:", currentFen?.substring(0, 50));
  }
  
  // Get the last move for highlighting
  const displayLastMove = isPlayingBestLine && currentBestLine && bestLineIndex > 0
    ? [currentBestLine.moves[bestLineIndex - 1].from, currentBestLine.moves[bestLineIndex - 1].to]
    : interactiveFen 
      ? null // No last move highlighting in interactive mode
      : (currentMoveIndex >= 0 && moves[currentMoveIndex] ? [moves[currentMoveIndex].from, moves[currentMoveIndex].to] : null);
  
  // Auto-play game review
  useEffect(() => {
    if (!isPlaying) return;
    
    const interval = setInterval(() => {
      setCurrentMoveIndex(prev => {
        if (prev >= moves.length - 1) {
          setIsPlaying(false);
          return prev;
        }
        return prev + 1;
      });
    }, 1000);
    
    return () => clearInterval(interval);
  }, [isPlaying, moves.length]);
  
  // Handle feedback
  const handleFeedback = (context) => {
    setFeedbackContext(context);
    setFeedbackOpen(true);
  };
  
  if (loading) {
    return (
      <Layout user={user}>
        <div className="flex items-center justify-center min-h-[60vh]">
          <ChessLoader />
        </div>
      </Layout>
    );
  }
  
  // CoachSession removed — users click a game to see it immediately,
  // not to go through a guided wizard. The enriched decrypt view
  // provides all coaching inline with the moves.

  // The new review (Mohit, 2026-12-10): down a phone, side by side on a computer,
  // for the page-2 account. It is a second page, so the review he knows opens
  // until he asks for it, on each of the two.
  // Find first: until he has guessed, nothing that names the answer shows.
  const findingFirst = askedToFind && !findGuess && !!findMoment(analysis, initialMoveParam);
  const phoneTwoOffered = reviewTwo === true && viewMode === "decrypt";
  const phoneTwo = phoneTwoOffered && wantsNew;
  const reviewSwitch = phoneTwoOffered && (
    <button
      type="button"
      className={`min-h-11 shrink-0 px-4 text-right text-note text-muted-foreground underline underline-offset-4 ${isPhone ? "" : "hover:text-foreground"}`}
      onClick={() => { setWantsNew(!wantsNew); window.scrollTo(0, 0); }}
      data-testid="phone-review-switch"
    >
      {phoneTwo ? "Back to the usual review" : isPhone ? "Try the new phone review" : "Try the new review"}
    </button>
  );

  const doneButton = !game?.reviewed && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => completeReview()}
                  disabled={completingReview}
                  className="text-xs gap-1.5"
                  data-testid="done-reviewing-btn"
                >
                  {completingReview ? (
                    <Loader2 className="w-3 h-3 animate-spin" />
                  ) : (
                    <Check className="w-3 h-3" />
                  )}
                  I’m done
                </Button>
              );

  const coachWords = (opening) => (
    <>
          {/* One coach sentence leads; detailed analysis stays behind the game.
              The new phone review opens with its own. */}
          {!phoneTwo && reviewCoachLine(coachSummary) && (
            <div className="px-5 pb-4 pt-1">
              <p
                className="experience-coach-copy font-serif text-body md:text-lead leading-[1.3] tracking-[-0.01em] text-foreground/90 max-w-[780px]"
                data-testid="coach-narrative-strip"
              >
                {reviewCoachLine(coachSummary)}
              </p>
            </div>
          )}
          {coachingContext && (!phoneTwo || focusAgreesWith(opening, coachingContext)) && (
            <div className="px-5 pb-4 pt-1 max-w-[900px]">
              <CanonicalReviewFocus
                context={coachingContext}
                onMoveSelect={(moveNumber) => {
                  navigate(`/game/${gameId}?move=${moveNumber}`, { replace: true });
                  if (phoneTwo) window.scrollTo(0, 0);
                }}
              />
            </div>
          )}
    </>
  );

  // In the new review the game comes first, so this waits under the move list.
  const reviewEnd = phoneTwo ? (opening) => (
    <div className={isPhone ? "-mx-4 pt-2" : "-mx-5 pt-2"} data-testid="review-end">
      {coachWords(opening)}
      <div className="flex items-center gap-3 px-5 [&>*]:h-11 [&>*]:flex-1">
        <Button size="sm" variant="outline" onClick={() => { setViewMode("habits"); window.scrollTo(0, 0); }}
                className="text-xs gap-1.5" data-testid="habits-view-btn">
          <Target className="w-3.5 h-3.5" strokeWidth={1.5} /> Carry forward
        </Button>
        {doneButton}
      </div>
    </div>
  ) : null;

  return (
    <Layout user={user} hideNav>
      <div className="experience-page experience-review-page h-screen flex flex-col overflow-hidden bg-background">
        {!(phoneTwo && !isPhone) && reviewSwitch}
        {/* Top Bar */}
        {phoneTwo ? (
        <div className="experience-review-header flex shrink-0 items-center gap-2 border-b border-border px-1" data-testid="phone-review-header">
          <Button variant="ghost" size="icon" onClick={() => navigate("/lab")} className="h-11 w-11 shrink-0"
                  aria-label="Back to my games" data-testid="lab-back-btn">
            <ArrowLeft className="w-5 h-5" />
          </Button>
          <span className="min-w-0 truncate text-body font-semibold text-foreground">
            vs {game?.opponent_name || "Opponent"}
          </span>
          <ResultBadge result={result} userColor={userColor} />
          <WatchWithCoach gameId={gameId} userColor={userColor} compact navigate={navigate} />
          {!isPhone && reviewSwitch}
        </div>
        ) : (
        <div className="experience-review-header shrink-0 border-b border-border">
          {/* Main header row */}
          <div className="flex flex-wrap items-center justify-between gap-y-3 px-5 py-3">
            <div className="flex items-center gap-4">
              <Button
                variant="ghost"
                size="icon"
                onClick={() => navigate("/lab")}
                className="h-8 w-8"
                data-testid="lab-back-btn"
              >
                <ArrowLeft className="w-4 h-4" />
              </Button>
              
              <div className="flex items-center gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2.5 flex-wrap">
                    <span className="cg-eyebrow !mb-0">
                      Let’s look at this together
                    </span>
                    <span className="font-serif text-body text-foreground/90">
                      vs {game?.opponent_name || "Opponent"}
                    </span>
                    <ResultBadge result={result} userColor={userColor} />
                    {game?.termination && game.termination !== "unknown" && (
                      <TerminationTag termination={game.termination} result={result} userColor={userColor} />
                    )}
                  </div>
                  <p className="text-meta text-muted-foreground/80 mt-0.5 truncate">
                    {game?.opening_name || game?.opening || "I found the moment that shaped this game."}
                  </p>
                </div>
              </div>
            </div>
            
            {/* View Mode Toggle + Done Button */}
            <div className="flex items-center gap-3">
              <div className="flex items-center bg-muted/60 rounded-lg p-0.5" data-testid="view-mode-tabs">
                {[
                  { key: "decrypt", label: "The game", icon: BookOpen },
                  { key: "habits", label: "Carry forward", icon: Target },
                ].map(({ key, label, icon: Icon }) => (
                  <button
                    key={key}
                    onClick={() => setViewMode(key)}
                    className={`px-3 sm:px-4 py-1.5 text-xs font-medium whitespace-nowrap rounded-md transition-all duration-200 flex items-center gap-1.5 ${
                      viewMode === key
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                    data-testid={`${key}-view-btn`}
                  >
                    <Icon className="w-3.5 h-3.5" strokeWidth={1.5} />
                    {label}
                  </button>
                ))}
              </div>
              
              {doneButton}
            </div>
          </div>
          
          {!findingFirst && coachWords()}
        </div>
        )}

        {/* MAIN CONTENT - Conditional based on viewMode */}
        {findingFirst ? (
          <div className="flex-1 overflow-auto">
            <FindFirst
              gameId={gameId}
              analysis={analysis}
              moveNumber={initialMoveParam}
              userColor={userColor}
              onGuessed={(result) => { setFindGuess(result); setViewMode("decrypt"); }}
            />
          </div>
        ) : viewMode === "decrypt" ? (
          /* Game Decryption View - Step-by-step explanations */
          <div className="flex-1 overflow-auto">
            {askedToFind && findGuess && <FindResult result={findGuess} />}
            <GameDecryptionV5
              key={`${gameId}:${initialMoveParam || "start"}`}
              gameId={gameId}
              analysis={analysis}
              pgn={game?.pgn}
              userColor={userColor}
              onBack={() => navigate(-1)}
              coachSummary={coachSummary}
              coreLesson={coreLesson}
              gameResult={result}
              opponentName={game?.opponent_name}
              coachReview={coachReview}
              onCardsBuilt={loadCoachReview}
              onPlayBestLine={playBestLine}
              phoneTwo={phoneTwo}
              wide={phoneTwo && !isPhone}
              playHref={playTwo ? "/play-with-coach-2" : "/play-with-coach"}
              reviewEnd={reviewEnd}
            />
          </div>
        ) : (
        <div className="experience-review-workspace flex-1 flex overflow-hidden">
          {/* Left: Board and controls */}
          <div className="experience-review-board-column w-[55%] flex flex-col border-r border-border">
            {/* Board */}
            <div className="flex-1 flex items-center justify-center p-4">
              <div className="experience-board-stage w-full max-w-[560px] aspect-square relative">
                <LichessBoard
                  fen={displayFen}
                  orientation={boardOrientation}
                  viewOnly={!interactiveMoment || isPlayingBestLine}
                  interactive={!!interactiveMoment && !isPlayingBestLine}
                  planMode={false}
                  movableColor={(interactiveMoment && !isPlayingBestLine) ? userColor : undefined}
                  lastMove={displayLastMove}
                  arrows={boardArrows}
                  onMove={(interactiveMoment && !isPlayingBestLine) ? (moveData) => {
                    handleUserMoveAttempt(moveData.from, moveData.to);
                  } : undefined}
                  moveClassification={
                    currentMoveIndex >= 0 && moves[currentMoveIndex]
                      ? (() => {
                          const m = moves[currentMoveIndex];
                          if (!m.to) return null;
                          const evals = analysis?.stockfish_analysis?.move_evaluations || [];
                          const moveNum = Math.floor(currentMoveIndex / 2) + 1;
                          const isUserMove = (userColor === "white" && currentMoveIndex % 2 === 0) ||
                                            (userColor === "black" && currentMoveIndex % 2 === 1);

                          // Find matching eval by move number and san — NO fallback to index
                          // evals only contains user moves, so index doesn't match PGN move index
                          const evalData = evals.find(e =>
                            e.move_number === moveNum && e.move === m.san
                          ) || evals.find(e => e.move === m.san);

                          // Mohit 2026-05-31: badge-vs-caption divergence ("Good"
                          // badge under an "is a mistake" caption). Root cause:
                          //   - badge reads stored `classification` ← classify_move
                          //     using chess.com-style grace (stayed_winning 500/300).
                          //   - caption tier resolves via R12 severity_tiers using
                          //     winprob-based grace (stayed_winning 200/200) AND my
                          //     canonical-mistake bump (commit b6e89649).
                          // Different stayed_winning thresholds + different fallback
                          // ladders → the two surfaces disagree on the severity
                          // WORD shown to the user.
                          //
                          // Single source of truth: the caption text is the authored
                          // user-facing severity word. R12's severity_phrases are
                          // fixed strings ("is a major blunder", "is a serious
                          // mistake", "is a mistake", "is an inaccuracy"). Derive
                          // the badge from those phrases when the caption is
                          // present. Fall back to stored classification only when
                          // the caption is silent / non-R12 (clean moves, openings).
                          const narrative = (m.narrative || "").toLowerCase();
                          let tierFromCaption = null;
                          if (narrative.includes("is a major blunder")) {
                            tierFromCaption = "blunder";
                          } else if (narrative.includes("is a serious mistake")) {
                            // R12 separates "serious" but the badge palette tops out
                            // at mistake/blunder. "Serious mistake" maps to the
                            // mistake badge (orange), not blunder (red), to keep
                            // the gradient honest.
                            tierFromCaption = "mistake";
                          } else if (narrative.includes("is a mistake")) {
                            tierFromCaption = "mistake";
                          } else if (narrative.includes("is an inaccuracy")) {
                            tierFromCaption = "inaccuracy";
                          }
                          if (tierFromCaption) {
                            return { square: m.to, type: tierFromCaption };
                          }

                          if (evalData) {
                            const c = (evalData.classification || evalData.evaluation || "").toLowerCase().replace(/[_\s]/g, "");
                            const severity = c.includes("brilliant") ? "brilliant"
                              : c.includes("best") ? "best"
                              : c.includes("excellent") ? "excellent"
                              : c.includes("good") ? "good"
                              : c.includes("book") ? "book"
                              : c.includes("blunder") ? "blunder"
                              : c.includes("mistake") ? "mistake"
                              : c.includes("inaccuracy") ? "inaccuracy"
                              : null;
                            if (severity) return { square: m.to, type: severity };
                          }

                          // Fallback for moves without eval: derive from cp_loss
                          if (evalData?.cp_loss != null) {
                            const cpLoss = Math.abs(evalData.cp_loss);
                            const sev = cpLoss >= 200 ? "blunder"
                              : cpLoss >= 100 ? "mistake"
                              : cpLoss >= 50 ? "inaccuracy"
                              : cpLoss <= 5 ? "best"
                              : "good";
                            return { square: m.to, type: sev };
                          }

                          return null;
                        })()
                      : null
                  }
                />
                {/* Best Line indicator */}
                {isPlayingBestLine && currentBestLine && (
                  <div className="absolute top-2 left-2 bg-emerald-600/90 text-white px-3 py-1 rounded text-sm font-medium">
                    Best line: {bestLineIndex}/{currentBestLine.fens.length - 1}
                  </div>
                )}
                {/* Phase-3 / multi-move-review (2026-05-19):
                    Per-ply annotation surfaces alongside the line replay.
                    Annotation is computed in playBestLine via
                    _annotateLineMove (only non-empty for meaningful moves:
                    checks, captures, mate, promotion, castle). Per
                    [[no-hollow-coverage]], silent moves get no caption. */}
                {isPlayingBestLine && currentBestLine && bestLineIndex > 0 && (() => {
                  const playedMove = currentBestLine.moves[bestLineIndex - 1];
                  if (!playedMove || !playedMove.note) return null;
                  return (
                    <div
                      className="absolute bottom-2 left-2 right-2 bg-zinc-900/85 dark:bg-zinc-100/90 text-white dark:text-zinc-900 px-3 py-2 rounded text-sm"
                      data-testid="best-line-annotation"
                    >
                      <span className="font-mono mr-2">{playedMove.san}</span>
                      <span>{playedMove.note}</span>
                    </div>
                  );
                })()}
                {/* Interactive mode indicator */}
                {interactiveFen && !userAttemptResult && (
                  <div className="absolute top-2 left-2 bg-amber-600/90 text-white px-3 py-1 rounded text-sm font-medium animate-pulse">
                    Your turn - find the best move!
                  </div>
                )}
                {/* User attempt feedback - with smart symbols */}
                {userAttemptResult && interactiveMoment && (
                  <div className={`absolute top-2 left-2 px-3 py-1 rounded text-sm font-medium flex items-center gap-2 ${
                    userAttemptResult.correct 
                      ? userAttemptResult.quality === 'best' || userAttemptResult.quality === 'excellent'
                        ? 'bg-emerald-600/90 text-white' 
                        : 'bg-yellow-500/90 text-white'
                      : userAttemptResult.quality === 'okay' || userAttemptResult.quality === 'inaccuracy'
                        ? 'bg-yellow-500/90 text-white'
                        : 'bg-red-600/90 text-white'
                  }`}>
                    {userAttemptResult.correct 
                      ? userAttemptResult.quality === 'best' || userAttemptResult.quality === 'excellent'
                        ? <><svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3"><path d="M5 13l4 4L19 7" /></svg> {userAttemptResult.message || 'Correct!'}</>
                        : <><svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" /></svg> {userAttemptResult.message || 'Good!'}</>
                      : userAttemptResult.quality === 'okay' || userAttemptResult.quality === 'inaccuracy'
                        ? <><svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" /></svg> {userAttemptResult.message || 'Okay move'}</>
                        : <><svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M6 18L18 6M6 6l12 12" /></svg> {userAttemptResult.message || 'Try again'}</>
                    }
                  </div>
                )}
              </div>
            </div>
            
            {/* Move controls */}
            <div className="px-4 py-3 border-t border-border flex items-center justify-center gap-1.5">
              <Button variant="ghost" size="icon" className="h-8 w-8" onClick={goToStart} data-testid="board-start-btn">
                <SkipBack className="w-3.5 h-3.5" />
              </Button>
              <Button variant="ghost" size="icon" className="h-8 w-8" onClick={goToPrev} data-testid="board-prev-btn">
                <ChevronLeft className="w-3.5 h-3.5" />
              </Button>
              <Button 
                variant={isPlaying ? "secondary" : "default"} 
                size="icon"
                className="h-8 w-8"
                onClick={() => setIsPlaying(!isPlaying)}
                data-testid="board-play-btn"
              >
                {isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
              </Button>
              <Button variant="ghost" size="icon" className="h-8 w-8" onClick={goToNext} data-testid="board-next-btn">
                <ChevronRight className="w-3.5 h-3.5" />
              </Button>
              <Button variant="ghost" size="icon" className="h-8 w-8" onClick={goToEnd} data-testid="board-end-btn">
                <SkipForward className="w-3.5 h-3.5" />
              </Button>
              <Button 
                variant="ghost" 
                size="icon"
                className="h-8 w-8 ml-2"
                onClick={() => setBoardOrientation(o => o === "white" ? "black" : "white")}
                data-testid="board-flip-btn"
              >
                <RotateCcw className="w-3.5 h-3.5" />
              </Button>
              
              <span className="ml-3 text-xs text-muted-foreground font-mono">
                {currentMoveIndex + 1} / {moves.length}
              </span>

              {/* Current position eval — label only, no numbers */}
              {(() => {
                const currentEval = currentMoveIndex >= 0 ? findEvalForMove(currentMoveIndex) : null;
                if (!currentEval?.eval_after && currentEval?.eval_after !== 0) return null;
                const evalCp = Math.round((currentEval.eval_after || 0) * 100);
                const categories = [
                  [900, "text-emerald-500", "Winning"],
                  [300, "text-emerald-400", "Clear edge"],
                  [100, "text-blue-400", "Slight edge"],
                  [-100, "text-muted-foreground", "Equal"],
                  [-300, "text-orange-400", "Worse"],
                  [-900, "text-red-400", "Losing"],
                  [-Infinity, "text-red-500", "Lost"],
                ];
                const userEval = userColor === "white" ? evalCp : -evalCp;
                const match = categories.find(([threshold]) => userEval >= threshold);
                const [, cls, lbl] = match || categories[categories.length - 1];
                return (
                  <span className={`ml-3 text-xs font-bold ${cls}`}>
                    {lbl}
                  </span>
                );
              })()}
            </div>

            {/* Move list (compact) */}
            <div className="h-28 overflow-y-auto px-4 py-2.5 border-t border-border bg-muted/20">
              <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-sm font-mono">
                {moves.map((move, idx) => {
                  const isWhite = idx % 2 === 0;
                  const moveNum = Math.floor(idx / 2) + 1;
                  
                  return (
                    <span key={idx} className="inline-flex items-center">
                      {isWhite && <span className="text-muted-foreground/50 mr-0.5 text-xs">{moveNum}.</span>}
                      <button
                        onClick={() => goToMove(idx)}
                        className={`px-1 py-0.5 rounded text-xs transition-colors ${
                          idx === currentMoveIndex 
                            ? "bg-primary/20 text-primary font-semibold" 
                            : "text-foreground/80 hover:bg-primary/10"
                        }`}
                        data-testid={`move-btn-${idx}`}
                      >
                        {move.san}
                      </button>
                    </span>
                  );
                })}
              </div>
            </div>
          </div>
          
          {/* Right Panel: Coach Move Panel (dynamic) OR Habits */}
          <div className="experience-review-insights w-[45%] flex flex-col overflow-hidden">
            <div className="flex-1 overflow-y-auto">
              {/* Insights panel — phases, behaviors, key moments, fundamentals */}
              {true && (
                <div className="p-6 space-y-4">
                  {/* ── COACH REVIEW (Mohit 2026-06-01) ───────────────────────
                     Engine-grounded "coach voice" story of the game. Backed
                     by services/game_coach_review.py — top 5 user moves by
                     cp_loss, gated ≥100cp, with a small principle table for
                     (gap, phase) → title/principle. The cp_loss badge is
                     visible on every card so a 1200-rated user can spot
                     check the reasoning. Mohit's audit of human coach
                     reviews (3 games) showed ~28% false-positive rate from
                     concept-first picking; this section flips that. */}
                  {coachReview?.story?.principles?.length > 0 && (
                    <div className="rounded-xl border border-border bg-card/30 p-5 mb-2">
                      <p className="text-meta uppercase tracking-[0.22em] font-semibold text-amber-700 dark:text-amber-300/90 mb-2">
                        Coach review
                      </p>
                      <p className="font-serif text-body leading-snug text-foreground mb-4">
                        {coachReview.story.opener}
                      </p>

                      {/* Principles — numbered review cards. The answer is
                         already part of this review, so the action replays it
                         on the board; it must not masquerade as a blind solve. */}
                      <div className="space-y-2.5 mb-4">
                        {coachReview.story.principles.map((p) => {
                          const canReplay = !!p.fen_before && !!p.san_best;
                          return (
                            <div
                              key={p.n}
                              className="rounded-lg border border-border/60 hover:border-primary/40 hover:bg-muted/30 transition-colors"
                            >
                              <div
                                role="button"
                                tabIndex={0}
                                onClick={() => navigateToMoveNumber(p.move_number)}
                                onKeyDown={(e) => {
                                  if (e.key === "Enter" || e.key === " ") {
                                    e.preventDefault();
                                    navigateToMoveNumber(p.move_number);
                                  }
                                }}
                                className="p-3 cursor-pointer"
                              >
                                <div className="flex items-baseline gap-2 mb-1 flex-wrap">
                                  <span className="text-meta font-bold text-muted-foreground tabular-nums">
                                    {p.n}.
                                  </span>
                                  <span className="text-note font-semibold text-foreground">
                                    {p.title}
                                  </span>
                                  <span className="ml-auto inline-flex items-center gap-1.5">
                                    <span className="text-meta font-mono tabular-nums text-muted-foreground">
                                      m{p.move_number}
                                    </span>
                                    <span className="font-mono text-meta tabular-nums">
                                      <span className="text-rose-500/80">{p.san_played}</span>
                                      <span className="text-muted-foreground/40 mx-1">→</span>
                                      <span className="text-emerald-600/80 dark:text-emerald-300/80">{p.san_best}</span>
                                    </span>
                                    <span className={`text-meta font-mono tabular-nums px-1.5 py-0.5 rounded ${
                                      p.cp_loss >= 1000
                                        ? "bg-rose-500/15 text-rose-500"
                                        : p.cp_loss >= 300
                                          ? "bg-rose-500/10 text-rose-500/80"
                                          : "bg-amber-500/10 text-amber-600 dark:text-amber-300/80"
                                    }`}>
                                      {p.cp_loss_label}
                                    </span>
                                  </span>
                                </div>
                                <p className="text-note text-muted-foreground leading-snug">
                                  <span className="text-foreground/80">{p.diagnosis}</span>{" "}
                                  {p.principle}
                                </p>
                              </div>
                              {canReplay && (
                                <div className="px-3 pb-3">
                                  <button
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      playBestLine({
                                        fen: p.fen_before,
                                        best_move: p.san_best,
                                        move: p.san_played,
                                        move_number: p.move_number,
                                      });
                                    }}
                                    className="text-meta font-semibold uppercase tracking-[0.18em] text-primary hover:text-primary/80 transition-colors"
                                    data-testid={`principle-replay-${p.n}`}
                                  >
                                    Replay the better move →
                                  </button>
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>

                      {/* Good moves credit */}
                      {coachReview.story.good_moves?.length > 0 && (
                        <div className="rounded-lg bg-emerald-500/5 border border-emerald-500/20 p-3 mb-4">
                          <p className="text-meta uppercase tracking-widest font-bold text-emerald-600 dark:text-emerald-400/80 mb-1">
                            What you did well
                          </p>
                          <p className="text-note text-foreground/85">
                            {coachReview.story.good_moves.map((m, i) => (
                              <span key={i}>
                                <span className="font-mono">{m.san}</span> on move {m.move_number}
                                {i < coachReview.story.good_moves.length - 1 ? ", " : ""}
                              </span>
                            ))}
                            {" — keep playing those."}
                          </p>
                        </div>
                      )}

                      {/* Summary table */}
                      {coachReview.story.summary_table?.length > 0 && (
                        <div className="mb-4">
                          <p className="text-meta uppercase tracking-widest font-bold text-muted-foreground/70 mb-2">
                            Recap
                          </p>
                          <div className="rounded-lg border border-border/40 overflow-hidden">
                            <div className="grid grid-cols-[auto_1fr] text-meta">
                              {coachReview.story.summary_table.map((row, i) => (
                                <div key={i} className="contents">
                                  <div className={`p-2 font-mono tabular-nums border-r border-border/40 ${i > 0 ? "border-t" : ""}`}>
                                    {row.mistake}
                                  </div>
                                  <div className={`p-2 text-muted-foreground ${i > 0 ? "border-t border-border/40" : ""}`}>
                                    {row.remedy}
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        </div>
                      )}

                      {/* Homework */}
                      {coachReview.story.homework?.length > 0 && (
                        <div className="mb-4">
                          <p className="text-meta uppercase tracking-widest font-bold text-muted-foreground/70 mb-2">
                            This week
                          </p>
                          <ul className="space-y-1">
                            {coachReview.story.homework.map((h, i) => (
                              <li key={i} className="text-note text-muted-foreground flex gap-2">
                                <span className="text-muted-foreground/40">·</span>
                                <span>{h}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {/* Closing */}
                      {coachReview.story.closing && (
                        <p className="text-note text-foreground/70 italic leading-snug border-t border-border/40 pt-3">
                          {coachReview.story.closing}
                        </p>
                      )}
                    </div>
                  )}

                  {/* Phase Analysis — narrative ribbon (not three stacked cards).
                      A single horizontal bar colored by per-phase accuracy, with
                      the phase name + accuracy under its segment. Verdict text
                      becomes a single-line annotation beneath the ribbon. */}
                  {coachReview?.phases && (
                    <div>
                      <p className="text-meta uppercase tracking-[0.22em] font-semibold text-muted-foreground mb-3">
                        How the game flowed
                      </p>

                      {(() => {
                        const phaseKeys = ["opening", "middlegame", "endgame"].filter(
                          (k) => coachReview.phases[k]
                        );
                        const segColor = (acc) =>
                          acc >= 80
                            ? "bg-emerald-500/80"
                            : acc >= 60
                              ? "bg-amber-500/80"
                              : "bg-rose-500/80";
                        const segWeight = phaseKeys.map((k) =>
                          coachReview.phases[k].move_count || 1
                        );
                        const totalWeight = segWeight.reduce((a, b) => a + b, 0);

                        return (
                          <>
                            {/* Ribbon */}
                            <div className="flex h-1.5 rounded-full overflow-hidden bg-muted/40 ring-1 ring-border">
                              {phaseKeys.map((k, i) => {
                                const p = coachReview.phases[k];
                                const pct = (segWeight[i] / totalWeight) * 100;
                                return (
                                  <div
                                    key={k}
                                    className={segColor(p.accuracy)}
                                    style={{ width: `${pct}%` }}
                                    title={`${p.name} — ${p.accuracy}%`}
                                  />
                                );
                              })}
                            </div>

                            {/* Labels underneath */}
                            <div
                              className="grid gap-2 mt-2"
                              style={{
                                gridTemplateColumns: phaseKeys
                                  .map((_, i) => `${(segWeight[i] / totalWeight) * 100}fr`)
                                  .join(" "),
                              }}
                            >
                              {phaseKeys.map((k) => {
                                const p = coachReview.phases[k];
                                return (
                                  <div key={k} className="min-w-0">
                                    <div className="flex items-baseline gap-1.5">
                                      <span className="text-meta text-foreground font-medium capitalize">
                                        {p.name || k}
                                      </span>
                                      <span className="text-meta font-mono tabular-nums text-muted-foreground">
                                        {p.accuracy}%
                                      </span>
                                    </div>
                                    {p.verdict && (
                                      <p className="text-meta text-muted-foreground/80 leading-snug mt-0.5">
                                        {p.verdict}
                                      </p>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          </>
                        );
                      })()}
                    </div>
                  )}

                  {/* Opening Analysis */}
                  {coachReview?.opening_analysis && (
                    <div className="rounded-xl border border-border p-3">
                      <div className="flex items-center justify-between mb-1">
                        <span className="text-xs font-bold text-primary/60 uppercase tracking-widest">Opening</span>
                        <span className="text-meta text-muted-foreground">
                          {coachReview.opening_analysis.moves_in_theory}/{coachReview.opening_analysis.total_theory_moves} theory
                        </span>
                      </div>
                      <p className="text-sm font-medium text-foreground">{coachReview.opening_analysis.name}</p>
                      {coachReview.opening_analysis.deviation && (
                        <p className="text-xs text-muted-foreground mt-1">
                          Deviated on move {Math.floor(coachReview.opening_analysis.deviation.ply / 2) + 1}:
                          played <span className="font-mono text-red-400">{coachReview.opening_analysis.deviation.played}</span>
                          {" "}instead of <span className="font-mono text-emerald-400">{coachReview.opening_analysis.deviation.expected}</span>
                        </p>
                      )}
                      {coachReview.opening_analysis.traps?.map((t, i) => (
                        <div key={i} className={`mt-2 rounded-lg px-2.5 py-1.5 ${
                          t.sprung && t.victim_color === coachReview.user_color ? "bg-red-500/10 border border-red-500/20" : "bg-amber-500/5 border border-amber-500/15"
                        }`}>
                          <div className="flex items-center gap-1.5">
                            <Zap className="w-3 h-3 text-amber-500" strokeWidth={2.5} />
                            <span className="text-meta font-bold text-amber-400">{t.name}</span>
                          </div>
                          <p className="text-meta text-muted-foreground mt-0.5">{t.story || t.explanation}</p>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Behavioral Summary / Key Moments / Fundamentals all
                     removed 2026-06-01 — folded into the Coach Review story
                     section above. Behaviors are now per-move principles
                     with diagnosis; key moments are now numbered cards with
                     'Try yourself →' ported here; fundamentals progress
                     was a separate angle Mohit chose to drop. Phase ribbon
                     + Opening analysis remain above; they're orthogonal. */}

                </div>
              )}
            </div>
          </div>
        </div>
        )}
        
        {/* Feedback Modal */}
        <FeedbackModal
          isOpen={feedbackOpen}
          onClose={() => setFeedbackOpen(false)}
          context={feedbackContext}
        />
        
        {/* Review Completion Overlay */}
        {reviewComplete && reviewSummary && (
          <ReviewCompleteOverlay 
            summary={reviewSummary.summary}
            nextGame={reviewSummary.next_game}
            navigate={navigate}
            returnTo={prescriptionParam ? "/games" : "/lab"}
          />
        )}
      </div>
    </Layout>
  );
};

export default LabV2;
