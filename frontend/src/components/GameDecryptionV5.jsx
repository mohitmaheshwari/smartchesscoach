/**
 * GameDecryptionV5.jsx - "Thinking Simulator"
 * 
 * Vision:
 * - Coach on EVERY move (user + opponent)
 * - Show PLANS (transferable knowledge, not just moves)
 * - "I understand" button for concept acknowledgment
 * - Clickable moves to show the future on the board
 * - Simple, 1200-friendly language
 */

import { useState, useEffect, useLayoutEffect, useCallback, useMemo, useRef } from "react";
import { motion } from "framer-motion";
import { ownStepSentence } from "../lib/ownStep";
import { badgeDetail, badgesForCard, moveListTier, passedUpMate, resolveBadgeTier } from "../lib/moveBadge";
import { thoughtReasons } from "../lib/thoughtReasons";
import { shouldTranscribeLine } from "../lib/coachLine";
import { COACH_STUDY_LABEL, FAULTED_SEVERITIES, isCoachStudyCard, isFaultedCard, namesMoveInText, whyButtonLabel }
  from "../lib/moveSeverity";
import { buildLineFrames } from "../lib/bestLineFrames";
import { shouldAnimateCard } from "../lib/animationSchedule";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Chess } from "chess.js";
import LichessBoard from "@/components/LichessBoard";
import WatchWithCoach from "@/components/review/WatchWithCoach";
import AskYourCoachHere from "@/components/review/AskYourCoachHere";
import EvalBar from "@/components/EvalBar";
import EvalGraph from "@/components/EvalGraph";
import ClickableLine, { extractMovesFromText } from "@/components/ClickableLine";
import ClickableCaption from "@/components/ClickableCaption";
import TruthHeadline from "@/components/TruthHeadline";
import PlayerDecryption from "@/components/PlayerDecryption";
import PatternEvidence from "@/components/PatternEvidence";
import ConceptTestCard from "@/components/ConceptTestCard";
import GameMoments from "@/components/GameMoments";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import { ScrollArea } from "@/components/ui/scroll-area";
import { toast } from "sonner";
import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  AlertTriangle,
  CheckCircle2,
  Lightbulb,
  Target,
  ThumbsDown,
  Send,
  X,
  Loader2,
  BookOpen,
  Brain,
  Eye,
  GraduationCap,
  ChevronDown,
  ChevronUp,
  Sparkles,
  Zap,
  Trophy,
  ArrowRight,
  Check
} from "lucide-react";
import { InlineFlag } from "@/components/shared/FlagMoveDialog";
import { API } from "@/App";
import useGameOpening from "@/hooks/useGameOpening";
import useLineBoard from "@/hooks/useLineBoard";
import useCoachingConversation from "@/hooks/useCoachingConversation";
import PhoneGameOpening, { PhoneGameMore } from "@/components/review/PhoneGameOpening";
import PhoneMoveBar from "@/components/review/PhoneMoveBar";
import { namedMoments, placeOnWalk } from "../lib/namedMoments";
import { showMeLine } from "../lib/showMeLine";
import LineBoardPanel, { LineBoardHint } from "@/components/review/LineBoardPanel";
import CoachingConversationPanel from "@/components/review/CoachingConversationPanel";
import PersonalizedReviewCoach, {
  boardArrowsForReviewVisual,
} from "@/components/review/PersonalizedReviewCoach";
import ReviewValidationPanel from "@/components/review/ReviewValidationPanel";
import CandidateComparisonCard from "@/components/review/CandidateComparisonCard";
import GameStoryPanel from "@/components/review/GameStoryPanel";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { reviewCoachLine } from "@/lib/reviewCoachLine";

const NO_MARKS = [];
// A page waiting for its review asks again every 5 seconds. One ask that fails
// is usually the server starting again, so it keeps waiting for two minutes.
const ASK_EVERY_MS = 5000;
const MOST_MISSED_ASKS = 24;
const COULD_NOT_LOAD = "I could not open this review. Please try again in a moment.";
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

const GameDecryptionV5 = ({ gameId, analysis, pgn, userColor, onBack, coachSummary, coreLesson, gameResult, opponentName, coachReview, onPlayBestLine, phoneTwo = false, wide = false, reviewEnd = null, playHref = "/play-with-coach", onCardsBuilt = null }) => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedReviewVariant = searchParams.get("review_variant");
  // ?show_facts=1 enables a per-move JSON-fact panel for caption authoring
  // (Parth's templating round). Off by default — invisible to normal users.
  const showFacts = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("show_facts") === "1";
  const [factsByMove, setFactsByMove] = useState({});
  const [decryptionData, setDecryptionData] = useState(null);
  // Every mistake in the game, both sides. Server derives it from the
  // same move list it is returning, so it cannot disagree with the cards.
  const [moveScoreboard, setMoveScoreboard] = useState(null);
  const [cctNarrative, setCctNarrative] = useState(null);
  const [truthLine, setTruthLine] = useState(null);
  const [playerDecryption, setPlayerDecryption] = useState(null);
  const [decryptionBlock, setDecryptionBlock] = useState(null);
  const [patternEvidence, setPatternEvidence] = useState(null);
  const [motifBlindspot, setMotifBlindspot] = useState(null);
  const [gameTeachingPlan, setGameTeachingPlan] = useState(null);
  const [teachableEvents, setTeachableEvents] = useState([]);
  const [reflectionPrompts, setReflectionPrompts] = useState([]);
  const [reflectionResponses, setReflectionResponses] = useState([]);
  const [tapMoments, setTapMoments] = useState([]);
  const [tapResponses, setTapResponses] = useState([]);
  const [reviewValidation, setReviewValidation] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [currentMoveIndex, setCurrentMoveIndex] = useState(-1);
  const [boardFen, setBoardFen] = useState(START_FEN);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [feedbackText, setFeedbackText] = useState("");
  const [feedbackRuleName, setFeedbackRuleName] = useState(null);
  const [submittingFeedback, setSubmittingFeedback] = useState(false);
  const [acknowledgedConcepts, setAcknowledgedConcepts] = useState(new Set());
  const [habitsReport, setHabitsReport] = useState(null);
  const [posCommentary, setPosCommentary] = useState({}); // {moveIndex: commentary}
  const [showingFutureMoves, setShowingFutureMoves] = useState(false);
  const [futureMoveIndex, setFutureMoveIndex] = useState(0);

  // Engine-line playback. Mohit 2026-10-07 asked for the lines to animate;
  // react-chessboard draws its own arrows, so a single arrow cannot be stroked
  // in -- what it can do is receive them one at a time, which makes the plan
  // assemble move by move instead of appearing whole. {key, idx} says which
  // line is running and how far it has got; the ref holds the timer so it can
  // be stopped on unmount, on a new line, or when the move changes.
  const [playingLine, setPlayingLine] = useState(null);
  const lineTimerRef = useRef(null);
  const stopLinePlayback = useCallback(() => {
    if (lineTimerRef.current) {
      clearTimeout(lineTimerRef.current);
      lineTimerRef.current = null;
    }
    setPlayingLine(null);
  }, []);
  useEffect(() => stopLinePlayback, [stopLinePlayback]);
  const [highlights, setHighlights] = useState([]);
  const [arrows, setArrows] = useState([]);

  // Caption arrows (2026-09-16). The backend has emitted caption_arrows on
  // every card since the pipeline was written and nothing ever read it. It
  // carries the trap picture: one arrow from each of our pieces to each
  // square the trapped piece can still reach, plus the move that springs it,
  // so the cage is SHOWN instead of described. Same {from,to,color} shape the
  // plan-analysis path already maps. Falls back to the move arrow when a card
  // has none, so navigation never leaves a stale trap on the board.
  const applyCaptionArrows = useCallback((card) => {
    const capArrows = card?.caption_arrows;
    if (capArrows?.length) {
      // No order numbers on the arrows. They were tried, and the one-second
      // stagger turned out to say the same thing more quietly -- Mohit
      // 2026-10-08: "remove the counters, 1 2 3 not required, since arrows
      // coming after a sec are making things easy". The board carries the
      // order in time instead of in digits.
      setArrows(
        capArrows
          .filter((a) => a?.from && a?.to)
          .map((a) => [a.from, a.to, a.color || "red"])
      );
    } else {
      setArrows([]);
    }
    // The red square means ONE thing: material is lost here. Mohit
    // 2026-10-08, asking for it: "the piece that is under attack should have
    // a red background or something, so we see that this is gone".
    //
    // It must NOT be driven by caption_highlight_squares. That is a generic
    // "the square this caption is about" channel -- on a good move it holds
    // the destination -- so wiring it to the red fill painted the knight
    // blood red on "Nice move. You bring your knight out with Nc3", which is
    // what Mohit saw: "why is knight color changed??"
    //
    // The square where material is actually lost is the destination of the
    // line's PAYOFF arrow: darkred when the line is theirs and we lose the
    // piece, green when the plan is ours and they do. Both are "this piece is
    // gone", which is exactly what he asked for, and both come from arrows
    // the engine's own line produced. A card with no payoff arrow paints
    // nothing.
    const payoff = (capArrows || []).filter(
      (a) => a?.to && (a.color === "darkred" || a.color === "green")
    );
    setHighlights(payoff.length ? [payoff[payoff.length - 1].to] : []);
  }, []);
  
  // "What were you thinking?" state
  const [userThoughts, setUserThoughts] = useState({});
  const [thoughtInputOpen, setThoughtInputOpen] = useState({});
  const [savingThought, setSavingThought] = useState(null);
  
  // Play any line on the board (docs/play_any_line_scope.md). It replaced
  // the 2026-03 "Show my plan" mode, which nobody had used in two weeks of
  // logs (0 calls to /analyze-plan, 2026-11-18).
  const lb = useLineBoard(gameId);
  // docs/coaching_conversations_scope.md: the review coach's conversation.
  const cc = useCoachingConversation(gameId);
  // Stepping to another move of the game, or another game, ends the line.
  const lbExit = lb.exit;
  useEffect(() => { lbExit(); }, [currentMoveIndex, gameId, lbExit]);
  // Search the position on the board in the browser while the player looks
  // at it, so a move tried there is answered at once (scope section 10).
  const lbPrefetch = lb.prefetch;
  const lbActive = lb.active;
  useEffect(() => { if (!lbActive) lbPrefetch(boardFen); }, [boardFen, lbActive, lbPrefetch]);
  
  const boardRef = useRef(null);
  const containerRef = useRef(null);
  /* The block the board sits in, so the phone sheet can bring it back into
     view before it opens over the bottom of the screen. Not boardRef --
     that one carries the chessboard's own playVariation/setPosition API. */
  const boardBlockRef = useRef(null);
  const decryptionLoadRef = useRef({ generation: 0, retryTimer: null, gameId: null });
  const gameActionOwnerRef = useRef({ generation: 0, gameId: null });
  const fetchDecryptionDataRef = useRef(null);
  const onCardsBuiltRef = useRef(onCardsBuilt);
  onCardsBuiltRef.current = onCardsBuilt;
  const fetchUserThoughtsRef = useRef(null);
  const reviewNavigationRef = useRef({});
  const posCommentaryRef = useRef(posCommentary);
  const captureGameOwner = () => ({ ...gameActionOwnerRef.current });
  const ownsGame = (owner) => (
    owner.gameId === gameActionOwnerRef.current.gameId
    && owner.generation === gameActionOwnerRef.current.generation
  );

  // v78.3 (2026-05-24) — "Play this line" state. Mohit caught the
  // button was missing on the Lab page. Track which move's playback
  // is active + the current step so the step panel highlights the
  // correct cell.
  const [coachLinePlaybackIdx, setCoachLinePlaybackIdx] = useState(-1);
  const [coachLineLastMove, setCoachLineLastMove] = useState(null); // the last move that line played
  const [coachLineStepIndex, setCoachLineStepIndex] = useState(-1);

  const onLineStep = useCallback((idx, step) => {
    setCoachLineStepIndex(idx);
    setCoachLineLastMove(step ? [step.from, step.to] : null);
  }, []);

  const playCandidateComparison = useCallback((comparison, startFen, moveIndex) => {
    const board = boardRef.current;
    const played = comparison?.played?.moves || [];
    const stronger = comparison?.stronger?.moves || [];
    if (!board?.playVariation || !startFen || !played.length || !stronger.length) return;
    stopLinePlayback();
    setCoachLinePlaybackIdx(moveIndex);
    setCoachLineStepIndex(-1);
    // The card's arrows belong to the card's position.
    setArrows([]);
    setHighlights([]);
    track(ANALYTICS_EVENTS.REVIEW_COACH_COMPARISON_OPENED, {
      source: "game_review_board",
      move_number: decryptionData?.[moveIndex]?.move_number,
    });
    const playStronger = () => {
      board.playVariation(startFen, stronger, {
        stepDelayMs: 1500,
        onStep: onLineStep,
        // Hold the last position a moment, then give the game back.
        onComplete: () => {
          lineTimerRef.current = setTimeout(() => {
            lineTimerRef.current = null;
            const card = decryptionData?.[moveIndex];
            if (card) board.setPosition?.(card.fen_after);
            applyCaptionArrows(card);
            setCoachLinePlaybackIdx(-1);
            setCoachLineStepIndex(-1);
          }, 1800);
        },
      });
    };
    board.playVariation(startFen, played, {
      stepDelayMs: 1500,
      onStep: onLineStep,
      // The first line ends on the move that punishes it. Going straight on
      // to the second line took that move off the board as it landed.
      onComplete: () => {
        lineTimerRef.current = setTimeout(() => {
          lineTimerRef.current = null;
          playStronger();
        }, 1800);
      },
    });
  }, [decryptionData, applyCaptionArrows, onLineStep, stopLinePlayback]);

  // TESTER: Claude-gold captions for side-by-side evaluation. Keyed by
  // "{move_number}:{move_san}". Empty for games that haven't been gold-baked,
  // so the gold panel only renders where gold exists.
  const [goldMap, setGoldMap] = useState({});
  const [prefMap, setPrefMap] = useState({});   // {"{n}:{san}": "system"|"gold"|"neither"} — tester preference

  useLayoutEffect(() => {
    const owner = gameActionOwnerRef.current;
    owner.generation += 1;
    owner.gameId = gameId;
    const generation = owner.generation;
    return () => {
      if (owner.gameId === gameId && owner.generation === generation) {
        owner.generation += 1;
        owner.gameId = null;
      }
    };
  }, [gameId]);

  useEffect(() => {
    const load = decryptionLoadRef.current;
    const gameChanged = load.gameId !== gameId;
    load.gameId = gameId;
    load.generation += 1;
    const generation = load.generation;
    if (load.retryTimer) {
      clearTimeout(load.retryTimer);
      load.retryTimer = null;
    }

    // Every item below belongs to one game + review variant. Clear the prior
    // owner's optional fields before the replacement request begins.
    setDecryptionData(null);
    setMoveScoreboard(null);
    setCctNarrative(null);
    setTruthLine(null);
    setPlayerDecryption(null);
    setDecryptionBlock(null);
    setPatternEvidence(null);
    setMotifBlindspot(null);
    setGameTeachingPlan(null);
    setTeachableEvents([]);
    setReflectionPrompts([]);
    setReflectionResponses([]);
    setTapMoments([]);
    setTapResponses([]);
    setReviewValidation(null);
    setHabitsReport(null);
    setFactsByMove({});
    setPosCommentary({});
    setCurrentMoveIndex(-1);
    setBoardFen(START_FEN);
    setAcknowledgedConcepts(new Set());
    setShowingFutureMoves(false);
    setFutureMoveIndex(0);
    setHighlights([]);
    setArrows([]);
    setCoachLinePlaybackIdx(-1);
    setCoachLineStepIndex(-1);
    setInitialMoveHandled(false);

    // Drafts and user-action state belong to the game, not to a validation
    // variant of that same game. Preserve them across A/B mode changes.
    if (gameChanged) {
      setUserThoughts({});
      setThoughtInputOpen({});
      setSavingThought(null);
      setFeedbackOpen(false);
      setFeedbackText("");
      setFeedbackRuleName(null);
      setSubmittingFeedback(false);
    }
    fetchDecryptionDataRef.current?.(false, generation);

    return () => {
      if (load.generation === generation) {
        load.generation += 1;
      }
      if (load.retryTimer) {
        clearTimeout(load.retryTimer);
        load.retryTimer = null;
      }
    };
  }, [gameId, requestedReviewVariant]);

  useEffect(() => {
    if (!gameId) return;
    let ownsRequest = true;
    setGoldMap({});
    setPrefMap({});
    fetch(`${API}/coach/decryption/gold/${gameId}`, { credentials: "include" })
      .then((r) => r.json())
      .then((d) => {
        if (!ownsRequest) return;
        setGoldMap((d && d.gold) || {});
        setPrefMap((d && d.prefs) || {});
      })
      .catch(() => {
        if (!ownsRequest) return;
        setGoldMap({});
        setPrefMap({});
      });
    return () => { ownsRequest = false; };
  }, [gameId]);

  // record which caption the reviewer prefers on a move (tester compare vote)
  const savePreference = useCallback((move, preference) => {
    if (!move) return;
    const key = `${move.move_number}:${move.move_san}`;
    setPrefMap((m) => ({ ...m, [key]: preference }));   // optimistic
    fetch(`${API}/coach/decryption/gold/prefer`, {
      method: "POST", credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_id: gameId, move_number: move.move_number, move_san: move.move_san, preference }),
    }).catch(() => {});
  }, [gameId]);

  // Mohit 2026-06-01: `?move=N` URL on /game/:gameId should jump the
  // walkthrough board to the user's move N.
  //
  // LabV2 (the parent) renders TWO different boards depending on
  // viewMode. Earlier fixes wired the URL into LabV2's own
  // currentMoveIndex, but in the "decrypt" view (the walkthrough
  // shown in the screenshot) the board is owned by this component
  // and has its own currentMoveIndex driven by decryptionData. So
  // the param has to be honored here too.
  //
  // decryptionData entries carry both `move_number` (1-indexed full
  // move) and `is_user_move`. To land on "the user's move 48", find
  // the first entry matching both. If only opponent's ply 48 exists
  // (e.g. game ended on the user's previous ply), fall back to the
  // last entry with that move_number.
  const [initialMoveHandled, setInitialMoveHandled] = useState(false);
  useEffect(() => {
    if (initialMoveHandled) return;
    if (!decryptionData || decryptionData.length === 0) return;
    const params = new URLSearchParams(window.location.search);
    const raw = params.get("move");
    if (!raw) { setInitialMoveHandled(true); return; }
    const target = parseInt(raw, 10);
    if (isNaN(target) || target <= 0) { setInitialMoveHandled(true); return; }
    let idx = decryptionData.findIndex(
      (m) => m.move_number === target && m.is_user_move
    );
    if (idx === -1) {
      // Fallback: any entry on that full move (covers games where the
      // backend strips opponent plies or where is_user_move isn't set).
      for (let i = decryptionData.length - 1; i >= 0; i--) {
        if (decryptionData[i].move_number === target) { idx = i; break; }
      }
    }
    if (idx === -1) { setInitialMoveHandled(true); return; }
    setCurrentMoveIndex(idx);
    setBoardFen(decryptionData[idx].fen_after);
    applyCaptionArrows(decryptionData[idx]);   // also sets highlights
    setInitialMoveHandled(true);
    // applyCaptionArrows is useCallback(..., []) so its identity never
    // changes; listing it is a runtime no-op, and the effect's first line
    // returns once initialMoveHandled is set, so it still runs exactly
    // once. The file's other two call sites already list it.
  }, [decryptionData, initialMoveHandled, applyCaptionArrows]);

  // v78.3 — cancel in-flight playback when the user navigates moves.
  useEffect(() => {
    if (coachLinePlaybackIdx !== -1 && coachLinePlaybackIdx !== currentMoveIndex) {
      if (boardRef.current?.cancelVariation) {
        boardRef.current.cancelVariation();
      }
      setCoachLinePlaybackIdx(-1);
      setCoachLineStepIndex(-1);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentMoveIndex]);

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.target.tagName === 'TEXTAREA' || e.target.tagName === 'INPUT') return;
      switch (e.key) {
        case 'ArrowRight': e.preventDefault(); reviewNavigationRef.current.goForward?.(); break;
        case 'ArrowLeft': e.preventDefault(); reviewNavigationRef.current.goBackward?.(); break;
        case 'ArrowUp': e.preventDefault(); reviewNavigationRef.current.goToStart?.(); break;
        case 'ArrowDown': e.preventDefault(); reviewNavigationRef.current.goToEnd?.(); break;
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  const fetchDecryptionData = async (
    isRetry = false,
    generation = decryptionLoadRef.current.generation,
    tryAgain = false,
  ) => {
    const ownsRequest = () => generation === decryptionLoadRef.current.generation;
    let keepLoadingForRetry = false;
    const askAgainSoon = () => {
      keepLoadingForRetry = true;
      setLoading(true);
      decryptionLoadRef.current.retryTimer = setTimeout(() => {
        decryptionLoadRef.current.retryTimer = null;
        fetchDecryptionDataRef.current?.(true, generation);
      }, ASK_EVERY_MS);
    };
    if (!isRetry) decryptionLoadRef.current.missedAsks = 0;
    let answered = false;
    try {
      if (!ownsRequest()) return;
      if (!isRetry) setLoading(true);
      setError(null);
      
      // Use V5 endpoint
      const asks = [];
      if (requestedReviewVariant) asks.push(`review_variant=${encodeURIComponent(requestedReviewVariant)}`);
      // Only the button asks to build a review that failed. The page waiting
      // on its own must not, or a broken game is tried again for ever.
      if (tryAgain) asks.push("try_again=true");
      const reviewQuery = asks.length ? `?${asks.join("&")}` : "";
      const res = await fetch(
        `${API}/coach/decryption/v5/${gameId}${reviewQuery}`,
        { credentials: "include" }
      );
      if (!res.ok) throw new Error(COULD_NOT_LOAD);
      const data = await res.json();
      if (!ownsRequest()) return;
      answered = true;
      decryptionLoadRef.current.missedAsks = 0;
      
      if (data.status === "generating") {
        askAgainSoon();
        return;
      }
      
      if (data.error || !data.decryption_data) {
        setError(data.error || "Decryption data not available");
        return;
      }

      // 2026-07-03 (Focus-area badges): fetch the per-move badge map
      // in parallel with the caption fetch. Non-blocking — silent if
      // it fails, review still renders without badges.
      const perMoveRequest = fetch(
        `${API}/coach/decryption/per-move/${gameId}`, { credentials: "include" });
      perMoveRequest.catch(() => {}); // read, and reported, below
      // 9H: the clock line, from the watch's verdict on this game (one
      // line at the habit's move, or none). Silent if it fails.
      // The whole payload is kept now, not just `.line`: the same response
      // also carries `move_time_facts`, one plain clock fact per big mistake
      // (SCOPE_STEP2.md). It used to be narrowed to `.line` here, which threw
      // the facts away before anything could read them.
      const clockLineRequest = Promise.resolve()
        .then(() => fetch(`${API}/coach/play/clock-practice/review-line/${gameId}`, { credentials: "include" }))
        .then((r) => (r && r.ok ? r.json() : null)).then((j) => j || null).catch(() => null);
      let focusBadges = {};
      try {
        const bRes = await fetch(`${API}/games/${gameId}/focus-badges`, { credentials: "include" });
        if (bRes.ok) {
          const bJson = await bRes.json();
          focusBadges = bJson.badges || {};
        }
      } catch (_) { /* silent */ }

      // Path B: fetch per-move deterministic captions from the new
      // pipeline. We merge them into decryption_data, replacing the V5
      // `narrative` field so the rest of the UI (which reads
      // move.narrative) gets the deterministic caption automatically.
      // Same principle as Option B (decryption_block override) but
      // applied to EVERY move, not just critical moments.
      let perMoveData = data.decryption_data;
      try {
        const pmRes = await perMoveRequest;
        if (pmRes.ok) {
          const pmJson = await pmRes.json();
          const captionByKey = new Map();
          for (const c of (pmJson.captions || [])) {
            captionByKey.set(`${c.move_number}|${c.move_san}`, c);
          }
          perMoveData = data.decryption_data.map((m) => {
            const cap = captionByKey.get(`${m.move_number}|${m.move_san}`);
            // Teaching cue + principle id flow through regardless of
            // whether the base caption text is present. The cue is
            // the new named-principle habit reminder (≤20 words).
            const principle_cue = (cap && cap.principle_cue) || "";
            const principle_id = (cap && cap.principle_id) || null;
            // TIER 3 shape pattern (visual danger language). Highest-
            // priority engine-verified pattern in this position; at
            // most one per move, suppressed once-per-game in V5 wiring.
            const shape_pattern_id = (cap && cap.shape_pattern_id) || null;
            const shape_pattern_name = (cap && cap.shape_pattern_name) || "";
            const shape_pattern_desc = (cap && cap.shape_pattern_desc) || "";
            const shape_pattern_targets = (cap && cap.shape_pattern_targets) || [];
            // v78.2 (2026-05-23) — Mohit: "captions are loaded but UI
            // doesn't show anything." The V5 service writes the fresh
            // caption to m.caption (with caption_llm sibling). The
            // legacy per-move endpoint /coach/decryption/per-move/X
            // serves a different (older) caption surface — when its
            // text is empty (cap && !cap.text path), this branch was
            // setting narrative="" and silently dropping the v78
            // caption. Fix: prefer m.caption / m.caption_llm whenever
            // they're populated, regardless of what the per-move
            // endpoint returns. Per-move endpoint becomes the
            // FALLBACK, not the override.
            const fresh_caption = m.caption || "";
            if (fresh_caption) {
              return {
                ...m,
                narrative: fresh_caption,
                _caption_source: "v5_caption_field",
                principle_cue,
                principle_id,
                shape_pattern_id,
                shape_pattern_name,
                shape_pattern_desc,
                shape_pattern_targets,
              };
            }
            if (cap && cap.text) {
              return {
                ...m,
                narrative: cap.text,
                _caption_source: cap.source,
                principle_cue,
                principle_id,
                shape_pattern_id,
                shape_pattern_name,
                shape_pattern_desc,
                shape_pattern_targets,
              };
            }
            // Both V5 caption and per-move endpoint empty = honest 'no comment'.
            if (cap && !cap.text) {
              return {
                ...m,
                narrative: "",
                _caption_source: "silent",
                principle_cue,
                principle_id,
                shape_pattern_id,
                shape_pattern_name,
                shape_pattern_desc,
                shape_pattern_targets,
              };
            }
            return m;
          });
        }
      } catch (e) {
        console.warn("Per-move caption fetch failed; falling back to V5 narrative:", e);
      }
      if (!ownsRequest()) return;

      // 2026-07-03: attach focus_area badges to every move object. Cheap
      // second pass over perMoveData rather than threading through every
      // return branch in the caption merge above.
      if (perMoveData) {
        perMoveData = perMoveData.map((m) => {
          const b = badgesForCard(m, focusBadges[String(m.move_number)]);
          return b.length ? { ...m, _focus_badges: b } : m;
        });
        const clockPayload = await clockLineRequest;
        if (!ownsRequest()) return;
        const clockLine = clockPayload && clockPayload.line;
        if (clockLine) {
          perMoveData = perMoveData.map((m) => (
            m.is_user_move && Number(m.move_number) === Number(clockLine.move_number)
              ? { ...m, _clock_line: clockLine } : m));
        }
        // One time fact per big mistake, at that mistake's own move. A move
        // can carry this and the game-level line at once; they say different
        // things. Keyed by move number because that is what the backend
        // attaches by, and only on the student's own moves.
        const timeFacts = (clockPayload && clockPayload.move_time_facts) || [];
        if (timeFacts.length) {
          const byMove = new Map(timeFacts.map((f) => [Number(f.move_number), f]));
          perMoveData = perMoveData.map((m) => {
            const fact = m.is_user_move ? byMove.get(Number(m.move_number)) : null;
            return fact ? { ...m, _time_fact: fact } : m;
          });
        }
      }

      setDecryptionData(perMoveData);
      // We had to wait for these cards, so anything the page asked for before
      // now was answered without them.
      if (isRetry) onCardsBuiltRef.current?.();
      setMoveScoreboard(data.move_scoreboard || null);
      setGameTeachingPlan(data.game_teaching_plan || null);
      setTeachableEvents(data.teachable_events || []);
      setReflectionPrompts(data.reflection_prompts || []);
      setReflectionResponses(data.reflection_responses || []);
      setTapMoments(data.tap_moments || []);
      setTapResponses(data.tap_responses || []);
      setReviewValidation(data.review_validation || null);

      // Authoring mode: pull raw per-move facts when ?show_facts=1 is set.
      // Backend endpoint added 2026-05-13 for Parth's template-authoring round.
      if (showFacts) {
        try {
          const fRes = await fetch(`${API}/coach/decryption/facts/${gameId}`, { credentials: "include" });
          if (fRes.ok) {
            const fJson = await fRes.json();
            if (!ownsRequest()) return;
            const byKey = {};
            for (const m of (fJson.moves || [])) {
              byKey[`${m.move_number}|${m.move_san}`] = m;
            }
            setFactsByMove(byKey);
          }
        } catch (e) {
          if (ownsRequest()) console.warn("Facts fetch failed (show_facts mode):", e);
        }
      }
      if (!ownsRequest()) return;

      // Store habits report if available
      if (data.habits_report) {
        setHabitsReport(data.habits_report);
      }

      // CCT discipline narrative — null/missing means "no signal worth
      // narrating", show nothing. When present, it's a coach-voice line
      // celebrating either a held-initiative-after-miss segment or a
      // strong CCT streak.
      if (data.cct_narrative) {
        setCctNarrative(data.cct_narrative);
      }

      // Motif blind-spot — deterministic (no LLM), the player's top
      // recurring tactical pattern, anchored to this game when it
      // applies. Null means no weakness clears the bar; show nothing.
      if (data.motif_blindspot) {
        setMotifBlindspot(data.motif_blindspot);
      }

      // Voice layer (3 surfaces). All null when the user won.
      // truth_line       — 3-line Coach Voice headline
      // player_decryption — Story / Pattern / Carry-forward (identity)
      // decryption_block  — Plan Decryption (board-grounded prose)
      if (data.truth_line) {
        setTruthLine(data.truth_line);
      }
      if (data.player_decryption) {
        setPlayerDecryption(data.player_decryption);
      }
      if (data.decryption_block) {
        setDecryptionBlock(data.decryption_block);
      }
      if (data.pattern_evidence) {
        setPatternEvidence(data.pattern_evidence);
      }
      
      // Pre-load acknowledged concepts
      if (data.decryption_data) {
        const acked = new Set();
        data.decryption_data.forEach(m => {
          if (m.already_acknowledged && m.concept_id) {
            acked.add(m.concept_id);
          }
        });
        setAcknowledgedConcepts(acked);
      }
      
      // Fetch existing user thoughts for this game
      fetchUserThoughtsRef.current?.(gameId, generation);
    } catch (err) {
      if (!ownsRequest()) return;
      if (isRetry && !answered) {
        decryptionLoadRef.current.missedAsks = (decryptionLoadRef.current.missedAsks || 0) + 1;
        if (decryptionLoadRef.current.missedAsks <= MOST_MISSED_ASKS) {
          askAgainSoon();
          return;
        }
      }
      setError(answered ? err.message : COULD_NOT_LOAD);
    } finally {
      if (ownsRequest() && !keepLoadingForRetry) setLoading(false);
    }
  };
  // Fetch existing thoughts
  const fetchUserThoughts = async (
    targetGameId = gameId,
    generation = decryptionLoadRef.current.generation,
  ) => {
    try {
      const res = await fetch(`${API}/games/${targetGameId}/thoughts`, { credentials: "include" });
      if (res.ok) {
        const data = await res.json();
        if (generation !== decryptionLoadRef.current.generation) return;
        if (data.thoughts?.length > 0) {
          setUserThoughts((previous) => {
            const thoughts = { ...previous };
            data.thoughts.forEach((thought) => {
              const draft = previous[thought.move_number];
              if (!draft || draft.saved) {
                thoughts[thought.move_number] = {
                  text: thought.thought_text,
                  saved: true,
                };
              }
            });
            return thoughts;
          });
        }
      }
    } catch (e) {
      console.log("Could not fetch existing thoughts");
    }
  };
  // Save user thought for a move
  const saveThought = async (moveNumber, fen, category, text) => {
    // A tapped reason is passed in: the copy in state is not there yet when the
    // tap saves, and "Please enter your thought" was the answer to every tap.
    const thoughtText = (text ?? userThoughts[moveNumber]?.text)?.trim();
    const thoughtCategory = category || userThoughts[moveNumber]?.category || null;
    if (!thoughtText) {
      toast.error("Please enter your thought");
      return;
    }

    const owner = captureGameOwner();
    const targetGameId = gameId;
    setSavingThought(moveNumber);
    try {
      const res = await fetch(`${API}/games/${targetGameId}/thought`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          move_number: moveNumber,
          fen: fen || "",
          thought_text: thoughtText,
          weakness_category: thoughtCategory,
        })
      });
      if (!ownsGame(owner)) return;
      if (!res.ok) throw new Error("Failed to save");

      setUserThoughts(prev => ({
        ...prev,
        [moveNumber]: { text: thoughtText, saved: true }
      }));
      setThoughtInputOpen(prev => ({ ...prev, [moveNumber]: false }));
      toast.success("Thanks! This helps improve coaching.");
    } catch (e) {
      if (ownsGame(owner)) toast.error("Could not save thought");
    } finally {
      if (ownsGame(owner)) setSavingThought(null);
    }
  };

  // ── The proof step (docs/teaching_loop_scope.md) ────────────────────
  // He has walked the whole review, so the teaching is done and it is fair
  // to ask him to prove it.
  const reviewFinished = Boolean(
    decryptionData?.length && currentMoveIndex >= decryptionData.length - 1
  );

  // The concept this game actually taught.
  //
  // This used to read m.concept_id / m.plan.concept_id off the review cards,
  // and so it never once returned anything: those fields were retired on
  // 2026-05-11 ("legacy prose fields retired" — the V5 caption pipeline
  // replaced that prose) and this card was built in September against the
  // retired schema. Measured 2026-09-26: concept_id is null on all 16,292
  // stored cards, so the proof step has never appeared for any user.
  //
  // The detector event log has the answer, in the same vocabulary the puzzle
  // pools are keyed on. The backend picks the biggest mistake of the game and
  // applies the same should_offer_test gate the offer endpoint uses.
  const [testableConcept, setTestableConcept] = useState(null);

  useEffect(() => {
    if (!gameId || !reviewFinished) return;
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch(
          `${API}/coach/concept-test/for-game/${encodeURIComponent(gameId)}`,
          { credentials: "include" }
        );
        if (!res.ok) return;
        const data = await res.json();
        if (!cancelled && data?.concept_id) setTestableConcept(data);
      } catch {
        // Silent: no test offered is the ordinary outcome on about half of
        // games, and a failed lookup must never break the review itself.
      }
    })();
    return () => { cancelled = true; };
  }, [gameId, reviewFinished]);

  const goForward = useCallback(() => {
    if (!decryptionData || currentMoveIndex >= decryptionData.length - 1) return;
    resetFutureView();
    const i = currentMoveIndex + 1;
    setCurrentMoveIndex(i);
    setBoardFen(decryptionData[i].fen_after);

    const m = decryptionData[i];
    applyCaptionArrows(m);   // also sets highlights
  }, [decryptionData, currentMoveIndex, applyCaptionArrows]);

  const goBackward = useCallback(() => {
    if (!decryptionData || currentMoveIndex < 0) return;
    resetFutureView();
    const i = currentMoveIndex - 1;
    setCurrentMoveIndex(i);
    setBoardFen(i === -1 ? START_FEN : decryptionData[i].fen_after);
    setHighlights([]);
  }, [decryptionData, currentMoveIndex]);

  const goToStart = useCallback(() => {
    resetFutureView();
    setCurrentMoveIndex(-1);
    setBoardFen(START_FEN);
    setHighlights([]);
  }, []);

  const goToEnd = useCallback(() => {
    if (!decryptionData?.length) return;
    resetFutureView();
    const i = decryptionData.length - 1;
    setCurrentMoveIndex(i);
    setBoardFen(decryptionData[i].fen_after);
    setHighlights([]);
  }, [decryptionData]);
  const goToMove = useCallback((i) => {
    if (!decryptionData || i < -1 || i >= decryptionData.length) return;
    resetFutureView();
    setCurrentMoveIndex(i);
    setBoardFen(i === -1 ? START_FEN : decryptionData[i].fen_after);
    
    if (i >= 0) {
      applyCaptionArrows(decryptionData[i]);   // also sets highlights
    } else {
      setHighlights([]);
      setArrows([]);
    }
  }, [decryptionData, applyCaptionArrows]);

  const resetFutureView = () => {
    setShowingFutureMoves(false);
    setFutureMoveIndex(0);
    setArrows([]);
  };

  // Play future moves on the board (clickable line feature) - from position AFTER user's move
  const showFutureMoves = useCallback((moves, upToIndex) => {
    if (!decryptionData || currentMoveIndex < 0) return;
    
    const currentMove = decryptionData[currentMoveIndex];
    const startFen = currentMove.fen_after;
    
    try {
      const chess = new Chess(startFen);
      
      // Play moves up to the clicked one
      for (let i = 0; i <= upToIndex && i < moves.length; i++) {
        const move = chess.move(moves[i]);
        if (!move) break;
      }
      
      setBoardFen(chess.fen());
      setShowingFutureMoves(true);
      setFutureMoveIndex(upToIndex);
      
      // Draw arrow for last move
      const history = chess.history({ verbose: true });
      if (history.length > 0) {
        const lastMove = history[history.length - 1];
        setArrows([[lastMove.from, lastMove.to, "green"]]);
      }
    } catch (err) {
      console.error("Error showing future moves:", err);
    }
  }, [decryptionData, currentMoveIndex]);

  // Show ALTERNATIVE moves from position BEFORE the current move (for candidate moves)
  const showAlternativeMove = useCallback((move) => {
    if (!decryptionData || currentMoveIndex < 0) return;
    
    const currentMove = decryptionData[currentMoveIndex];
    const startFen = currentMove.fen_before; // Use position BEFORE the move!
    
    if (!startFen) {
      console.error("No fen_before available");
      return;
    }
    
    try {
      const chess = new Chess(startFen);
      const result = chess.move(move);
      
      if (!result) {
        console.error("Invalid move:", move, "from FEN:", startFen);
        return;
      }
      
      const altFen = chess.fen();
      setBoardFen(altFen);
      setShowingFutureMoves(true);
      setFutureMoveIndex(0);

      // The recommended move's own picture -- what it attacks, and the check
      // that stops the answer -- lives on THIS board, not on the one the card
      // renders, which is the position after the move actually played. The
      // backend ships it with the FEN it is true of, and we compare the two
      // before drawing so it can never land on the wrong position again.
      const bestArrows = currentMove.best_move_arrows;
      const bestFen = currentMove.best_move_arrows_fen;
      const samePosition =
        bestFen && altFen.split(" ").slice(0, 4).join(" ") ===
          String(bestFen).split(" ").slice(0, 4).join(" ");
      if (bestArrows?.length && samePosition) {
        setArrows(
          bestArrows
            .filter((a) => a?.from && a?.to)
            .map((a) => [a.from, a.to, a.color || "green"])
        );
      } else {
        // Otherwise just the move itself.
        setArrows([[result.from, result.to, "blue"]]);
      }
    } catch (err) {
      console.error("Error showing alternative move:", err, move);
    }
  }, [decryptionData, currentMoveIndex]);

  // The board shows the idea by itself.
  //
  // Mohit 2026-10-28, looking at his Nxe4 card: "ik clearly asked you to
  // build arrow, but you didn't do that". The card said "then d5 hits the
  // bishop and the knight at once" and the board showed nothing, because
  // the only thing that drew an arrow was a button, and the fork is not
  // true on the position the card sits on -- the pawn is still on d7 there,
  // and an arrow from d5 would be drawn from an empty square.
  //
  // So the line is replayed on the board, a ply at a time, and the fork
  // arrows are drawn on the frame the fork actually happens on. Every
  // square comes from line_steps, computed on the board in
  // describe_line_steps, so the picture cannot disagree with the sentence.
  // When it is done the board returns to the player's own position.
  const playBestLine = useCallback((card) => {
    const frames = buildLineFrames(card, namesMoveInText);
    if (!frames.length) return false;

    setShowingFutureMoves(true);
    const step = (i) => {
      if (i >= frames.length) {
        // Hold the last frame a moment, then give the player their board
        // back exactly as navigation left it.
        lineTimerRef.current = setTimeout(() => {
          lineTimerRef.current = null;
          setPlayingLine(null);
          setShowingFutureMoves(false);
          setBoardFen(card.fen_after);
          applyCaptionArrows(card);
        }, 1800);
        return;
      }
      setPlayingLine({ key: "auto", idx: i });
      setBoardFen(frames[i].fen);
      setArrows(frames[i].arrows);
      setHighlights(frames[i].highlights);
      // Each frame says how long it needs: the two that show the move you
      // played and step back off it get longer than a ply of the line.
      lineTimerRef.current = setTimeout(() => step(i + 1),
                                        frames[i].hold || 1500);
    };
    step(0);
    return true;
  }, [applyCaptionArrows]);

  // One place, so every way of reaching a card behaves the same -- arrow
  // keys, the move list, the eval graph, the first render.
  //
  // The gate is tactic_trigger, computed on the board in the backend: the
  // engine's move is a bigger piece taking a SMALLER DEFENDED one. Mohit
  // 2026-10-28, after a looser rule fired on 7.8 cards a game: "if you show
  // it on all moves, it might just irritate user". His rule is the
  // contradiction -- a capture that loses material on the square, which the
  // engine calls best anyway, because something is coming. An undefended
  // capture is not it: "Qxa1 ... this is exchanging queen, no tactic".
  // The phone review goes to the moves the coach named before Start, and ends
  // on one sentence. The arrows still go one move at a time.
  const opening = useGameOpening(gameId, phoneTwo);
  const named = useMemo(() => namedMoments(opening?.moments, decryptionData), [opening, decryptionData]);
  // What the page puts under the move list, told the game's own lesson.
  const end = typeof reviewEnd === "function" ? reviewEnd(opening) : reviewEnd;
  const walk = placeOnWalk(named, currentMoveIndex);
  const [walkDone, setWalkDone] = useState(false);
  useEffect(() => { setWalkDone(false); }, [currentMoveIndex, gameId]);

  // A move the coach has a question about, on the new phone review: nothing
  // there may give the answer away first, the replayed line included.
  const cardHere = decryptionData?.[currentMoveIndex];
  const askedHere = Boolean(phoneTwo && cc.enabled && cardHere?.is_user_move
    && cc.hasMoment(cardHere.move_number));
  useEffect(() => {
    stopLinePlayback();
    if (askedHere) return;
    // ...and only the FIRST card in this game carrying that recommendation.
    // Mohit's other finding: Rxf4 is the engine's move at moves 31, 32 and
    // 35 of one game because he kept missing it, so the identical line
    // would animate three times in one review.
    if (!shouldAnimateCard(decryptionData, currentMoveIndex)) return;
    const card = decryptionData[currentMoveIndex];
    playBestLine(card);
    return stopLinePlayback;
  }, [askedHere, currentMoveIndex, decryptionData, playBestLine, stopLinePlayback]);

  // Switching between the two reviews puts up a new board: whatever was playing
  // on the old one is over, and the move he was on is what the new one shows.
  const layoutRef = useRef(phoneTwo);
  useEffect(() => {
    if (layoutRef.current === phoneTwo) return;
    layoutRef.current = phoneTwo;
    stopLinePlayback();
    setCoachLinePlaybackIdx(-1);
    setCoachLineStepIndex(-1);
    goToMove(currentMoveIndex);
  }, [phoneTwo, stopLinePlayback, goToMove, currentMoveIndex]);

  const resetToCurrentMove = useCallback(() => {
    if (!decryptionData || currentMoveIndex < 0) return;
    setBoardFen(decryptionData[currentMoveIndex].fen_after);
    setShowingFutureMoves(false);
    setFutureMoveIndex(0);
    setArrows([]);
  }, [decryptionData, currentMoveIndex]);

  // Publish only functions/state from a committed render. Assigning these
  // refs during render can leak abandoned concurrent-render values into the
  // stable keyboard and request callbacks.
  useLayoutEffect(() => {
    fetchDecryptionDataRef.current = fetchDecryptionData;
    fetchUserThoughtsRef.current = fetchUserThoughts;
    reviewNavigationRef.current = { goForward, goBackward, goToStart, goToEnd };
    posCommentaryRef.current = posCommentary;
  });

  // Acknowledge a concept
  const acknowledgeConceptHandler = async (conceptId) => {
    const owner = captureGameOwner();
    try {
      const res = await fetch(`${API}/coach/decryption/acknowledge`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ concept_id: conceptId })
      });
      if (!ownsGame(owner)) return;
      if (res.ok) {
        setAcknowledgedConcepts(prev => new Set([...prev, conceptId]));
        toast.success("Got it! I'll remember you understand this.");
      }
    } catch (err) {
      if (ownsGame(owner)) toast.error("Failed to save acknowledgment");
    }
  };

  const handleSubmitFeedback = async () => {
    if (!feedbackText.trim() || currentMoveIndex < 0) return;
    const m = decryptionData[currentMoveIndex];
    const owner = captureGameOwner();
    const targetGameId = gameId;
    try {
      setSubmittingFeedback(true);
      // Post to /feedback/flag (writes to move_feedback) so the admin queue
      // has full diagnostics + rule_name. The old /coach/decryption/feedback
      // wrote to coaching_feedback with no rule context — insufficient for
      // the authoring queue to act on shape-pattern misfires.
      const res = await fetch(`${API}/feedback/flag`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          source: "lab",
          game_id: targetGameId,
          move_number: m.move_number,
          fen: m.fen_before || "",
          move_san: m.move_san || null,
          // coaching_text: the narrative the user saw (primary caption).
          // When the user flags a secondary (shape pattern) we also send
          // rule_name so the queue knows which layer misfired.
          coaching_text: m.narrative || "",
          user_note: feedbackText.trim(),
          severity: m.severity || null,
          cp_loss: m.cp_loss != null ? m.cp_loss : null,
          best_move: m.best_move || null,
          eval_before: m.eval_before != null ? m.eval_before : null,
          eval_after: m.eval_after != null ? m.eval_after : null,
          phase: m.phase || null,
          component: "GameDecryptionV5",
          concept_id: "not_helpful_flag",
          // rule_name: tracks which caption layer the user found inaccurate.
          // When a shape pattern (secondary narrative) is visible, default to
          // flagging that; otherwise flag the primary rule_name.
          rule_name: feedbackRuleName || m.rule_name || null,
          inaccuracy_reason: feedbackText.trim(),
        })
      });
      if (!ownsGame(owner)) return;
      if (res.ok) {
        toast.success("Flagged — thanks for the report.");
        setFeedbackOpen(false);
        setFeedbackText("");
        setFeedbackRuleName(null);
      }
    } catch (err) {
      if (ownsGame(owner)) toast.error("Failed to send feedback");
    } finally {
      if (ownsGame(owner)) setSubmittingFeedback(false);
    }
  };

  const rawCurrentMove = currentMoveIndex >= 0 ? decryptionData?.[currentMoveIndex] : null;

  // Hybrid narrative source: prefer decryption_block.moments[].text over
  // the V5 per-move narrative when available. The decryption pipeline
  // produces deterministic, correctly-attributed captions (templates +
  // coach overrides) while the V5 narrative sometimes mis-attributes
  // the SAN — e.g., showing 'wins the bishop' on the played move when
  // it actually describes the engine's best move. See feedback
  // fb_2b99199d5617 (Parth Gilda, Rf8 vs Rxd8). decryption_block only
  // covers ~4 critical moments per game; for non-matched moves we fall
  // back to V5 narrative so analysis pages still have prose for every
  // move.
  // Defensive filter for V5 text fields. Returns true when the string
  // matches a known-bad pattern surfaced in Parth Gilda's May 2026
  // review (77 issues across narrative / consequence / better_approach
  // / your_plan_now / candidate_moves). Most of these patterns come
  // from older V5 code that's been replaced — but the strings live on
  // in cached game_analyses records. Frontend filter is the cheapest
  // defensive layer.
  const _isV5TextStale = (text, cpLoss) => {
    const n = (text || "").trim();
    if (!n) return false;
    const lower = n.toLowerCase();
    return (
      // Cutesy piece names from older code.
      /\b(horsey|slicey|naughty knight|little soldier|boss knight)\b/i.test(n)
      // 'Sneaky! X creates a threat' overuse — fires on neutral moves.
      || /^sneaky!\s/i.test(n)
      // 'BOSS KNIGHT! ... monster ... hard to kick out' — childish framing.
      || (/\b(monster|boss)\b/i.test(n) && /hard to kick/i.test(n))
      // 'damn bad shit' — committed once.
      || /\bdamn bad\b/i.test(n)
      // 'X allows checkmate' when there's no actual forced mate.
      || (lower.includes("allows checkmate") && cpLoss != null && cpLoss < 1000)
      // Negative cp_loss + 'passive' — the move was actually good.
      || (cpLoss != null && cpLoss < 0 && lower.includes("passive"))
      // Generic context-blind platitudes.
      || /^make sure your pieces aren't on that diagonal/i.test(n)
      || /^recapture\? check if it's worth it first/i.test(n)
      || /^keep developing! castle if you haven't/i.test(n)
    );
  };

  const currentMove = useMemo(() => {
    if (!rawCurrentMove) return null;
    // decryption_block.moments[] override DISABLED — per-move endpoint
    // (which now sources from V5 caption pipeline, see backend commit
    // 13c1073b) is the single source of move-by-move text. LLM voice
    // moments live on their own surface (TruthHeadline / GameMoments),
    // also currently hidden for "tester sees only upgraded output."
    // Legacy plan-prose fields (consequence / better_approach /
    // your_plan_now) are nulled regardless of `_isV5TextStale` — they
    // are never rendered now (retire commit 13c1073b deleted the JSX),
    // so passing them through the filter is dead work. Candidate-move
    // SANs are preserved for the click-to-see-line buttons.
    const cleanedPlan = rawCurrentMove.plan
      ? {
          ...rawCurrentMove.plan,
          consequence: null,
          better_approach: null,
          transferable_learning: null,
          candidate_moves: (rawCurrentMove.plan.candidate_moves || []).map(c => ({
            ...c,
            idea: null,
          })),
        }
      : rawCurrentMove.plan;
    return {
      ...rawCurrentMove,
      narrative: rawCurrentMove.narrative || "",
      plan: cleanedPlan,
      your_plan_now: null,
      _narrative_source: "v5_caption",
    };
  }, [rawCurrentMove]);

  const orientation = userColor === "black" ? "black" : "white";
  // The new phone review is the move cards, for every game. A game can carry a
  // plan of chapters too, and while those won the layout it was never seen.
  const hasPersonalizedReview = !phoneTwo && Boolean(
    gameTeachingPlan
    && gameTeachingPlan.chapters?.length
    && teachableEvents.length
  );

  // docs/coaching_conversations_scope.md: landing on a move the coach picked
  // out is what makes it look. Only the student's own moves are ever picked, so
  // an opponent move with the same number never opens one. The hook refuses to
  // reopen a move it has already answered, so walking back is free.
  // When chapters exist, opening a chapter is what makes the coach look, and
  // that path calls open() itself. Two callers for one hook would be two engine
  // runs and two model calls for one moment, so only the owning path asks.
  useEffect(() => {
    if (hasPersonalizedReview) return;
    if (!cc.enabled || !currentMove || !currentMove.is_user_move) return;
    const moveNumber = Number(currentMove.move_number);
    if (!Number.isFinite(moveNumber) || !cc.hasMoment(moveNumber)) return;
    cc.open(moveNumber);
  }, [cc, currentMove, hasPersonalizedReview]);

  // "Show me the line you had in mind" is played on the position before one
  // move, so it is on the board only while the student is on that move. Until
  // 2026-12-10 it stayed there wherever he went: the list, the graph and the
  // highlight said 1...d6 over the pieces of move 13 (game 93caa134). It also
  // waits while he is trying a line of his own or watching one.
  const questionOnBoard = Boolean(
    cc.demoActive && !lb.active && !showingFutureMoves && !playingLine
    && currentMove?.is_user_move
    && Number(currentMove.move_number) === Number(cc.turn?.moveNumber)
  );
  // The last move on the question's board: his own, else the one before it.
  const questionLastMove = useMemo(() => {
    if (!questionOnBoard || !cc.demo) return null;
    if (!cc.demo.moves.length) {
      const before = decryptionData?.[currentMoveIndex - 1];
      return before ? getLastMoveSquares(before) : null;
    }
    try {
      const board = new Chess(cc.demo.startFen);
      let made = null;
      cc.demo.moves.forEach((san) => { made = board.move(san); });
      return made ? [made.from, made.to] : null;
    } catch {
      return null;
    }
  }, [questionOnBoard, cc.demo, decryptionData, currentMoveIndex]);

  // Fetch position commentary for mistake moves (lazy, one at a time)
  useEffect(() => {
    if (!currentMove || posCommentaryRef.current[currentMoveIndex]) return;
    const sev = currentMove.severity;
    if (sev !== "blunder" && sev !== "mistake" && sev !== "inaccuracy") return;
    const fen = currentMove.fen_before || currentMove.fen;
    if (!fen) return;

    const controller = new AbortController();
    (async () => {
      try {
        const res = await fetch(`${API}/coach/play/position/read`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          signal: controller.signal,
          body: JSON.stringify({ fen, user_color: userColor }),
        });
        if (res.ok && !controller.signal.aborted) {
          const data = await res.json();
          if (!controller.signal.aborted) {
            setPosCommentary(prev => ({ ...prev, [currentMoveIndex]: data }));
          }
        } else {
          console.warn("[Decrypt] Position read failed:", res.status);
        }
      } catch (e) {
        if (e.name !== "AbortError") {
          console.warn("[Decrypt] Position read error:", e.message);
        }
      }
    })();
    return () => controller.abort();
  }, [currentMoveIndex, currentMove, userColor]);

  if (loading) return (
    <div className="flex flex-col items-center justify-center h-96" data-testid="decryption-loading">
      <Loader2 className="w-8 h-8 animate-spin text-emerald-400" />
      <span className="mt-3 text-gray-500 dark:text-zinc-400">Your coach is going through every move...</span>
      <span className="mt-1 text-gray-400 text-sm">This can take a minute the first time.</span>
    </div>
  );

  if (error) return (
    <div className="flex flex-col items-center justify-center h-96 text-center" data-testid="decryption-error">
      <AlertTriangle className="w-12 h-12 text-amber-400 mb-4" />
      <p className="text-gray-600 dark:text-zinc-400 mb-2">{error}</p>
      <Button variant="outline" onClick={() => fetchDecryptionData(false, undefined, true)} className="mt-4">Try Again</Button>
    </div>
  );

  // The review's pieces, laid out twice below: the usual review, and the new
  // one, which goes down a phone or, `wide`, side by side on a computer.
  const phoneLayout = phoneTwo;
  // The coach's question waits for him: what was wrong stays back until he has
  // answered or skipped. Hidden while the question is on its way too, or the
  // answer would show first and then go.
  const turnHere = Number(cc.turn?.moveNumber) === Number(currentMove?.move_number) ? cc.turn : null;
  const answerHidden = phoneLayout && askedHere && !(turnHere && (
    cc.follow || cc.error || turnHere.silent || turnHere.failed
    || !turnHere.act?.input_mode || turnHere.act.input_mode === "none"));
  // Whatever changes the board brings it back into sight, and the words with
  // it. On a computer the two scroll inside the page, under its header.
  const seeBoard = () => {
    const page = containerRef.current;
    if (wide) page?.parentElement?.scrollTo?.({ top: 0 });
    if (page && page.getBoundingClientRect().top < 50) page.scrollIntoView?.({ block: "start", behavior: "smooth" });
  };
  // While the coach's line is on the board, the marks are that line's: the
  // played move's grade and squares would sit on pieces that are not there.
  const lineOnBoard = coachLinePlaybackIdx !== -1 && coachLinePlaybackIdx === currentMoveIndex;
  const openMove = (i) => { stopLinePlayback(); goToMove(i); seeBoard(); };
  // To a move the coach named: the board goes to the top, or on the first one
  // the buttons would be behind the bottom menu.
  const openNamed = (i) => {
    openMove(i);
    if (!wide) containerRef.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  };
  const phoneMoves = phoneLayout ? {
    onBack: currentMoveIndex >= 0 ? () => openMove(currentMoveIndex - 1) : null,
    onNext: decryptionData && currentMoveIndex < decryptionData.length - 1
      ? () => openMove(currentMoveIndex + 1) : null,
    // His own line or the coach's question has the board.
    canShow: !lb.active && !questionOnBoard,
    // While the walk is on, the wide button goes to the next named move.
    onMain: !walk.walking ? undefined
      : walk.next ? () => openNamed(walk.next.index) : () => { openMove(currentMoveIndex); setWalkDone(true); },
    mainLabel: !walk.walking ? undefined : walk.here ? "Next" : `Next: ${walk.next.san}`,
  } : null;

  const gameHighlights = !hasPersonalizedReview && (
        <>
          <PatternEvidence patternEvidence={patternEvidence} userColor={userColor} />
          <GameMoments moments={decryptionBlock?.moments || []} userColor={userColor} gameId={gameId} />
        </>
      );

        /* Board + vertical eval bar (2026-06-06). Bar reads the current
            move's white-POV eval; flips with orientation. */
  const board = (
        <div className={`flex gap-2 justify-center items-stretch mx-auto ${wide
          ? "max-w-[min(680px,calc(100vh_-_15rem))]" : "max-w-[540px]"}`}>
          {!hasPersonalizedReview && (
            <EvalBar
              evalCp={
                (lb.active || showingFutureMoves)
                  ? (currentMove?.eval_after ?? null)
                  : (currentMove
                      ? currentMove.eval_after
                      : (decryptionData?.[0]?.eval_before ?? 20))
              }
              mateIn={(!lb.active && !showingFutureMoves && currentMove)
                ? (currentMove.mate_in_after ?? null) : null}
              orientation={orientation}
            />
          )}
        {/* engine-line-board scopes the staggered arrow draw-in to this
            review board; see index.css.
            No React key here on purpose: keying this div on the arrow set
            would remount chessground on every arrow change -- flicker, lost
            piece animation, the board rebuilt to replay a 400ms effect.
            Unnecessary too, because chessground diffs shapes by cgHash and
            appends fresh <g> elements for changed ones, so the CSS animation
            fires on them by itself. */}
        <div className={`aspect-square w-full relative engine-line-board ${wide
          // Eight equal squares, or the board's own rounding leaves a dark edge.
          ? "shrink-0 [width:round(down,calc(100%_-_2.25rem),8px)]" : "max-w-[500px]"}`}>
          <LichessBoard
            ref={boardRef}
            vividArrows
            fen={questionOnBoard ? cc.demo.fen : (lb.active ? lb.fen : boardFen)}
            orientation={orientation}
            viewOnly={questionOnBoard
                ? false
                : (Boolean(playingLine) || showingFutureMoves || lb.busy)}
            // LichessBoard plays the move itself and calls onMove with one
            // object {from, to, san, ...}, not three arguments.
            onMove={(m) => (questionOnBoard
                ? cc.demoPlay(m.from, m.to, m.promotion)
                : lb.play(boardFen, m.from, m.to, m.promotion))}
            lastMove={lineOnBoard ? (coachLineLastMove || NO_MARKS)
              : questionOnBoard ? questionLastMove : lb.active ? lb.lastMove
              : !currentMove ? NO_MARKS   // the start of the game: no move has been made
              : (!showingFutureMoves ? getLastMoveSquares(currentMove) : null)}
            arrows={questionOnBoard || (answerHidden && !lb.active) ? NO_MARKS : lb.active ? lb.arrows : arrows}
            highlights={questionOnBoard || answerHidden || lb.active ? NO_MARKS : highlights}
            moveClassification={(() => {
              if (!currentMove || questionOnBoard || lb.active || showingFutureMoves || lineOnBoard) return null;
              const squares = getLastMoveSquares(currentMove);
              if (!squares) return null;
              const tier = resolveBadgeTier(currentMove);
              return tier ? { square: squares[1], type: tier, corner: phoneLayout } : null;
            })()}
          />
          
          {/* Future moves indicator */}
          {showingFutureMoves && !lb.active && (
            <div className="absolute top-2 left-2 bg-emerald-500/90 text-gray-900 text-xs px-2 py-1 rounded flex items-center gap-1">
              <Eye className="w-3 h-3" />
              Showing future line
              <button 
                onClick={resetToCurrentMove}
                className="ml-2 bg-white/20 hover:bg-white/30 px-1.5 py-0.5 rounded text-xs"
              >
                Reset
              </button>
            </div>
          )}
        </div>
        {/* close board+eval-bar flex row */}
        </div>
  );

  const evalGraph = !lb.active && !hasPersonalizedReview && (
          <EvalGraph
            data={decryptionData}
            currentIndex={currentMoveIndex}
            onSeek={goToMove}
          />
        );

  const moveList = !hasPersonalizedReview && (
          <MoveListV5
            decryptionData={decryptionData}
            currentMoveIndex={currentMoveIndex}
            onMoveClick={phoneLayout ? openMove : goToMove}
            follow={wide}
          />
        );

  const questionHint = questionOnBoard && (
          <p className="text-xs text-gray-500 dark:text-zinc-400 text-center" data-testid="question-hint">
            Your coach has a question about {currentMove.move_san}. Play your answer here.
          </p>
        );

  const feedbackPanel = feedbackOpen && currentMove && (
          <FeedbackPanel
            move={currentMove}
            ruleName={phoneLayout ? null : feedbackRuleName}
            feedbackText={feedbackText}
            setFeedbackText={setFeedbackText}
            onSubmit={handleSubmitFeedback}
            onCancel={() => { setFeedbackOpen(false); setFeedbackText(""); setFeedbackRuleName(null); }}
            submitting={submittingFeedback}
          />
        );

        /* docs/coaching_conversations_scope.md. Mounted on the review page's
            own move navigation, NOT only inside PersonalizedReviewCoach.
            Measured 2026-12-08 on the newest 300 prod analyses: every one
            stores a game_teaching_plan with 0 chapters, so
            hasPersonalizedReview is false for every game and a panel living
            only in that component would never be seen by anybody. Here it
            follows the move the student is actually looking at, which is the
            same Game Review page either way -- not a separate coaching page. */
        /* Exactly one of the two paths may mount it. Both share this one
            hook, so two mounts would render the same conversation twice and
            both would ask to open it. When chapters exist the chapter card
            owns it; otherwise the page does. */
  const conversation = !hasPersonalizedReview && cc.enabled && currentMove?.is_user_move
          && cc.hasMoment(currentMove?.move_number) && (
          <CoachingConversationPanel
            cc={cc}
            compact={phoneLayout}
            moveNumber={Number(currentMove?.move_number)}
          />
        );

  /* "Ask your coach" (ASK_YOUR_COACH_GAME_REVIEW.md, 20 Dec). It follows the
     board: it is handed the move he is looking at, and the server builds the
     position from the game's own PGN. Mounted on BOTH paths -- a student with
     a personalized review is still a student who may want to ask. */
  const askCoach = (
    <AskYourCoachHere
      gameId={gameId}
      move={currentMove ? {
        move_number: Number(currentMove.move_number),
        move_san: currentMove.move_san,
        is_user_move: Boolean(currentMove.is_user_move),
      } : null}
      userWhite={String(userColor || "white").toLowerCase() !== "black"}
      faulted={Boolean(currentMove && isFaultedCard(currentMove))}
      /* The same condition that puts the card's own why button on the page
         (see WhyThisWasBad below). One why question, in one place. */
      cardAsksWhy={Boolean(currentMove && isFaultedCard(currentMove)
                           && !isCoachStudyCard(currentMove))}
      /* On a phone it opens as a sheet over the bottom, so the board he is
         asking about stays on the screen while he reads the answer. */
      boardRef={boardBlockRef}
    />
  );

  const coachCard = hasPersonalizedReview ? (
          <PersonalizedReviewCoach
            gameId={gameId}
            plan={gameTeachingPlan}
            events={teachableEvents}
            prompts={reflectionPrompts}
            reflectionResponses={reflectionResponses}
            tapMoments={tapMoments}
            tapResponses={tapResponses}
            onChapterSelect={(event) => {
              const moveIndex = Number(event?.move?.ply) - 1;
              if (Number.isInteger(moveIndex)) goToMove(moveIndex);
            }}
            onShowVisual={(visual) => {
              setArrows(boardArrowsForReviewVisual(visual));
              setHighlights(visual?.highlights || []);
            }}
            onNavigate={(href) => navigate(href)}
            onReplay={() => goToStart()}
            moves={decryptionData}
            comparisonPlayingPly={
              coachLinePlaybackIdx >= 0 ? coachLinePlaybackIdx + 1 : null
            }
            onCompareCandidate={playCandidateComparison}
            conversation={cc}
          />
        ) : currentMoveIndex === -1 ? (
          <GameStartCard
            decryptionData={decryptionData}
            habitsReport={habitsReport}
            cctNarrative={cctNarrative}
            motifBlindspot={motifBlindspot}
            coachSummary={coachSummary}
            coreLesson={coreLesson}
            gameResult={gameResult}
            opponentName={opponentName}
            moveScoreboard={moveScoreboard}
            onBegin={goForward}
            phone={phoneLayout}
            opening={opening}
            gameId={gameId}
            onOpenStoryMove={(moment) => {
              // A story line names a move by either player. Match it on move
              // number AND the move itself AND whose move it was, so a
              // capture both sides played on the same move number (Bxa6,
              // ...Bxa6) opens the right one.
              const theirs = moment.side === "them";
              const i = (decryptionData || []).findIndex(
                (d) =>
                  Boolean(d.is_user_move) === !theirs &&
                  d.move_number === moment.move_number &&
                  d.move_san === moment.move_san
              );
              if (i >= 0) goToMove(i);
            }}
          />
        ) : answerHidden ? (
          <Card data-testid="answer-waiting">
            <CardContent className="space-y-3 p-4">
              <div className="flex items-center gap-2">
                <span className="text-lg font-bold text-foreground">{currentMove.move_san}</span>
                <Badge className="text-xs">Your move</Badge>
              </div>
              {turnHere && (
                <p className="text-sm text-muted-foreground">
                  Answer or skip, and I'll tell you what I saw.
                </p>
              )}
              <PhoneMoveBar onBack={phoneMoves.onBack} onNext={phoneMoves.onNext}
                            onMain={phoneMoves.onMain} nextLabel={phoneMoves.mainLabel} />
            </CardContent>
          </Card>
        ) : (
          <MoveCoachingCardV5
            // One card per move. Kept from move to move, the answer to "Why was
            // this bad?" stayed on screen under the next mistake.
            key={currentMoveIndex}
            phone={phoneMoves}
            move={currentMove}
            gameId={gameId}
            onWhyArrows={(a) => setArrows(a)}
            goldCaption={!reviewValidation && currentMove ? goldMap[`${currentMove.move_number}:${currentMove.move_san}`] : null}
            captionPref={!reviewValidation && currentMove ? prefMap[`${currentMove.move_number}:${currentMove.move_san}`] : null}
            onPrefer={(pref) => savePreference(currentMove, pref)}
            acknowledgedConcepts={acknowledgedConcepts}
            onAcknowledge={acknowledgeConceptHandler}
            onShowFutureMoves={showFutureMoves}
            onShowAlternativeMove={showAlternativeMove}
            onFeedbackClick={(ruleName) => {
              setFeedbackRuleName(ruleName || null);
              setFeedbackOpen(true);
            }}
            // v78.3 / v79.1 — "Play this line" wiring. Sub-component
            // is a separate functional component so it can't read the
            // parent's state directly. Pass: a boolean for whether
            // THIS move's playback is active + the current step + a
            // function to start playback + a function to cancel.
            isCoachLinePlaying={coachLinePlaybackIdx === currentMoveIndex}
            coachLineStepIndex={coachLineStepIndex}
            onPlayCoachLine={(lineMoves, startFen) => {
              if (!boardRef.current?.playVariation) return;
              if (phoneLayout) {
                // The board may be playing a line by itself already.
                seeBoard();
                stopLinePlayback();
                setShowingFutureMoves(false);
                setBoardFen(currentMove.fen_after);
              }
              setCoachLinePlaybackIdx(currentMoveIndex);
              setCoachLineStepIndex(-1);
              // The card's arrows belong to the card's position.
              setArrows([]);
              setHighlights([]);
              boardRef.current.playVariation(
                startFen,
                lineMoves,
                {
                  stepDelayMs: 2000,
                  onStep: onLineStep,
                },
              );
            }}
            onCancelCoachLine={(restoreFen) => {
              stopLinePlayback();
              boardRef.current?.cancelVariation?.();
              if (restoreFen && boardRef.current?.setPosition) {
                boardRef.current.setPosition(restoreFen);
              }
              applyCaptionArrows(currentMove);
              setCoachLinePlaybackIdx(-1);
              setCoachLineStepIndex(-1);
            }}
            onCompareCandidate={(comparison) => {
              // The button sits under the board on a phone, out of its sight.
              seeBoard();
              playCandidateComparison(comparison, currentMove.fen_before, currentMoveIndex);
            }}
            // Caption move click: draw arrow on the main board for any
            // SAN clicked in the narrative or principle_cue. Arrow
            // colour amber so it visually differs from green (last move).
            onCaptionMoveClick={(san, from, to) => setArrows([[from, to, "amber"]])}
            // Thought reflection props
            userThought={userThoughts[currentMove?.move_number]}
            thoughtInputOpen={thoughtInputOpen[currentMove?.move_number]}
            onToggleThoughtInput={(moveNum) => setThoughtInputOpen(prev => ({ ...prev, [moveNum]: !prev[moveNum] }))}
            onThoughtChange={(moveNum, text, category) => setUserThoughts(prev => ({ ...prev, [moveNum]: { text, category, saved: false } }))}
            onSaveThought={saveThought}
            savingThought={savingThought}
            // Enrichment props
            positionCommentary={posCommentary[currentMoveIndex]}
            openingAnalysis={coachReview?.opening_analysis}
            patternContext={coachReview?.pattern_context}
            onPlayBestLine={onPlayBestLine}
          />
        );

  const reviewExtras = (
    <>
        {/* The proof step. Appears once he has walked the whole review.
            Measured over 12,911 games, 95% surface exactly ONE concept, so
            this is one card and one test, not a pile of them.
            docs/teaching_loop_scope.md */}
        {reviewFinished && testableConcept && (
          <ConceptTestCard
            conceptId={testableConcept.concept_id}
            conceptText={testableConcept.transferable_learning || ""}
          />
        )}

        {/* Engine paths — the two Stockfish lines and the verdict read off
            them, shown so the rules can be written against what the engine
            actually said rather than against a caption. Mohit 2026-10-07:
            "give me the stockfish paths for the mistakes, somewhere there on
            the UI, so i can write the algorithm for you... like opportunity or
            punishment lines for both user and opponent." Same ?show_facts=1
            flag as the raw dump below it. */}
        {showFacts && currentMove && (() => {
          const rec =
            factsByMove[`${currentMove.move_number}|${currentMove.move_san}`] ||
            currentMove;
          const played = rec.pv_after_played || [];
          const best = rec.pv_after_best || [];
          const detail = rec.move_story_detail || {};
          const story = rec.move_story || null;
          const mover = rec.is_user_move ? "you" : "opponent";
          const tone =
            story === "punishment"
              ? "text-rose-300"
              : story === "opportunity"
              ? "text-amber-300"
              : "text-zinc-400";
          // Replay a line, and show what each move IS in words.
          //
          // Mohit 2026-10-08: "can we write short sentences there, like bishop
          // sacrifices on h7 and then checks king, king takes back, fork,
          // something very easy to explain" -- and "the piece that is under
          // attack should have a red background or something, so we see that
          // this is gone".
          //
          // Arrows say WHERE. A player who cannot already see the tactic
          // cannot read WHAT off three lines, so each ply gets a sentence of
          // a few words, and the square where a piece dies turns red as that
          // step lands. Both come from the backend, computed off the board,
          // so the words and the picture cannot disagree.
          const stepsFor = (key) => ((rec.line_steps || {})[key] || []);
          const seekTo = (moves, idx, running, key) => {
            if (!rec.fen_before) return;
            try {
              const game = new Chess(rec.fen_before);
              const drawn = [];
              for (let i = 0; i <= idx; i += 1) {
                const done = game.move(moves[i]);
                if (!done) break;
                const moverSide = i % 2 === 0;   // the side this card is about
                const last = i === idx;
                drawn.push([
                  done.from,
                  done.to,
                  last ? "amber" : moverSide ? "blue" : "palegrey",
                ]);
              }
              setBoardFen(game.fen());
              setShowingFutureMoves(true);
              setFutureMoveIndex(0);
              setArrows(drawn);
              const step = stepsFor(key)[idx];
              setHighlights(step && step.captured_square ? [step.captured_square] : []);
              if (!running) stopLinePlayback();
            } catch (err) {
              console.warn("engine-line replay failed:", moves[idx], err);
            }
          };
          const runLine = (key, moves) => {
            stopLinePlayback();
            const step = (i) => {
              if (i >= moves.length) {
                lineTimerRef.current = null;
                setPlayingLine(null);
                return;
              }
              setPlayingLine({ key, idx: i });
              seekTo(moves, i, true, key);
              lineTimerRef.current = setTimeout(() => step(i + 1), 1200);
            };
            step(0);
          };
          const Line = ({ label, lineKey, first, rest, hint }) => {
            const all = [first, ...rest].filter(Boolean);
            const live = playingLine && playingLine.key === lineKey;
            const steps = stepsFor(lineKey);
            return (
              <motion.div
                className="mb-3"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.25, delay: lineKey === "best" ? 0.08 : 0 }}
              >
                <div className="flex items-center gap-2 mb-1">
                  <p className="text-meta uppercase tracking-wider text-zinc-500">
                    {label}
                    {hint ? <span className="normal-case tracking-normal"> — {hint}</span> : null}
                  </p>
                  {all.length ? (
                    <button
                      type="button"
                      onClick={() => (live ? stopLinePlayback() : runLine(lineKey, all))}
                      className="text-meta px-1.5 rounded border border-zinc-700 text-zinc-300 hover:border-amber-400 hover:text-amber-200 transition-colors"
                      title={live ? "Stop" : "Play this line out on the board"}
                      data-testid={`play-line-${lineKey}`}
                    >
                      {live ? "stop" : "play"}
                    </button>
                  ) : null}
                </div>

                {steps.length ? (
                  <ol className="mb-1">
                    {steps.map((st, i) => {
                      const isNow = live && playingLine.idx === i;
                      const isPast = live && playingLine.idx > i;
                      return (
                        <motion.li
                          key={`${lineKey}-step-${i}`}
                          onClick={() => seekTo(all, i, false, lineKey)}
                          animate={isNow ? { x: [0, 3, 0] } : { x: 0 }}
                          transition={{ duration: 0.3 }}
                          className={
                            "flex gap-2 items-baseline text-meta leading-snug " +
                            "cursor-pointer rounded px-1 -mx-1 transition-colors " +
                            (isNow
                              ? "bg-amber-400/15 text-amber-100"
                              : isPast
                              ? "text-zinc-500 hover:bg-white/5"
                              : "text-zinc-300 hover:bg-white/5")
                          }
                        >
                          {/* w-14, not w-12: at the old 10px size a 7-character SAN measured
    42px and fit a 48px box; at the 12px `meta` step it measures 50.4px
    (JetBrains Mono, measured in-browser), so Qxd8=Q+ and exd8=Q# would
    have overflowed. */}
                          <span className="font-mono text-meta text-zinc-500 w-14 shrink-0">
                            {st.san}
                          </span>
                          <span>{st.text}</span>
                        </motion.li>
                      );
                    })}
                  </ol>
                ) : all.length ? (
                  <p className="text-meta font-mono text-zinc-200 break-words leading-relaxed">
                    {all.map((san, i) => (
                      <button
                        key={`${lineKey}-${i}-${san}`}
                        type="button"
                        onClick={() => seekTo(all, i, false, lineKey)}
                        className="mr-1 px-1 rounded text-zinc-300 hover:bg-amber-400/20 hover:text-amber-200 transition-colors"
                      >
                        {san}
                      </button>
                    ))}
                  </p>
                ) : (
                  <p className="text-meta font-mono text-zinc-600 dark:text-zinc-400">not stored</p>
                )}
              </motion.div>
            );
          };
          const swing = (v) => (v === null || v === undefined ? "—" : (v > 0 ? "+" : "") + v);
          return (
            <div
              className="mt-3 p-3 rounded border border-zinc-700 bg-zinc-900/50"
              data-testid="engine-paths-panel"
            >
              <div className="flex items-center justify-between mb-2">
                <p className="text-meta uppercase tracking-wider text-zinc-400">
                  engine paths · move {rec.move_number} {rec.move_san} ({mover})
                </p>
                <p className="text-meta font-mono">
                  <span className="text-zinc-500">cp_loss </span>
                  <span className="text-zinc-200">{rec.cp_loss ?? "—"}</span>
                  <span className="text-zinc-500"> · {rec.severity || "—"}</span>
                </p>
              </div>

              <div className="mb-3 pb-2 border-b border-zinc-800">
                <p className="text-meta uppercase tracking-wider text-zinc-500">verdict</p>
                <p className={`text-note font-semibold ${tone}`}>
                  {story || "not stored — re-render this game"}
                </p>
                <p className="text-meta font-mono text-zinc-500">
                  material over the played line {swing(detail.played_material_swing)}
                  {"  ·  over the best line "}{swing(detail.best_material_swing)}
                  {"  ·  short range "}
                  {swing(detail.played_material_swing_short)}/{swing(detail.best_material_swing_short)}
                </p>
              </div>

              <Line
                label="punishment line"
                lineKey="played"
                hint={`what happens after ${rec.move_san}`}
                first={rec.move_san}
                rest={played}
              />
              <Line
                label="opportunity line"
                lineKey="best"
                hint="what the engine wanted instead"
                first={rec.best_move_san}
                rest={best}
              />
            </div>
          );
        })()}

        {/* Authoring fact-dump panel — only when ?show_facts=1 is on URL.
            Shows the raw per-move record from decryption_v5_data so the
            caption author can see exactly which facts the extractor
            produced for this move. The header carries an Export-session
            button that downloads the full debug bundle (game + analysis
            + V5 records + voice layer + coach review) as a single JSON
            file. Built for offline debugging / sharing a session. */}
        {showFacts && currentMove && (() => {
          const rec = factsByMove[`${currentMove.move_number}|${currentMove.move_san}`];

          // Bundle exporter — fetches /api/lab/export/{gameId} and saves
          // the response as chessguru-session-{gameId}-{date}.json.
          const handleExport = async () => {
            const owner = captureGameOwner();
            const targetGameId = gameId;
            try {
              const res = await fetch(`${API}/lab/export/${targetGameId}`, {
                credentials: "include",
              });
              if (!ownsGame(owner)) return;
              if (!res.ok) {
                console.warn(`Export failed: ${res.status}`);
                return;
              }
              const data = await res.json();
              if (!ownsGame(owner)) return;
              const blob = new Blob([JSON.stringify(data, null, 2)], {
                type: "application/json",
              });
              const url = URL.createObjectURL(blob);
              const a = document.createElement("a");
              const date = new Date().toISOString().slice(0, 10);
              a.href = url;
              a.download = `chessguru-session-${targetGameId}-${date}.json`;
              document.body.appendChild(a);
              a.click();
              document.body.removeChild(a);
              URL.revokeObjectURL(url);
            } catch (e) {
              if (ownsGame(owner)) console.warn("Export error:", e);
            }
          };

          const Header = (
            <div className="flex items-center justify-between mb-2">
              <p className="text-meta uppercase tracking-wider text-zinc-400">
                {rec
                  ? `authoring · facts (move ${rec.move_number} ${rec.move_san})`
                  : "authoring · facts"}
              </p>
              <button
                onClick={handleExport}
                className="text-meta uppercase tracking-[0.18em] font-semibold text-zinc-300 hover:text-white border border-zinc-700 hover:border-zinc-500 rounded px-2 py-1 transition-colors"
                data-testid="export-session-bundle"
                title="Download full session debug bundle as JSON"
              >
                Export session JSON
              </button>
            </div>
          );

          if (!rec) {
            return (
              <div className="mt-3 p-3 rounded border border-zinc-700 bg-zinc-900/50">
                {Header}
                <p className="text-xs text-zinc-500">No raw record found for this move.</p>
              </div>
            );
          }
          return (
            <div className="mt-3 p-3 rounded border border-zinc-700 bg-zinc-900/50">
              {Header}
              <pre className="text-meta text-zinc-300 whitespace-pre-wrap break-all max-h-[420px] overflow-y-auto font-mono">
                {JSON.stringify(rec, null, 2)}
              </pre>
            </div>
          );
        })()}
    </>
  );

  if (phoneLayout) return (
    <div ref={containerRef} data-testid="game-decryption-v5" data-layout={wide ? "wide" : "phone"}
         className={wide
           ? "mx-auto grid max-w-[1240px] gap-6 p-5 lg:grid-cols-[minmax(0,1.5fr)_minmax(20rem,1fr)]"
           : "scroll-mt-14 space-y-3 p-4 pt-3"}>
      <div ref={boardBlockRef} data-testid="review-board-block"
           className={`min-w-0 space-y-3 ${wide ? "lg:sticky lg:top-5 lg:self-start" : ""}`}>
        {board}
        {lb.active && <LineBoardPanel lb={lb} gameFen={boardFen} />}
        {wide && evalGraph}
      </div>
      <div className="min-w-0 space-y-3">
      {walkDone ? (
        <>
          <p className="text-base leading-relaxed text-foreground" data-testid="walk-closing">{opening?.closing}</p>
          <PhoneMoveBar onBack={() => setWalkDone(false)} onNext={phoneMoves.onNext}
                        onMain={() => navigate(playHref)} nextLabel="Play a game" lead />
          {moveList}
        </>
      ) : currentMoveIndex === -1 ? (
        <>
          <PhoneGameOpening
            words={opening ? opening.words : null}
            start={(
              <>
                <PhoneMoveBar onNext={phoneMoves.onNext} nextLabel="Start" lead mainOff={!opening}
                              onMain={named.length ? () => openNamed(named[0].index) : undefined} />
                {/* Said once, at the start: under a card it sat half behind the bottom menu. */}
                {!lb.active && !showingFutureMoves && <LineBoardHint />}
              </>
            )}
          >
            {coachCard}
            {!wide && evalGraph}
            {reviewExtras}
            {gameHighlights}
            {end}
          </PhoneGameOpening>
          {moveList}
        </>
      ) : (
        <>
          {/* How the game stood. What went wrong is the card's to say. */}
          {walk.here && (
            <p className="text-base leading-relaxed text-foreground" data-testid="walk-line">{walk.here.got_there}</p>
          )}
          {conversation}
          {coachCard}
          {askCoach}
          {feedbackPanel}
          {!wide && evalGraph}
          {moveList}
          {reviewExtras}
          {gameHighlights}
          {end}
        </>
      )}
      </div>
    </div>
  );

  return (
    <>
      {reviewValidation && (
        <ReviewValidationPanel
          gameId={gameId}
          validation={reviewValidation}
          onModeChange={(variant) => {
            const next = new URLSearchParams(searchParams);
            next.set("review_variant", variant);
            setSearchParams(next, { replace: true });
          }}
          onSubmission={(submission) => {
            setReviewValidation((current) => current ? ({
              ...current,
              existing_submission: submission,
            }) : current);
          }}
        />
      )}
      {/* Voice layer, post-game. Hidden when user won.

          Locked 2026-05-04 — collapsed from three sections to ONE:
          Truth IS the post-game read, no Player Decryption block on
          default surface. Plan Decryption stays gated under "Show me why".
          Pattern Evidence (visual proof on a mini board) shipped
          2026-05-05 — rendered when the game has tracked-pattern
          evidence (king-safety / piece-safety so far). */}
      {/* TruthHeadline stays retired (LLM voice, separate workstream).
          GameMoments restored 2026-05-20 (Mohit): the 3-candidate
          turning-point puzzles is the load-bearing "highlights with
          options" UX. PatternEvidence stays — factual mini-board. */}
      {false && <TruthHeadline truthLine={truthLine} decryptionBlock={decryptionBlock} userColor={userColor} />}
      {gameHighlights}

    <div ref={containerRef} className="flex flex-col lg:flex-row gap-4 p-4" data-testid="game-decryption-v5">
      {/* LEFT: Board + Controls */}
      {/* The phone sheet scrolls this block back into view, so the answer is
          read with the board still on screen. The ref was on the new
          review's board block only, and this is the layout the game page
          actually renders (shot run, 20 Dec). */}
      <div ref={boardBlockRef} data-testid="review-board-block"
           className="lg:w-1/2 space-y-4">
        {/* Watch with coach (docs/coach_session_engine_scope.md): open to every
            student since 2026-12-09; renders nothing if availability says no. */}
        {!phoneTwo && <WatchWithCoach gameId={gameId} userColor={userColor} navigate={navigate} />}
        {board}

        {/* Horizontal eval graph below the board — whole-game timeline,
            click to jump (2026-06-06). Hidden in plan mode. */}
        {/* Play any line: the student's own moves, answered move by move. */}
        {lb.active ? <LineBoardPanel lb={lb} gameFen={boardFen} /> : (!showingFutureMoves && !questionOnBoard && <LineBoardHint />)}
        {questionHint}

        {evalGraph}

        {!hasPersonalizedReview && <div className="flex items-center justify-center gap-2">
          <Button variant="outline" size="icon" onClick={goToStart} disabled={currentMoveIndex === -1} data-testid="btn-go-start">
            <ChevronsLeft className="w-4 h-4" />
          </Button>
          <Button variant="outline" size="icon" onClick={goBackward} disabled={currentMoveIndex === -1} data-testid="btn-go-back">
            <ChevronLeft className="w-4 h-4" />
          </Button>
          <span className="px-4 text-sm text-gray-500 dark:text-zinc-400 min-w-[100px] text-center">
            {currentMoveIndex === -1 ? "Start" : `Move ${currentMove?.move_number || ""}`}
            {currentMove && !currentMove.is_user_move && " (opp)"}
          </span>
          <Button variant="outline" size="icon" onClick={goForward} disabled={!decryptionData || currentMoveIndex >= decryptionData.length - 1} data-testid="btn-go-forward">
            <ChevronRight className="w-4 h-4" />
          </Button>
          <Button variant="outline" size="icon" onClick={goToEnd} disabled={!decryptionData || currentMoveIndex >= decryptionData.length - 1} data-testid="btn-go-end">
            <ChevronsRight className="w-4 h-4" />
          </Button>
        </div>}

        {moveList}
      </div>

      {/* RIGHT: Coaching */}
      <div className="lg:w-1/2 space-y-4">
        {conversation}

        {coachCard}

        {askCoach}

        {reviewExtras}

        {feedbackPanel}
        
        <div className="text-xs text-gray-400 text-center">
          Arrow keys: left/right navigate • Click moves in explanation to see on board
        </div>
        {end}
      </div>
    </div>
    </>
  );
};


// ─── GAME START CARD ────────────────────────────────────────────────

const GameStartCard = ({ decryptionData, habitsReport, cctNarrative, motifBlindspot, coachSummary, coreLesson, gameResult, opponentName, moveScoreboard, onBegin, gameId, onOpenStoryMove, phone = false, opening = null }) => {
  if (!decryptionData?.length) return null;

  // Calculate stats
  const userMoves = decryptionData.filter(m => m.is_user_move);
  // The grade on the card, so this count is the one a student would reach by counting.
  const mistakes = userMoves.filter(m => ['mistake', 'blunder'].includes(resolveBadgeTier(m))).length;
  const bestMoves = userMoves.filter(m => m.is_best_move).length;
  const openingName = decryptionData[0]?.opening_name;
  
  // Build story hook from available data
  // Not on the phone, which has said it already, above Start.
  const storyHook = phone ? null : coachSummary?.opening_line || reviewCoachLine(coachSummary);
  // Not on the phone: one of six fixed labels ("Positional wanderer") under a
  // story that has just said what happened in this game.
  const lessonLabel = (!phone && coreLesson?.short_label) || null;
  const lessonText = (!phone && coreLesson?.lesson) || null;
  const takeaway = coachSummary?.actionable_takeaway || null;
  
  return (
    <div className="space-y-4" data-testid="game-start-card">
      {/* What this game left you (2026-10-21,
          docs/game_story_on_screen_scope.md). First, because it is the
          whole game in three lines; each row opens its move below. */}
      {phone
        ? <PhoneGameMore opening={opening} onOpenMove={onOpenStoryMove} />
        : <GameStoryPanel gameId={gameId} onOpenMove={onOpenStoryMove} />}

      {/* Story hook — the narrative intro */}
      {(storyHook || lessonLabel) && (
        <div className="rounded-lg border border-border bg-muted/30 p-5">
          {lessonLabel && (
            <span className="text-meta font-bold uppercase tracking-[0.15em] text-amber-600 dark:text-amber-400 mb-2 block">
              {lessonLabel}
            </span>
          )}
          {lessonText && (
            <p className="text-base font-semibold text-foreground leading-relaxed mb-2 font-heading">
              {lessonText}
            </p>
          )}
          {storyHook && !lessonText && (
            <p className="text-sm text-foreground leading-relaxed">
              {storyHook}
            </p>
          )}
          {takeaway && lessonText && (
            <p className="text-xs text-muted-foreground leading-relaxed mt-1">
              {takeaway}
            </p>
          )}
        </div>
      )}

      {/* Motif blind-spot — deterministic, memory-carrying line: the
          player's top recurring tactical pattern, anchored to this game
          when it applies. Leads before opening/stats on purpose (2026-08-07)
          -- "the coach remembers you" is the first thing shown, not a
          footnote. Null means no weakness clears the bar; render nothing. */}
      {motifBlindspot && (
        <div
          className="rounded-lg border border-violet-500/20 bg-violet-500/5 p-4"
          data-testid="motif-blindspot"
        >
          <p className="text-meta uppercase tracking-wider text-violet-500 dark:text-violet-400 font-semibold mb-1.5">
            What I've noticed
          </p>
          <p className="text-sm text-violet-800 dark:text-violet-300 leading-relaxed">
            {motifBlindspot}
          </p>
        </div>
      )}

      {/* Opening + Stats row */}
      <div className="flex items-stretch gap-3">
        {openingName && (
          <div className="flex-1 rounded-lg bg-emerald-500/8 border border-emerald-500/15 p-3.5">
            <p className="text-meta uppercase tracking-wider text-emerald-600 dark:text-emerald-400 font-semibold mb-0.5">Opening</p>
            <p className="text-sm font-medium text-foreground">{openingName}</p>
          </div>
        )}
        <div className="flex gap-2">
          <div className="w-16 rounded-lg bg-muted/50 border border-border p-3 text-center">
            <p className="text-lg font-bold text-foreground font-mono">{userMoves.length}</p>
            <p className="text-meta text-muted-foreground">Moves</p>
          </div>
          <div className="w-16 rounded-lg bg-emerald-500/8 border border-emerald-500/15 p-3 text-center">
            <p className="text-lg font-bold text-emerald-600 dark:text-emerald-400 font-mono">{bestMoves}</p>
            <p className="text-meta text-muted-foreground">Best</p>
          </div>
          <div className="w-16 rounded-lg bg-red-500/8 border border-red-500/15 p-3 text-center">
            <p className="text-lg font-bold text-red-500 font-mono">{mistakes}</p>
            <p className="text-meta text-muted-foreground">Errors</p>
          </div>
        </div>
      </div>
      
      {/* CCT discipline celebration — fires only when the analyzer
          detected a held-initiative-after-miss segment OR a strong
          forcing-move streak. Backend returns null when there's no
          signal worth narrating; in that case the block stays hidden. */}
      {/* CCT narrative block retired for "show only upgraded output"
          testing — LLM voice surface, separate pipeline from V5 captions. */}
      {false && cctNarrative && (<div />)}

      {/* What this analysis does. The phone's cards have no "I understand". */}
      {!phone && <div className="rounded-lg border border-border p-4 bg-background">
        <p className="text-sm text-muted-foreground leading-relaxed">
          Your coach will walk you through <strong className="text-foreground">every move</strong> — yours and your opponent's.
          Tap <span className="text-amber-600 dark:text-amber-400 font-medium">"I understand"</span> on each concept to track what you've learned.
        </p>
      </div>}

      {/* Every mistake in the game, both sides (2026-09-25).
          Derived server-side from the same move list this page is
          already holding, so it cannot drift from the cards. The
          opponent's errors are listed as chances, because that is what
          they were -- a game review that only lists your own mistakes
          teaches half the game. */}
      {!phone && moveScoreboard?.moments?.length > 0 && (
        <div
          className="rounded-lg border border-border bg-background p-4 space-y-3"
          data-testid="move-scoreboard"
        >
          <div className="flex items-baseline justify-between">
            <h3 className="text-sm font-medium text-foreground">
              Where the game turned
            </h3>
            <span className="text-meta text-muted-foreground">
              {moveScoreboard.moments.length} moment
              {moveScoreboard.moments.length === 1 ? "" : "s"}
            </span>
          </div>
          <ul className="space-y-1.5">
            {moveScoreboard.moments.map((m, i) => {
              const yours = m.side === "you";
              return (
                <li
                  key={`${m.move_number}-${m.move_san}-${i}`}
                  className="flex items-start gap-2.5 text-xs leading-relaxed"
                >
                  <span className="font-mono text-muted-foreground w-8 shrink-0 text-right">
                    {m.move_number}.
                  </span>
                  <span
                    className={`font-mono w-14 shrink-0 ${
                      yours ? "text-foreground" : "text-muted-foreground"
                    }`}
                  >
                    {m.move_san}
                  </span>
                  <span
                    className={`px-1.5 rounded text-meta uppercase tracking-wide shrink-0 ${
                      yours
                        ? m.severity === "blunder"
                          ? "bg-red-500/15 text-red-500"
                          : m.severity === "mistake"
                          ? "bg-orange-500/15 text-orange-500"
                          : "bg-yellow-500/15 text-yellow-600"
                        : "bg-emerald-500/15 text-emerald-500"
                    }`}
                  >
                    {yours ? m.severity : "their slip"}
                  </span>
                  <span className="text-muted-foreground">{m.text}</span>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {/* CTA: on a phone it is the move bar above this card. */}
      {!phone && <>
      <button 
        onClick={onBegin}
        className="w-full py-3.5 rounded-lg bg-foreground text-background font-medium text-sm hover:opacity-90 transition-opacity flex items-center justify-center gap-2"
        data-testid="begin-decrypt-btn"
      >
        <ChevronRight className="w-4 h-4" />
        Begin walkthrough
      </button>
      
      {/* Keyboard hint */}
      <p className="text-meta text-muted-foreground/60 text-center">
        or press the right arrow key
      </p>
      </>}
    </div>
  );
};


// ─── MOVE COACHING CARD V5 ──────────────────────────────────────────

// On-demand "Why" (2026-09-25, docs/why_button_scope.md).
//
// Every other caption is computed while the page renders, so when the
// system cannot derive a reason it still has to emit a sentence -- and
// emits one it does not know. Behind a button that deadline disappears:
// the backend can spend ~5s asking the engine for eight good moves and
// keep the first one it can actually explain from the board.
//
// The important case is `found: false`. It happens, it is correct, and
// it must render as "we cannot show a clear reason" -- never as a
// softer generated sentence. Filling that gap is the bug being removed.
const WhyThisWasBad = ({ gameId, move, opponent, onArrows, onPlayLine, askNow = false }) => {
  const [state, setState] = useState("idle"); // idle | loading | done
  const [result, setResult] = useState(null);
  const gone = useRef(false);
  useEffect(() => {
    gone.current = false;
    return () => { gone.current = true; };
  }, []);

  const ask = async () => {
    setState("loading");
    try {
      const res = await fetch(
        `${API}/coach/why/${gameId}/${move.move_number}` +
          `?san=${encodeURIComponent(move.move_san || "")}` +
          `&opponent=${opponent ? "true" : "false"}`,
        { credentials: "include" },
      );
      const data = await res.json();
      // He has moved on: the arrows would land on another move's board.
      if (gone.current) return;
      setResult(data);
      setState("done");
      if (data?.found && data.arrows?.length && onArrows) {
        // The line alternates sides from the first arrow, which is the
        // mover's: the move played (received) or the better move (missed).
        // Colour says whose move it is, as the card's own arrows do: red
        // theirs, blue ours, green the better move we did not play.
        const missed = data.direction === "missed";
        onArrows(
          data.arrows
            .filter((a) => a?.from && a?.to)
            .map((a, i) => [a.from, a.to, a.color || (i % 2 === 0 ? (missed ? "green" : "blue") : "red")]),
        );
      }
    } catch (e) {
      setResult({ found: false, reason: "engine_error" });
      setState("done");
    }
  };

  // The phone's "Show me" has already asked.
  useEffect(() => {
    if (askNow) ask();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The card is a light surface (bg-white / bg-red-50) whatever the app
  // theme, so this box is styled for it. The first version used dark-theme
  // classes (text-gray-200 on it) and the answer was close to invisible.
  if (state === "idle") {
    if (askNow) return null;
    return (
      <div className="mt-3">
        <button
          onClick={ask}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium text-sky-800 dark:text-sky-300 bg-sky-50 dark:bg-sky-500/10 border border-sky-200 dark:border-sky-500/30 hover:bg-sky-100 dark:hover:bg-sky-500/20 transition-colors"
          data-testid="why-btn"
        >
          <Lightbulb className="w-4 h-4" />
          {whyButtonLabel(move, opponent)}
        </button>
      </div>
    );
  }

  if (state === "loading") {
    return (
      <div className="mt-3 flex items-center gap-2 text-sm text-gray-700 dark:text-zinc-300" data-testid="why-loading">
        <Loader2 className="w-4 h-4 animate-spin text-sky-700 dark:text-sky-300" />
        <span>Looking at the position. This can take up to a minute&hellip;</span>
      </div>
    );
  }

  // The engine's reason is not the note's, so neither is called the why. The
  // better move is true either way (services/card_reason.py), and its line is
  // played on the board, never printed: Mohit 2026-12-16 on c6aae400, "now it
  // tells stockfish lines". A printed move list breaks the 2026-10-02 rule below.
  if (result?.reason === "differs_from_card" && result.line?.length) {
    const [better] = result.line;
    return (
      <div
        className="mt-3 rounded-lg border border-sky-200 dark:border-sky-500/30 bg-white/80 dark:bg-white/5 p-3 space-y-2"
        data-testid="why-better-line"
      >
        <p className="text-body text-gray-900 dark:text-zinc-100 leading-relaxed">
          Better was <span className="font-mono font-semibold text-emerald-700 dark:text-emerald-300">{better}</span>.
        </p>
        {onPlayLine && (
          <button
            type="button"
            onClick={() => onPlayLine(result.line, move.fen_before)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium text-sky-800 dark:text-sky-300 bg-sky-50 dark:bg-sky-500/10 border border-sky-200 dark:border-sky-500/30 hover:bg-sky-100 dark:hover:bg-sky-500/20 transition-colors"
            data-testid="why-play-line"
          >
            ▶ Play it out
          </button>
        )}
      </div>
    );
  }

  if (!result?.found) {
    // Deliberately blunt. See the note at the top of this component. The
    // engine's own choice is a true thing we can still show (2026-10-31, the
    // differential engine names it even when it finds no mechanism); nothing
    // else is added.
    return (
      <div
        className="mt-3 rounded-lg border border-gray-200 dark:border-white/10 bg-white/70 dark:bg-white/5 p-3 text-sm text-gray-700 dark:text-zinc-300 leading-relaxed"
        data-testid="why-none"
      >
        {result?.better_move ? (
          <>
            There is no single tactic to point at here.{" "}
            <span className="font-mono font-semibold text-gray-900 dark:text-zinc-100">{result.better_move}</span>{" "}
            was the better move.
          </>
        ) : (
          "We can’t show a clear reason for this one."
        )}
        {/* Mohit 2026-11-02: a position the engine cannot explain is queued
            and studied later on his machine (docs/why_queue_claude_scope.md).
            The server says which: `studying` while it waits, `no_lesson`
            when the study found nothing to teach. Nothing else is added. */}
        {result?.study?.text && (
          <p
            className={`mt-2 ${result.study.state === "no_lesson" ? "text-gray-700 dark:text-zinc-300" : "text-sky-800 dark:text-sky-300"}`}
            data-testid={`why-study-${result.study.state}`}
          >
            {result.study.text}
          </p>
        )}
      </div>
    );
  }

  return (
    <div
      className="mt-3 rounded-lg border border-sky-200 dark:border-sky-500/30 bg-white/80 dark:bg-white/5 p-3 space-y-2"
      data-testid="why-found"
    >
      <div className="text-meta uppercase tracking-wide text-sky-700 dark:text-sky-300 font-semibold">
        Why
        {result.engine === "studied" && (
          <span className="ml-2 normal-case tracking-normal font-normal text-gray-500 dark:text-zinc-400" data-testid="why-studied">
            · studied later by the coach
          </span>
        )}
      </div>
      <p className="text-body text-gray-900 dark:text-zinc-100 leading-relaxed">{result.text}</p>
      {result.better_move && result.direction === "received" && (
        <div className="text-sm text-gray-700 dark:text-zinc-300" data-testid="why-better">
          Better was{" "}
          <span className="font-mono font-semibold text-emerald-700 dark:text-emerald-300">{result.better_move}</span>.
          {/* Why it stops their reply, proved on the board (routes/coach.py _pair_better).
              The server sends better_move here only with that proof. */}
          {result.better_reason && (
            <span className="block mt-1" data-testid="why-better-reason">{result.better_reason}</span>
          )}
        </div>
      )}
      {/* The bare SAN list that used to sit here ("Re1 Bd2 Re2") was engine
          output, not coaching -- Mohit 2026-10-02: "why it was bad and what
          happens next are really bad stuff... they just run stockfish".
          The sentence above says the thing; the arrows are already drawn on
          the board, which is where a line belongs. */}
    </div>
  );
};

// The sentences that go with the arrows on the card itself.
//
// Colour carries whose move it is and matches the board exactly: their moves
// red, our forced replies grey, the move that costs the material darkest.
// `darkred` is the payoff of a line played against us, `green` the payoff of
// one we could have played.
const NARRATION_INK = {
  red: "text-rose-700 dark:text-rose-300",
  darkred: "text-rose-900 dark:text-rose-200 font-medium",
  palegrey: "text-zinc-500",
  blue: "text-blue-800 dark:text-blue-300",
  green: "text-emerald-800 dark:text-emerald-300 font-medium",
};

const ArrowNarration = ({ move }) => {
  const arrows = (move?.caption_arrows || []).filter((a) => a?.teach && a.from && a.to);
  if (arrows.length < 2) return null;          // one arrow needs no story
  const steps = (move?.line_steps || {}).played || [];
  if (!steps.length) return null;
  const bySquare = new Map();
  steps.forEach((st) => {
    if (st?.from && st?.to && st.text) bySquare.set(`${st.from}${st.to}`, st);
  });
  const told = arrows
    .map((a) => ({ arrow: a, step: bySquare.get(`${a.from}${a.to}`) }))
    .filter((x) => x.step);
  if (told.length < 2) return null;
  return (
    <ol className="mt-3 space-y-1" data-testid="arrow-narration">
      {told.map(({ arrow, step }, i) => (
        <li
          key={`${arrow.from}${arrow.to}${i}`}
          className={`text-note leading-snug ${NARRATION_INK[arrow.color] || "text-zinc-600 dark:text-zinc-400"}`}
        >
          {step.text}
        </li>
      ))}
    </ol>
  );
};

const GRADE_WORDS = {
  brilliant: "Brilliant", best: "Best move", excellent: "Excellent", good: "Good", okay: "Okay", book: "Theory",
  inaccuracy: "Inaccuracy", mistake: "Mistake", blunder: "Blunder", miss: "Miss", checkmate: "Checkmate",
};

const MoveCoachingCardV5 = ({
  move,
  gameId,
  // Lets the on-demand "Why" draw its line on the parent's board.
  onWhyArrows,
  goldCaption,
  captionPref,
  onPrefer,
  acknowledgedConcepts,
  onAcknowledge,
  onShowFutureMoves,
  onShowAlternativeMove,
  onFeedbackClick,
  // Thought reflection props
  userThought,
  thoughtInputOpen,
  onToggleThoughtInput,
  onThoughtChange,
  onSaveThought,
  savingThought,
  // Enrichment props
  positionCommentary,
  openingAnalysis,
  patternContext,
  onPlayBestLine,
  // Caption move-click: parent draws an arrow on the main board when
  // any chess move SAN in narrative or principle_cue is clicked.
  onCaptionMoveClick,
  // v78.3 / v79.1 — "Play this line" props (parent owns the state +
  // board ref).
  isCoachLinePlaying,
  coachLineStepIndex,
  onPlayCoachLine,
  onCancelCoachLine,
  onCompareCandidate,
  // A phone's card (review_2): { onBack, onNext, canShow }. The moves and one
  // "Show me" are on the card; the buttons and boxes that did the same are not.
  phone = null,
}) => {
  const [whyAsked, setWhyAsked] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [socraticHintOpen, setSocraticHintOpen] = useState(false);
  const [playingBetter, setPlayingBetter] = useState(false); // which line is on the board
  if (!move) return null;

  const isUser = move.is_user_move;
  const severity = move.severity || 'good';
  const priority = move.priority || (severity === 'good' ? 'silent' : 'essential');
  const weaknessMatch = move.weakness_match;
  const hasPlan = !!move.plan;
  const needsAck = move.needs_acknowledgment && move.concept_id && !acknowledgedConcepts.has(move.concept_id);
  const wasAcked = move.concept_id && acknowledgedConcepts.has(move.concept_id);
  
  // Show thought prompt for user mistakes
  // The engine grades five tiers, not three. backend/services/severity.py:73
  // is the list -- good / inaccuracy / mistake / serious / blunder -- and this
  // card tested for three words inline, so `serious` matched nothing: 54 cards
  // over 60 of Mohit's games, median 314cp lost, the second-worst tier there
  // is, treated here as if the move had been fine.
  const isMistake = isUser && FAULTED_SEVERITIES.has(severity);

  const hasThought = userThought?.saved;

  // Determine card style based on move type
  let borderClass = 'border-gray-200 dark:border-white/10 bg-white dark:bg-card';
  let headerIcon = <Brain className="w-5 h-5 text-blue-400" />;
  
  if (!isUser) {
    borderClass = 'border-indigo-500/30 bg-indigo-50 dark:bg-indigo-950/40';
    headerIcon = <Target className="w-5 h-5 text-indigo-400" />;
  } else if (['blunder', 'serious', 'mistake'].includes(severity)) {
    borderClass = 'border-red-500/30 bg-red-50 dark:bg-red-950/40';
    headerIcon = <AlertTriangle className="w-5 h-5 text-red-400" />;
  } else if (severity === 'inaccuracy' || passedUpMate(move)) {
    borderClass = weaknessMatch 
      ? 'border-amber-500/40 bg-amber-950/15 ring-1 ring-amber-500/20'
      : 'border-orange-500/30 bg-orange-50 dark:bg-orange-950/40';
    headerIcon = <Lightbulb className="w-5 h-5 text-orange-400" />;
  } else if (move.is_best_move) {
    borderClass = 'border-emerald-500/30 bg-emerald-50 dark:bg-emerald-950/40';
    headerIcon = <Trophy className="w-5 h-5 text-emerald-400" />;
  } else if (severity === 'good') {
    borderClass = 'border-emerald-500/20 bg-emerald-50/50 dark:bg-emerald-950/30';
    headerIcon = <CheckCircle2 className="w-5 h-5 text-emerald-400" />;
  }

  // Shared flag context for all inline flags on this move
  const flagCtx = {
    source: "lab",
    gameId,
    moveNumber: move.move_number,
    fen: move.fen_before || move.fen || "",
    moveSan: move.move_san,
    side: isUser ? "user" : "opponent",
    severity,
    cpLoss: move.cp_loss,
    bestMove: move.best_move,
    evalBefore: move.eval_before,
    evalAfter: move.eval_after,
    phase: move.phase,
    component: "GameDecryptionV5",
    opening: move.opening_name,
    goal: move.plan?.goal,
    consequence: move.plan?.consequence,
    betterApproach: move.plan?.better_approach,
    yourPlanNow: move.your_plan_now,
  };

  const shown = phone ? showMeLine(move) : null;
  const tier = phone ? resolveBadgeTier(move) : null;
  const showMe = () => {
    if (shown) {
      setPlayingBetter(shown.kind === "better");
      onPlayCoachLine?.(shown.moves, move.fen_before);
    } else {
      setWhyAsked(true);
    }
  };
  // Nothing to play: the engine can still be asked why, once.
  const canShow = Boolean(phone?.canShow && (
    shown || (isFaultedCard(move) && !isCoachStudyCard(move) && !whyAsked)));

  return (
    <>
    <Card className={`border ${borderClass}`} data-testid="move-coaching-card-v5">
      <CardContent className={phone ? "flex min-h-[13rem] flex-col gap-2 p-4" : "p-5 space-y-3"}>
        {/* ─── HEADER ──────────────────────────────────────── */}
        {/* Severity and phase tags removed — they were System-layer labels
            leaking into the Surface. The border color (red/amber) and the
            narrative below already convey how the move went. */}
        <div className="flex items-center gap-2">
          {headerIcon}
          <span className="font-bold text-gray-900 dark:text-zinc-100 text-lg">{move.move_san}</span>
          <Badge variant={isUser ? "default" : "secondary"} className="text-xs">
            {isUser ? "Your move" : "Opponent"}
          </Badge>
          {move.is_best_move && !tier && (
            <Badge className="text-xs bg-emerald-500/20 text-emerald-400 border-emerald-500/30">
              Best move!
            </Badge>
          )}
          {weaknessMatch && (
            <Badge className="text-xs bg-amber-500/20 text-amber-300 border-amber-500/30">
              {move.weakness_count > 1 ? `Seen ${move.weakness_count} times` : 'Seen before'}
            </Badge>
          )}
          {tier && (
            <span className="ml-auto text-note font-semibold text-gray-700 dark:text-zinc-300" data-testid="card-grade">
              {GRADE_WORDS[tier]}
            </span>
          )}
        </div>

        {/* 9H: the clock line at the habit's move, from the watch's own
            verdict on this game, so the coach and the review agree. */}
        {move._clock_line && (
          <p className="text-note text-gray-700 dark:text-zinc-300" data-testid="clock-review-line"
             data-outcome={move._clock_line.outcome}>
            {move._clock_line.text}
          </p>
        )}

        {/* ─── NARRATIVE ────────────────────────────────────── */}
        {move.narrative && (
          <div className="leading-relaxed group" data-testid="move-narrative">
            {goldCaption && (
              <div className="text-meta uppercase tracking-wide text-emerald-600 dark:text-emerald-400 font-semibold mb-1">
                ChessGuru
              </div>
            )}
            {/* 2026-07-03: Focus-area badges — per-move tag showing which
                coaching pattern this move fell under. Multiple badges
                possible (e.g., time + king_safety on the same move). */}
            {move._focus_badges && move._focus_badges.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mb-1.5">
                {move._focus_badges.map((b, i) => {
                  const bg = b.severity === "critical"
                    ? "bg-rose-100 dark:bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-500/30"
                    : b.severity === "moderate"
                    ? "bg-amber-100 dark:bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-500/30"
                    : "bg-zinc-100 dark:bg-white/10 text-zinc-700 dark:text-zinc-300 border-zinc-200 dark:border-white/10";
                  return (
                    <span
                      key={i}
                      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-meta font-medium ${bg}`}
                      title={b.label}
                    >
                      <span>{b.emoji}</span>
                      <span>{b.label}</span>
                      {/* Only a card's own reason carries a second half a student
                          reads ("attack first"). The analysis tags ("seq. miscalc",
                          "missed tactic", "4.0s") are our names for things, and the
                          tester read them as internal text (2026-12-14). */}
                      {badgeDetail(b) && <span className="opacity-70">· {badgeDetail(b)}</span>}
                    </span>
                  );
                })}
              </div>
            )}

            {/* Board Geometry moment — the shape this move made, missed, or allowed.
                Copy, arrows and highlights all come from board_geometry_service,
                the same source the lessons and PWC moments use, so the wording
                cannot drift between surfaces. */}
            {move.geometry_moments && move.geometry_moments.length > 0 && (() => {
              const g = move.geometry_moments[0];
              const tone =
                g.moment_type === "found"
                  ? "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-300 dark:border-emerald-500/30 text-emerald-800 dark:text-emerald-300"
                  : g.moment_type === "allowed"
                  ? "bg-rose-50 dark:bg-rose-950/40 border-rose-300 dark:border-rose-500/30 text-rose-800 dark:text-rose-300"
                  : "bg-amber-50 dark:bg-amber-950/40 border-amber-300 dark:border-amber-500/30 text-amber-800 dark:text-amber-300";
              return (
                <div className={`mb-2 rounded-lg border px-3 py-2 ${tone}`} data-testid="geometry-moment">
                  <div className="text-meta font-bold uppercase tracking-wide opacity-80">
                    {g.eyebrow}
                  </div>
                  {g.explanation && (
                    <p className="mt-1 text-meta leading-relaxed">{g.explanation}</p>
                  )}
                  {g.lesson && (
                    <p className="mt-1 text-meta italic opacity-90">{g.lesson}</p>
                  )}
                  {g.module_id && (
                    <a
                      href={`/training/geometry/${g.module_id}`}
                      className="mt-2 inline-flex items-center gap-1.5 rounded-full border border-current/30 px-2.5 py-1 text-meta font-medium hover:opacity-80"
                    >
                      <GraduationCap className="w-3.5 h-3.5" />
                      <span>Practise this shape</span>
                    </a>
                  )}
                </div>
              );
            })()}

            {/* [PART B] Training plan badges — show which active training this relates to */}
            {move.related_training_plans && move.related_training_plans.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mb-2">
                {move.related_training_plans.map((plan, i) => (
                  <a
                    key={i}
                    href={`/training/prescribed?plan=${plan.plan_id}`}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border bg-blue-50 dark:bg-blue-500/10 border-blue-300 dark:border-blue-500/30 text-blue-700 dark:text-blue-300 hover:bg-blue-100 dark:hover:bg-blue-500/20 transition-colors cursor-pointer text-meta font-medium"
                    title={plan.description || `Related to your ${plan.plan_name} training`}
                  >
                    <GraduationCap className="w-3.5 h-3.5" />
                    <span>Training: {plan.plan_name}</span>
                  </a>
                ))}
              </div>
            )}
            {isCoachStudyCard(move) && !goldCaption && (
              <div
                className="text-meta uppercase tracking-wide text-sky-700 dark:text-sky-300 font-semibold mb-1"
                data-testid="coach-study-label"
              >
                {COACH_STUDY_LABEL}
              </div>
            )}
            <ClickableCaption
              text={move.narrative}
              fen={move.fen_before}
              onMoveSelect={onCaptionMoveClick}
              className="text-sm text-gray-700 dark:text-zinc-300"
            />
            <InlineFlag section="narrative" flaggedText={move.narrative} context={flagCtx} />
            {/* One sentence from a concept detector that has earned the right
                to speak. Six were unmuted on 2026-10-17 after board-verifier
                evidence (docs/detectors_speak_scope.md); forty-two others
                still compute an opinion and say nothing, which is correct
                until their claims have been checked. It sits under the
                caption because it is a second, smaller idea about the same
                move -- what you did right, and the rule behind it. */}
            {move.concept_sentence?.sentence && (
              <div
                data-testid="concept-sentence"
                className="mt-2 border-l-2 border-emerald-500/50 pl-3"
              >
                <p className="text-sm text-gray-800 dark:text-zinc-200">
                  {move.concept_sentence.sentence}
                </p>
                <p className="mt-0.5 text-xs text-gray-600 dark:text-zinc-400">
                  {move.concept_sentence.principle}
                </p>
              </div>
            )}
            {/* The arrows, in words. Mohit 2026-10-09: "when i am not using
                show facts, it should still show sentences for the arrow...
                after caption, it should show the arrows and the small
                sentences". The narration existed since 2026-10-08 but only
                inside the ?show_facts=1 panel, so an ordinary reader got the
                picture with nothing to read it by.

                Matched to the drawn arrows by square, never by index: the
                steps list starts with the played move, which is not drawn,
                and extra arrows from other builders are not in the line at
                all. Matching on from/to means a sentence can only appear
                beside an arrow that is really on the board, and an arrow with
                no sentence stays silent rather than borrowing its
                neighbour's. */}
            <ArrowNarration move={move} />
          </div>
        )}
        {/* A card the coach left without words says what its own move did,
            from the board (lib/ownStep.js). */}
        {!move.narrative && ownStepSentence(move) && (
          <p className="leading-relaxed text-zinc-700 dark:text-zinc-300" data-testid="move-own-step">
            {ownStepSentence(move)}
          </p>
        )}

        {/* One plain fact about the clock on this move, under the caption it
            belongs to (SCOPE_STEP2.md section 2). Only on a mistake or a
            blunder, and only about THIS move -- the game-level clock line
            above says a different thing and both may appear. The text is
            rendered exactly as the server sends it and never carries a
            number, which backend/tests/test_time_fact_says_no_numbers.py
            locks. One line, same indent on phone and desktop, no new row of
            controls and no icon column. */}
        {move._time_fact && move._time_fact.text && (
          <p className="text-note text-gray-700 dark:text-zinc-300"
             data-testid="move-time-fact"
             data-fact={move._time_fact.key}>
            <span aria-hidden="true" className="mr-1">♟</span>
            {move._time_fact.text}
          </p>
        )}

        {/* ─── SOCRATIC COACHING (rating-aware, computed but never
            rendered before 2026-08-01) ──────────────────────────
            caption_pipeline writes this for qualifying user mistakes and
            it flows onto `move` via the existing ...m spread above.
            2026-08-03: gated on .narrative/.plan because every variant in
            R18_socratic_user_mistake.json shipped question/hint as empty
            strings, so gating on .question would never have rendered.
            2026-09-11: all 19 variants are authored, so the question and
            the click-to-reveal hint are back. The gate stays on
            narrative/plan — each field renders only when populated, so a
            future unauthored variant degrades instead of blanking. */}
        {!phone && move.socratic_coaching && (move.socratic_coaching.narrative || move.socratic_coaching.plan) && (
          <div className="mt-3 pt-3 border-t border-violet-200/60 dark:border-violet-500/20" data-testid="socratic-coaching">
            <div className="flex items-start gap-2">
              <Lightbulb className="w-4 h-4 text-violet-500 flex-shrink-0 mt-0.5" />
              <div>
                {move.socratic_coaching.narrative && (
                  <p className="text-sm text-violet-800 dark:text-violet-300 leading-relaxed">
                    {move.socratic_coaching.narrative}
                  </p>
                )}
                {move.socratic_coaching.plan && (
                  <p className="text-sm text-gray-600 dark:text-zinc-400 leading-relaxed mt-1.5">
                    {move.socratic_coaching.plan}
                  </p>
                )}
                {move.socratic_coaching.question && (
                  <p
                    className="text-sm font-medium text-violet-900 dark:text-violet-200 leading-relaxed mt-2"
                    data-testid="socratic-question"
                  >
                    {move.socratic_coaching.question}
                  </p>
                )}
                {move.socratic_coaching.question && move.socratic_coaching.hint && (
                  socraticHintOpen ? (
                    <p
                      className="text-sm text-gray-600 dark:text-zinc-400 leading-relaxed mt-1.5"
                      data-testid="socratic-hint"
                    >
                      {move.socratic_coaching.hint}
                    </p>
                  ) : (
                    /* Answer first, then check — revealing the hint with the
                       question defeats the point of asking one. */
                    <button
                      type="button"
                      onClick={() => setSocraticHintOpen(true)}
                      className="text-xs font-medium text-violet-600 dark:text-violet-300 hover:underline mt-1.5"
                      data-testid="socratic-hint-reveal"
                    >
                      Show me how to work it out
                    </button>
                  )
                )}
              </div>
            </div>
          </div>
        )}

        {/* ─── CLAUDE GOLD (tester) ──────────────────────────── */}
        {/* Side-by-side gold benchmark for on-the-fly evaluation. Only
            renders on gold-baked moves (goldCaption empty otherwise). */}
        {goldCaption && (
          <div className="mt-2 pt-3 border-t border-amber-300/50" data-testid="move-gold-caption">
            <div className="text-meta uppercase tracking-wide text-amber-600 font-semibold mb-1">
              Claude gold (tester)
            </div>
            <p className="text-sm text-amber-900/90 leading-relaxed whitespace-pre-line">
              {goldCaption}
            </p>
          </div>
        )}

        {/* ─── WHICH DO YOU PREFER? (tester compare vote) ─────── */}
        {/* Static class strings only — Tailwind purges dynamically-built names. */}
        {goldCaption && onPrefer && (
          <div className="mt-3 pt-3 border-t border-border flex items-center gap-2 flex-wrap" data-testid="caption-prefer">
            <span className="text-meta text-muted-foreground">Which is better for a 1000 player?</span>
            {[
              { key: "system", label: "ChessGuru", on: "bg-emerald-500 text-white border-transparent", off: "bg-transparent text-emerald-600 dark:text-emerald-400 border-emerald-400/50 hover:bg-emerald-500/10" },
              { key: "gold", label: "Claude gold", on: "bg-amber-500 text-white border-transparent", off: "bg-transparent text-amber-600 border-amber-400/50 hover:bg-amber-500/10" },
              { key: "neither", label: "Neither", on: "bg-zinc-500 text-white border-transparent", off: "bg-transparent text-zinc-500 border-zinc-400/50 hover:bg-zinc-500/10" },
            ].map((opt) => (
              <button
                key={opt.key}
                onClick={() => onPrefer(opt.key)}
                className={`px-2 py-0.5 rounded text-meta font-medium border transition-colors ${captionPref === opt.key ? opt.on : opt.off}`}
              >
                {captionPref === opt.key ? "✓ " : ""}{opt.label}
              </button>
            ))}
          </div>
        )}

        <CandidateComparisonCard
          comparison={move.candidate_comparison}
          playing={isCoachLinePlaying}
          onCompare={onCompareCandidate}
        />

        {/* The why, on demand, for a faulted move on EITHER side.
            Mohit 2026-10-28: "for move from both sides, inaccuracy,
            mistakes or blunders". It used to read `isUser && (blunder ||
            mistake)`, which missed three things at once: their moves
            entirely, our `serious` tier (250-399cp, 0.7 a game), and our
            inaccuracies, which the practical tier files under `good` with
            the real grade in severity_canonical (5 a game). */}
        {isFaultedCard(move) && !isCoachStudyCard(move) && (!phone || whyAsked) && (
          <WhyThisWasBad
            askNow={Boolean(phone)}
            gameId={gameId}
            move={move}
            opponent={!isUser}
            onArrows={onWhyArrows}
            onPlayLine={(line, fen) => { setPlayingBetter(true); onPlayCoachLine?.(line, fen); }}
          />
        )}

        {/* v78.3 — "Play this line" button. Visible on user-mistake
            moves where V5 surfaced a coach_line_length_hint (or a
            trap_line_full). Animates engine's PV / trap_line on the
            board with 2-second pacing. Mirrors the GameAnalysis-side
            implementation but uses LichessBoard's new playVariation. */}
        {!phone && (() => {
          if (move.candidate_comparison) return null;
          // Build coachLine in-line so we don't pollute the outer scope.
          // v78.4 — fires on both user mistakes AND opp mistakes. For
          // opp moves the backend ships an explicit coach_line_moves
          // list ([opp_played, user_reply, opp_followup, user_cont]).
          // For user moves, falls back to pv_after_best sliced by hint.
          const trap = move.trap_line_full;
          let lineMoves = null;
          let lineSteps = null;
          let lineKind = null;
          if (Array.isArray(trap) && trap.length > 0) {
            lineMoves = trap.map((s) => s.move).filter(Boolean);
            lineSteps = trap;
            lineKind = "trap";
          } else if (Array.isArray(move.coach_line_moves) && move.coach_line_moves.length > 0) {
            // v78.4: explicit coach line (opp mistakes), and since v176 the
            // punishment line on our OWN mistakes -- the backend leads that
            // one with the played move, so it animates from fen_before and
            // shows the mistake followed by what the opponent does about it.
            // Respect the length hint here too. This branch used the list
            // raw, so the one field meant to cap the line was read by the
            // pv branch only -- and this is the branch that renders on a
            // user's own mistake. Mohit 2026-09-26, on a one-move blunder
            // that played out nine moves: "why play it out show up so much
            // moves for this too".
            const hint = move.coach_line_length_hint || 0;
            lineMoves =
              hint >= 1 ? move.coach_line_moves.slice(0, hint) : move.coach_line_moves;
            lineSteps = lineMoves.map((m) => ({ move: m, explanation: null }));
            lineKind = "punishment";
          } else if ((move.pv_after_best || []).length > 0 && (move.coach_line_length_hint || 0) >= 1) {
            const sliced = (move.pv_after_best || []).slice(0, move.coach_line_length_hint);
            lineMoves = sliced;
            lineSteps = sliced.map((m) => ({ move: m, explanation: null }));
            lineKind = "pv";
          }
          if (!lineMoves || !lineMoves.length) return null;
          return (
            <div className="mt-2">
              {!isCoachLinePlaying && (
                <button
                  onClick={() => { setPlayingBetter(false); onPlayCoachLine?.(lineMoves, move.fen_before); }}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-medium bg-amber-500/10 text-amber-500 hover:bg-amber-500/20 border border-amber-500/30"
                  data-testid="play-this-line-btn"
                >
                  ▶ {isUser ? "Why? Play it out" : "Show me on the board"}
                </button>
              )}
              {isCoachLinePlaying && (
                <div className="rounded border border-amber-500/30 bg-amber-500/5 p-2.5 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-xs uppercase tracking-wide text-amber-500 font-medium">
                      {playingBetter ? "The better line"
                        : lineKind === "trap" ? "Trap line"
                        : lineKind === "punishment"
                          ? (isUser ? "What happens next" : "Why it works")
                        : "The better line"}
                    </span>
                    <button
                      onClick={() => onCancelCoachLine && onCancelCoachLine(move.fen_after)}
                      className="text-meta text-gray-500 dark:text-zinc-400 hover:text-gray-300"
                    >
                      Back to game
                    </button>
                  </div>
                  {/* Only transcribe a line that EXPLAINS itself. Trap lines
                      carry an explanation per move (authored in traps.json);
                      engine punishment lines set explanation: null, so this
                      collapsed to "1. h4  2. h5  3. g5" -- ply numbers reading
                      as move numbers, both sides mixed, no teaching. The board
                      animation is the value there, not the transcript. */}
                  {!playingBetter && shouldTranscribeLine(lineSteps) && (
                  <ol className="space-y-0.5">
                    {lineSteps.map((s, i) => {
                      const isCurrent = i === (coachLineStepIndex ?? -1);
                      const isPlayed = i <= (coachLineStepIndex ?? -1);
                      return (
                        <li
                          key={`${i}-${s.move}`}
                          className={`text-xs leading-relaxed ${
                            isCurrent ? "text-amber-300" : isPlayed ? "text-gray-300" : "text-gray-500 dark:text-zinc-400"
                          }`}
                        >
                          <span className="font-mono mr-2">{i + 1}. {s.move}</span>
                          {s.explanation && <span>{s.explanation}</span>}
                        </li>
                      );
                    })}
                  </ol>
                  )}
                </div>
              )}
            </div>
          );
        })()}

        {/* Teaching cue — named-principle habit reminder. Rendered
            as a smaller italic line under the diagnosis so the
            diagnostic caption and the habit cue stay visually
            distinct. Cue lives on move.principle_cue (set in
            currentMove useMemo, sourced from per-move endpoint). */}
        {move.principle_cue && (
          <div
            className="leading-relaxed group mt-1.5 pl-3 border-l-2 border-amber-500/30"
            data-testid="move-principle-cue"
          >
            <ClickableCaption
              text={move.principle_cue}
              fen={move.fen_before}
              onMoveSelect={onCaptionMoveClick}
              className="text-xs italic text-amber-700 dark:text-amber-300/80"
            />
            <InlineFlag
              section="principle_cue"
              flaggedText={move.principle_cue}
              context={{ ...flagCtx, principle_id: move.principle_id || null }}
            />
          </div>
        )}

        {/* Shape pattern — visual tactical/danger language. 2026-06-06
            (fb_eb62358ce3b3): promoted from a small teal sub-badge to
            PRIMARY caption prominence (Mohit: "all shapes -> primary").
            text-sm + readable description matches the main caption weight,
            so a decisive shape (e.g. the In-Between Move / zwischenzug)
            reads as the lesson it is, not a footnote. The teal accent +
            bold name still mark it as a tactical-pattern line. Positional
            shapes with empty descriptions (aligned_pieces, weak_squares)
            still render nothing — auto-silenced — so no noise. */}
        {move.shape_pattern_id && move.shape_pattern_name && (
          <div
            className="leading-relaxed group mt-2 pl-3 border-l-2 border-teal-500/60"
            data-testid="move-shape-pattern"
          >
            <p className="text-sm">
              <span className="font-semibold text-teal-700 dark:text-teal-300">
                {move.shape_pattern_name}
              </span>
              {move.shape_pattern_desc && (
                <span className="text-foreground/90">
                  {" — "}{move.shape_pattern_desc}
                </span>
              )}
            </p>
            <InlineFlag
              section="shape_pattern"
              flaggedText={`${move.shape_pattern_name}${move.shape_pattern_desc ? ` — ${move.shape_pattern_desc}` : ""}`}
              context={{ ...flagCtx, rule_name: move.shape_pattern_id }}
            />
          </div>
        )}

        {/* ─── POSITION COMMENTARY (what the board says) ──────── */}
        {/* Header is "What this position tells us" — NOT "A better plan here".
            The plan/observations come from PLAN_RULES + position_reader,
            which describe position features (pins, back-rank pieces, etc.)
            independent of the move actually played. Labeling them as
            move-specific advice lies to the user. */}
        {/* POSITION COMMENTARY block retired (800-tester feedback:
            "too much theory, longer sentences"). The new V5 caption
            above is the single move-grounded signal we show now. */}
        {false && positionCommentary && (isMistake || move.is_best_move) && (
          <div />
        )}

        {/* ─── OPENING THEORY (if in opening phase) ──────────────
            Tester reported the "Deviated: played dxc4 instead of e6"
            phrasing was confusing — dxc4 is the Queen's Gambit
            Accepted main line, not a deviation. The wording now says
            "Played X — book continues with Y" which is honest whether
            X is a true deviation or a valid alternative line.
            Also bumped contrast from text-gray-500/400 (faded in dark
            mode) to text-foreground/80 + foreground/60 for readability. */}
        {false && openingAnalysis && move.phase === "opening" && move.move_number <= 12 && (
          <div className="bg-primary/5 rounded-lg p-3 border border-primary/30">
            <p className="text-xs text-primary font-semibold mb-1">
              Opening: {openingAnalysis.name}
              <span className="text-primary/60 ml-2">{openingAnalysis.moves_in_theory}/{openingAnalysis.total_theory_moves} theory</span>
            </p>
            {openingAnalysis.deviation && openingAnalysis.deviation.ply <= (move.move_number * 2) && (
              <p className="group text-xs text-foreground/80">
                Played <span className="font-mono text-amber-500">{openingAnalysis.deviation.played}</span>
                {" "}— book continues with <span className="font-mono text-emerald-500">{openingAnalysis.deviation.expected}</span>
                {openingAnalysis.deviation.idea && <span className="text-foreground/60"> — {openingAnalysis.deviation.idea}</span>}
                <InlineFlag
                  section="opening_deviation"
                  flaggedText={`Played ${openingAnalysis.deviation.played} — book continues with ${openingAnalysis.deviation.expected}${openingAnalysis.deviation.idea ? ` — ${openingAnalysis.deviation.idea}` : ""}`}
                  context={flagCtx}
                />
              </p>
            )}
            {openingAnalysis.traps?.map((t, i) => (
              <p key={i} className="group text-xs text-amber-500 mt-1">
                <span className="font-semibold">{t.name}:</span> {t.story || t.explanation}
                <InlineFlag
                  section={`opening_trap_${i}`}
                  flaggedText={`${t.name}: ${t.story || t.explanation}`}
                  context={flagCtx}
                />
              </p>
            ))}
          </div>
        )}

        {/* PATTERN CONNECTION (cross-game) — RETIRED 2026-05-13.
            Per feedback_sub1500_memory_anchors: <1500 players remember
            NAMED principles, geometric shapes, and process habits —
            never games/opponents/move-sequences. "12 of your last 20
            games" reads as empty. The cross-game repetition surfaces
            naturally now through the V5 principle cue + shape pattern
            NAME appearing under the same kind of move across games —
            the player sees "Free Piece" or "Hanging Piece" repeatedly,
            which is the actual memory anchor. */}
        {false && patternContext?.is_recurring && isMistake && (<div />)}

        {/* The "what if I played X? See on board" button lived here and is
            gone. Mohit 2026-10-28: "i dn't want a what if, obvoiulsy
            anybody can see that directly without you having that button".
            It was a click that replayed the move and left the board
            somewhere else, on a card whose move names are already
            clickable. The board now plays the better line itself and draws
            the fork -- see playBestLine in GameDecryptionV5. */}

        {/* "What's your plan now?" block retired (800-tester feedback). */}
        {false && !isUser && move.your_plan_now && (<div />)}

        {/* ─── PLAN (THE TRANSFERABLE LEARNING) ─────────────── */}
        {hasPlan && (
          <div className="space-y-2">
            {/* "What happens" / "Better approach" prose blocks retired
                (800-tester feedback: too much theory, longer sentences).
                The V5 caption above already says what went wrong and
                names the engine's best move when there is one. */}
            
            {/* Candidate Moves with Ideas - CLICKABLE */}
            {!phone && move.plan.candidate_moves?.length > 0 && (
              <div className="bg-blue-500/10 rounded-lg p-3 border border-blue-500/20" data-testid="candidate-moves">
                <p className="text-xs text-blue-400 mb-2 flex items-center gap-1">
                  <Lightbulb className="w-3 h-3" /> Alternative ideas in this position
                </p>
                <div className="space-y-2">
                  {move.plan.candidate_moves.map((candidate, idx) => (
                    <div 
                      key={idx}
                      className={`flex items-start gap-2 p-2 rounded cursor-pointer transition-all hover:scale-[1.01] ${
                        candidate.is_best 
                          ? 'bg-emerald-500/10 border border-emerald-500/20 hover:bg-emerald-100 dark:hover:bg-emerald-500/20' 
                          : 'bg-gray-50 dark:bg-white/5 hover:bg-gray-100 dark:hover:bg-white/10'
                      }`}
                      onClick={() => onShowAlternativeMove(candidate.move)}
                      title={`Click to see ${candidate.move} on the board`}
                    >
                      <button
                        className={`font-mono font-bold text-sm min-w-[50px] px-2 py-1 rounded hover:ring-2 ring-offset-1 ring-offset-zinc-900 ${
                          candidate.is_best 
                            ? 'text-emerald-400 bg-emerald-500/20 hover:ring-emerald-500/50' 
                            : 'text-blue-400 bg-blue-500/20 hover:ring-blue-500/50'
                        }`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onShowAlternativeMove(candidate.move);
                        }}
                      >
                        {candidate.move}
                      </button>
                      <div className="flex-1 text-xs text-gray-500 dark:text-zinc-400">
                        click to see line
                      </div>
                      {candidate.is_best && (
                        <Trophy className="w-4 h-4 text-emerald-400 flex-shrink-0" />
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
            
            {/* "Learning" / transferable-learning block retired
                (800-tester feedback: too much theory, longer sentences).
                Acknowledgment loop also retired with it — re-introduce
                once the voice gets a 800-friendly pass. */}
          </div>
        )}

        {/* CONCEPT APPLIED — RETIRED 2026-05-13.
            concept_applied is an internal TAG ("found_best_move",
            "king_safety_castling", etc.) emitted by recognize_good_move
            in game_decryption_v5_service.py. It was never meant to be
            display text; this block was rendering the raw tag with
            underscores stripped, producing user-visible junk like
            "You demonstrated found best move" (fb_c8310544af99).
            V5 captions are the proper teaching surface for good moves.
            Future authored "You demonstrated X" needs user-written text. */}
        {false && move.concept_applied && !hasPlan && (<div />)}

        {/* ─── FUTURE MOVES (clickable) ───────────────────────── */}
        {move.future_moves?.length > 0 && !hasPlan && (
          <div className="bg-gray-50 dark:bg-white/5 rounded-lg p-3">
            <p className="text-xs text-gray-500 dark:text-zinc-400 mb-2">The line continues:</p>
            <div className="flex flex-wrap gap-1">
              {move.future_moves.slice(0, 4).map((m, i) => (
                <button
                  key={i}
                  onClick={() => onShowFutureMoves(move.future_moves, i)}
                  className="font-mono text-sm bg-gray-100 dark:bg-white/10 hover:bg-emerald-100 dark:hover:bg-emerald-500/20 px-2 py-1 rounded text-gray-900 dark:text-zinc-100 transition-colors"
                  title={`Click to see position after ${m}`}
                >
                  {m}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* ─── WHAT WERE YOU THINKING? (smart dropdown + board play) ── */}
        {phone && isCoachLinePlaying && shown?.steps?.[coachLineStepIndex]?.explanation && (
          <p className="text-note text-foreground" data-testid="phone-line-step">
            <span className="font-mono font-semibold">{shown.steps[coachLineStepIndex].move}</span>{" "}
            {shown.steps[coachLineStepIndex].explanation}
          </p>
        )}
        {phone && (
          <div className="mt-auto pt-1">
            <PhoneMoveBar
              onBack={phone.onBack}
              onNext={phone.onNext}
              onMain={phone.onMain}
              nextLabel={phone.mainLabel}
              lead={Boolean(phone.onMain)}
              onShow={canShow ? showMe : null}
              showing={isCoachLinePlaying}
              onStopShowing={() => onCancelCoachLine?.(move.fen_after)}
            />
          </div>
        )}
        {isMistake && (!phone || hasThought || thoughtInputOpen) && (
          <div className="bg-violet-500/5 rounded-lg p-3 border border-violet-500/20" data-testid="thought-prompt">
            {hasThought ? (
              // Already saved thought
              <div className="space-y-3">
                <div className="flex items-start gap-2">
                  <Eye className="w-4 h-4 text-violet-400 mt-0.5 flex-shrink-0" />
                  <div>
                    <p className="text-xs text-violet-400 mb-1">Your thinking</p>
                    <p className="text-sm text-gray-600 dark:text-zinc-400 italic">"{userThought.text}"</p>
                  </div>
                </div>
              </div>
            ) : thoughtInputOpen ? (
              // Smart dropdown with context-aware options
              <div className="space-y-2">
                <p className="text-xs text-violet-400 flex items-center gap-1">
                  <Eye className="w-3 h-3" /> Why did you play {move.move_san}?
                </p>
                {/* Smart options generated from position context */}
                <div className="space-y-1">
                  {thoughtReasons(move).map((opt, i) => (
                    <button
                      key={i}
                      onClick={() => {
                        onThoughtChange(move.move_number, opt.text, opt.category);
                        onSaveThought(move.move_number, move.fen_before, opt.category, opt.text);
                      }}
                      className={`w-full text-left px-3 py-2 rounded-lg text-sm transition-all ${
                        userThought?.text === opt.text
                          ? "bg-violet-500/20 border border-violet-500/30 text-violet-300"
                          : "bg-gray-50 dark:bg-white/5 hover:bg-violet-500/10 text-gray-700 dark:text-zinc-300 border border-transparent"
                      }`}
                    >
                      {opt.text}
                    </button>
                  ))}
                  {/* Other — show text input */}
                  <button
                    onClick={() => onThoughtChange(move.move_number, "")}
                    className="w-full text-left px-3 py-2 rounded-lg text-sm bg-gray-50 dark:bg-white/5 hover:bg-violet-500/10 text-gray-500 dark:text-zinc-400 border border-transparent"
                  >
                    Other...
                  </button>
                </div>
                {/* Text input shows when "Other" is selected or text is custom */}
                {userThought?.text !== undefined && !thoughtReasons(move).some(o => o.text === userThought?.text) && (
                  <div className="space-y-2 pt-1">
                    <Textarea
                      value={userThought?.text || ""}
                      onChange={(e) => onThoughtChange(move.move_number, e.target.value)}
                      placeholder="What were you thinking..."
                      className="min-h-[50px] text-sm bg-gray-50 dark:bg-white/5 border-gray-200 dark:border-white/10 resize-none"
                    />
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        onClick={() => onSaveThought(move.move_number, move.fen_before)}
                        disabled={savingThought === move.move_number || !userThought?.text?.trim()}
                        className="text-xs bg-violet-600 hover:bg-violet-700"
                      >
                        {savingThought === move.move_number ? <Loader2 className="w-3 h-3 animate-spin mr-1" /> : <Check className="w-3 h-3 mr-1" />}
                        Save
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => onToggleThoughtInput(move.move_number)} className="text-xs text-gray-500 dark:text-zinc-400">
                        Cancel
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              // Collapsed - show button to expand
              <div className="space-y-2">
                <button
                  onClick={() => onToggleThoughtInput(move.move_number)}
                  className="flex items-center gap-2 text-xs text-violet-400 hover:text-violet-300 transition-colors w-full"
                >
                  <Eye className="w-3 h-3" />
                  <span>Why did you play {move.move_san}?</span>
                  <ChevronDown className="w-3 h-3 ml-auto" />
                </button>
              </div>
            )}
          </div>
        )}

        {/* ─── FEEDBACK ──────────────────────────────────────── */}
        {!phone && <div className="flex items-center justify-end pt-2 border-t border-gray-200/50 dark:border-white/10">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onFeedbackClick(move.shape_pattern_id || move.rule_name || null)}
            className="text-xs text-gray-500 dark:text-zinc-400 hover:text-red-400"
            data-testid="btn-not-helpful"
            title="Report an inaccurate narrative"
          >
            <ThumbsDown className="w-3 h-3 mr-1" /> Report
          </Button>
        </div>}
      </CardContent>
    </Card>
    {phone && (
      <div className="flex items-center justify-between gap-4 text-note text-muted-foreground" data-testid="phone-card-links">
        {isMistake && !hasThought && !thoughtInputOpen ? (
          <button type="button" className="min-h-11 text-left" onClick={() => onToggleThoughtInput(move.move_number)}
                  aria-expanded={Boolean(thoughtInputOpen)} data-testid="phone-why-played">
            Why did you play {move.move_san}?
          </button>
        ) : <span />}
        <button type="button" className="min-h-11 shrink-0" data-testid="phone-report"
                onClick={() => onFeedbackClick(move.shape_pattern_id || move.rule_name || null)}>
          Report a problem
        </button>
      </div>
    )}
    </>
  );
};


// ─── CLICKABLE MOVES COMPONENT ──────────────────────────────────────

const ClickableMoves = ({ text, moves, onMoveClick }) => {
  if (!moves?.length || !text) {
    return <p className="text-gray-900 dark:text-zinc-100 text-sm">{text}</p>;
  }
  
  // Parse text and make moves clickable
  const movePattern = /\b([KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]*|(?:O-O-O|O-O)[+#]*)(?!\w)/g;
  const parts = [];
  let lastIndex = 0;
  let moveIndex = 0;
  let match;
  
  while ((match = movePattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push({ type: 'text', content: text.slice(lastIndex, match.index) });
    }
    
    const moveSan = match[0];
    const foundIndex = moves.findIndex((m, i) => 
      i >= moveIndex && m.replace(/[+#]/g, '') === moveSan.replace(/[+#]/g, '')
    );
    
    if (foundIndex !== -1) {
      parts.push({ type: 'move', content: moveSan, moveIndex: foundIndex });
      moveIndex = foundIndex + 1;
    } else {
      parts.push({ type: 'move-inactive', content: moveSan });
    }
    
    lastIndex = match.index + match[0].length;
  }
  
  if (lastIndex < text.length) {
    parts.push({ type: 'text', content: text.slice(lastIndex) });
  }
  
  return (
    <p className="text-gray-900 dark:text-zinc-100 text-sm">
      {parts.map((part, i) => {
        if (part.type === 'move') {
          return (
            <button
              key={i}
              onClick={() => onMoveClick(moves, part.moveIndex)}
              className="font-mono font-bold text-amber-400 hover:text-amber-300 hover:underline cursor-pointer transition-colors"
              title={`Click to see this on the board`}
            >
              {part.content}
            </button>
          );
        }
        if (part.type === 'move-inactive') {
          return <span key={i} className="font-mono font-semibold text-gray-600 dark:text-zinc-400">{part.content}</span>;
        }
        return <span key={i}>{part.content}</span>;
      })}
    </p>
  );
};


// ─── FEEDBACK PANEL ─────────────────────────────────────────────────
// Inline expand-on-click form. Shows which rule is being flagged so the
// admin queue knows whether the complaint is about the primary caption or
// the secondary shape-pattern narrative. No modal — sits inline below
// the coaching card. Per [[no-parallel-surfaces]]: posts to the same
// /feedback/flag endpoint used by InlineFlag; writes to move_feedback.

const FeedbackPanel = ({ move, ruleName, feedbackText, setFeedbackText, onSubmit, onCancel, submitting }) => (
  <Card className="bg-red-50 dark:bg-red-950/40 border-red-200 dark:border-red-500/30" data-testid="feedback-panel">
    <CardContent className="p-4 space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm font-medium text-gray-900 dark:text-zinc-100">What is wrong with this explanation?</p>
          {ruleName && (
            <p className="text-meta text-gray-500 dark:text-zinc-400 mt-0.5">
              Flagging: <span className="font-mono text-red-500">{ruleName}</span>
            </p>
          )}
        </div>
        <Button variant="ghost" size="icon" onClick={onCancel} className="h-6 w-6">
          <X className="w-4 h-4" />
        </Button>
      </div>
      {move?.narrative && (
        <div className="bg-white dark:bg-card rounded border border-red-100 dark:border-red-500/20 px-3 py-2">
          <p className="text-meta text-gray-400 mb-0.5">Narrative shown</p>
          <p className="text-xs text-gray-700 dark:text-zinc-300 leading-relaxed">{move.narrative}</p>
        </div>
      )}
      <Textarea
        value={feedbackText}
        onChange={(e) => setFeedbackText(e.target.value)}
        placeholder="What's wrong? e.g., 'Queen moved to a2, not to the diagonal — Open Long Line doesn't apply here.'"
        className="min-h-[80px] bg-white dark:bg-card border-red-200 dark:border-red-500/30 text-gray-900 dark:text-zinc-100"
        data-testid="feedback-textarea"
        autoFocus
      />
      <div className="flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onCancel}>Cancel</Button>
        <Button size="sm" onClick={onSubmit} disabled={!feedbackText.trim() || submitting} data-testid="submit-feedback-btn">
          {submitting ? <Loader2 className="w-4 h-4 animate-spin mr-1" /> : <Send className="w-4 h-4 mr-1" />} Submit report
        </Button>
      </div>
    </CardContent>
  </Card>
);


// ─── MOVE LIST V5 ───────────────────────────────────────────────────

// `follow`: it keeps the move on the board in view, and has room to be tall.
const MoveListV5 = ({ decryptionData, currentMoveIndex, onMoveClick, follow = false }) => {
  const listRef = useRef(null);
  useEffect(() => {
    if (!follow) return;
    const list = listRef.current?.querySelector("[data-radix-scroll-area-viewport]");
    const row = list?.querySelector("[aria-current]")?.parentElement;
    // Moves the list alone. scrollIntoView would move the page too.
    if (list) list.scrollTop = row
      ? list.scrollTop + row.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 2
      : 0;
  }, [follow, currentMoveIndex]);

  if (!decryptionData?.length) return null;
  
  const pairs = [];
  for (let i = 0; i < decryptionData.length; i += 2) {
    pairs.push({
      num: decryptionData[i].move_number,
      w: decryptionData[i],
      b: decryptionData[i + 1] || null,
      wi: i,
      bi: i + 1
    });
  }
  
  const moveClass = (m, idx) => {
    if (currentMoveIndex === idx) return 'bg-emerald-500/30 text-gray-900 dark:text-zinc-100 ring-1 ring-emerald-500/50';
    
    // The card's own badge grade, so list and card never disagree.
    const tier = moveListTier(m);
    if (tier === 'blunder') return 'text-red-400 bg-red-500/10 hover:bg-red-500/20';
    if (tier === 'mistake') return 'text-red-400 hover:bg-red-500/10';
    if (tier === 'inaccuracy') return 'text-orange-400 hover:bg-orange-500/10';
    if (tier === 'best') return 'text-emerald-400 hover:bg-emerald-500/10';
    if (!m.is_user_move) return 'text-gray-500 dark:text-zinc-400 hover:bg-gray-100 dark:hover:bg-white/10';
    return 'text-gray-600 dark:text-zinc-400 hover:bg-gray-100 dark:hover:bg-white/10';
  };
  
  const indicator = (m) => {
    const tier = moveListTier(m);
    if (tier === 'blunder') return <span className="text-red-400 ml-0.5">??</span>;
    if (tier === 'mistake') return <span className="text-red-400 ml-0.5">?</span>;
    if (tier === 'inaccuracy') return <span className="text-orange-400 ml-0.5">?!</span>;
    if (tier === 'best') return <span className="text-emerald-400 ml-0.5">!</span>;
    return null;
  };

  return (
    <ScrollArea ref={listRef} className={`${follow ? "h-[300px]" : "h-[180px]"} rounded-lg border border-gray-200 dark:border-white/10 bg-gray-50 dark:bg-white/5`}>
      <div className="p-2 space-y-1">
        {pairs.map(p => (
          <div key={p.num} className="flex items-center gap-1 text-sm">
            <span className="w-8 text-gray-500 dark:text-zinc-400 text-right shrink-0">{p.num}.</span>
            <button 
              onClick={() => onMoveClick(p.wi)}
              aria-current={currentMoveIndex === p.wi || undefined}
              className={`px-2 py-0.5 rounded font-mono transition-colors ${moveClass(p.w, p.wi)}`}
            >
              {p.w.move_san}{indicator(p.w)}
            </button>
            {p.b && (
              <button 
                onClick={() => onMoveClick(p.bi)}
                aria-current={currentMoveIndex === p.bi || undefined}
                className={`px-2 py-0.5 rounded font-mono transition-colors ${moveClass(p.b, p.bi)}`}
              >
                {p.b.move_san}{indicator(p.b)}
              </button>
            )}
          </div>
        ))}
      </div>
    </ScrollArea>
  );
};


// ─── HELPER ─────────────────────────────────────────────────────────

const getLastMoveSquares = (move) => {
  if (!move?.fen_before || !move?.move_san) return null;
  try {
    const c = new Chess(move.fen_before);
    const p = c.move(move.move_san);
    return p ? [p.from, p.to] : null;
  } catch { 
    return null; 
  }
};


export default GameDecryptionV5;
