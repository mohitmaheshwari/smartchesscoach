/**
 * V5CoachingCard.jsx - Shared Coaching Component
 * 
 * This is the SINGLE source of truth for V5 coaching UI.
 * Used by BOTH:
 * - Lab (Game Decryption) - analyzing past games
 * - Play with Coach - live coaching during play
 * 
 * Features:
 * - Fun language (Horsey, Naughty Knight, Slicey Boi)
 * - Specific consequences (not generic)
 * - Clickable candidate moves from Stockfish
 * - Transferable learning / Golden Rules
 * - "I understand" button
 * 
 * This ensures: Improve one place → Both pages look better!
 */

import { useState, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  AlertTriangle,
  CheckCircle2,
  Lightbulb,
  GraduationCap,
  Trophy,
  Zap,
  Target,
  ArrowRight,
  Check,
  Swords,
  Eye,
  HelpCircle,
  BookOpen,
  ChevronDown,
  ClipboardCheck
} from "lucide-react";
import { InlineFlag } from "@/components/shared/FlagMoveDialog";
import ClickableMoves from "@/components/shared/ClickableMove";

// Severity colors and labels — text only, no cryptic icons.
// Tester reported only "good" / "mistake" labels surfacing despite
// the engine producing all 6 levels. The "great" key here previously
// only matched callers using "great"; "excellent" from stockfish
// classification fell through to default. Both keys now map; same
// for "best" from the puzzle evaluator.
// Both halves of each pair are written out, because Tailwind only ships a
// class it can SEE: `text-${color}-400` is built at runtime and exists in the
// stylesheet only while some other file happens to use the same class.
const SEVERITY_CONFIG = {
  brilliant: { color: "cyan", label: "Brilliant",
    text: "text-cyan-600 dark:text-cyan-400", border: "border-cyan-500/30" },
  best: { color: "emerald", label: "Best",
    text: "text-emerald-700 dark:text-emerald-300", border: "border-emerald-500/30" },
  excellent: { color: "emerald", label: "Excellent",
    text: "text-emerald-700 dark:text-emerald-300", border: "border-emerald-500/30" },
  great: { color: "emerald", label: "Excellent",  // legacy alias
    text: "text-emerald-700 dark:text-emerald-300", border: "border-emerald-500/30" },
  good: { color: "green", label: "Good move",
    text: "text-green-700 dark:text-green-400", border: "border-green-500/30" },
  book: { color: "blue", label: "Theory",
    text: "text-blue-700 dark:text-blue-300", border: "border-blue-500/30" },
  context: { color: "zinc", label: "Opponent's move",
    text: "text-muted-foreground", border: "border-border" },
  inaccuracy: { color: "yellow", label: "Inaccuracy",
    text: "text-yellow-700 dark:text-yellow-300", border: "border-yellow-500/30" },
  mistake: { color: "orange", label: "Mistake",
    text: "text-orange-700 dark:text-orange-300", border: "border-orange-500/30" },
  blunder: { color: "red", label: "Blunder",
    text: "text-red-700 dark:text-red-300", border: "border-red-500/30" }
};

// Move type colors for candidate moves
const MOVE_TYPE_COLORS = {
  counter_attack: "text-orange-700 dark:text-orange-300 border-orange-500/30",
  prophylactic: "text-purple-700 dark:text-purple-300 border-purple-500/30",
  development: "text-blue-700 dark:text-blue-300 border-blue-500/30",
  central: "text-yellow-700 dark:text-yellow-300 border-yellow-500/30",
  tactical: "text-red-700 dark:text-red-300 border-red-500/30",
  king_safety: "text-emerald-700 dark:text-emerald-300 border-emerald-500/30",
  positional: "text-cyan-700 dark:text-cyan-300 border-cyan-500/30",
  engine_choice: "text-muted-foreground border-border"
};

/**
 * Main V5 Coaching Card Component
 */
const V5CoachingCard = ({
  coaching,                    // V5Coaching object from backend
  moveSan,                     // The move in SAN notation
  moveNumber,                  // Move number for display
  onShowAlternativeMove,       // Callback to show a move on the board
  onAcknowledge,               // Callback when user clicks "I understand"
  isAcknowledged = false,      // Whether concept is already acknowledged
  showAcknowledgeButton = true, // Whether to show "I understand" button
  compact = false,             // Compact mode for live coaching
  gameId = null,               // Game ID for feedback
  sessionId = null,            // Session ID for feedback (coach mode)
  source = "lab",              // "lab" or "coach" for feedback source
  fen = null,                  // Current FEN for clickable moves
  onShowArrow = null,          // Callback to show arrow on board
}) => {
  const [acknowledging, setAcknowledging] = useState(false);
  const [showHint, setShowHint] = useState(false);
  const [showFullExplanation, setShowFullExplanation] = useState(false);

  // Reset Socratic state when coaching changes (new move)
  useEffect(() => {
    setShowHint(false);
    setShowFullExplanation(false);
  }, [coaching?.socratic_question]);

  if (!coaching) return null;

  // Coach is deliberately silent (policy layer decided this move isn't worth
  // interrupting the student for — see backend/services/coaching_policy.py).
  if (coaching.suppress || coaching.severity === "silent") return null;

  const severity = coaching.severity || "context";
  const config = SEVERITY_CONFIG[severity] || SEVERITY_CONFIG.context;

  const isGoodMove = ["brilliant", "great", "good", "book"].includes(severity);
  const isMistake = ["inaccuracy", "mistake", "blunder"].includes(severity);
  const isOpponentMove = severity === "context";
  
  // Shared flag context for all inline flags
  const flagCtx = {
    source,
    gameId,
    sessionId,
    moveNumber,
    fen: coaching.fen_before || "",
    moveSan,
    side: isOpponentMove ? "opponent" : "user",
    severity,
    cpLoss: coaching.cp_loss,
    bestMove: coaching.best_move,
    evalBefore: coaching.eval_before,
    evalAfter: coaching.eval_after,
    phase: coaching.phase,
    component: "V5CoachingCard",
    goal: coaching.goal,
    consequence: coaching.consequence,
    betterApproach: coaching.better_approach,
    yourPlanNow: coaching.your_plan_now,
  };
  
  // Handle acknowledge click
  const handleAcknowledge = async () => {
    if (!onAcknowledge || !coaching.concept_id) return;
    setAcknowledging(true);
    try {
      await onAcknowledge(coaching.concept_id);
    } finally {
      setAcknowledging(false);
    }
  };
  
  return (
    <div
      className={`rounded-xl border-2 ${
        isMistake ? 'bg-red-500/10 border-red-500/40' :
        isGoodMove ? 'bg-card border-emerald-300/40' :
        'bg-card border-border'
      }`}
      data-testid="v5-coaching-card"
    >
      {/* Header - Clear indication this is about YOUR move */}
      <div className={`px-4 py-3 border-b ${
        isGoodMove ? 'border-emerald-500/20' :
        isMistake ? 'border-red-500/20' :
        'border-border'
      }`}>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground uppercase tracking-wide">Your move</span>
            <span className="font-mono font-bold text-lg text-foreground">
              {moveSan}
            </span>
            {/* EVERY-MOVE-TEACHES: demote good/routine moves to a quiet dot so
                the teaching line leads, not the verdict. Mistakes keep the full
                label — a student must clearly see a mistake was made. */}
            {isMistake ? (
              <Badge
                variant="outline"
                className={`${config.text} ${config.border}`}
              >
                {config.label}
              </Badge>
            ) : (
              <span
                className={`${config.text} text-[10px] leading-none`}
                title={config.label}
                aria-label={config.label}
              >
                ●
              </span>
            )}
          </div>
          {coaching.best_move && coaching.best_move !== moveSan && !coaching.hide_best_move && (
            <span className="text-xs text-muted-foreground">
              Best: <span className="text-emerald-700 dark:text-emerald-300 font-mono">{coaching.best_move}</span>
            </span>
          )}
        </div>
      </div>
      
      {/* Content */}
      <div className="p-4 space-y-4">
        {/* Main Narrative */}
        {/* The coach's own words, in the page's reading colour whatever the
            verdict was. They used to be dark green for a good move, which on
            the dark theme is green on near-black; and the verdict is already
            said by the dot and the border beside them. */}
        <div className="text-sm group text-foreground">
          {fen && onShowArrow ? (
            <ClickableMoves text={coaching.narrative} fen={fen} onShowArrow={onShowArrow} className="inline" />
          ) : (
            <span className="inline">{coaching.narrative}</span>
          )}
          <InlineFlag section="narrative" flaggedText={coaching.narrative} context={flagCtx} />
        </div>
        
        {/* Opponent Move: Your Plan Now */}
        {isOpponentMove && coaching.your_plan_now && (
          <div className="bg-blue-500/10 rounded-lg p-3 border border-blue-500/20 group">
            <p className="text-xs text-blue-700 dark:text-blue-300 mb-1 flex items-center gap-1">
              <Target className="w-3 h-3" /> Your plan now
            </p>
            <p className="text-foreground text-sm inline">{coaching.your_plan_now}</p>
            <InlineFlag section="your_plan_now" flaggedText={coaching.your_plan_now} context={flagCtx} />
          </div>
        )}
        
        {/* Socratic Coaching — Fundamentals mode (Play with Coach only) */}
        {isMistake && coaching.socratic_question && (
          <SocraticCoachingSection
            question={coaching.socratic_question}
            hint={coaching.socratic_hint}
            plan={coaching.focus_plan}
            openingIdea={coaching.opening_idea}
            fundamentalLabel={coaching.fundamental_label}
            showHint={showHint}
            setShowHint={setShowHint}
            showFullExplanation={showFullExplanation}
            setShowFullExplanation={setShowFullExplanation}
          />
        )}

        {/* Why the best move is better — clickable moves */}
        {isMistake && coaching.why_best_is_better && (
          <div className="group rounded-lg bg-amber-500/10 border border-amber-500/30 p-3">
            <p className="text-[10px] uppercase tracking-widest font-bold text-amber-700 dark:text-amber-300 mb-1">
              Why {coaching.best_move} is better
              <InlineFlag
                section="why_best_is_better"
                flaggedText={coaching.why_best_is_better}
                context={flagCtx}
              />
            </p>
            {fen && onShowArrow ? (
              <ClickableMoves
                text={coaching.why_best_is_better}
                fen={coaching.fen_before || fen}
                onShowArrow={onShowArrow}
                className="text-sm text-foreground leading-snug block"
              />
            ) : (
              <p className="text-sm text-foreground leading-snug">
                {coaching.why_best_is_better}
              </p>
            )}
          </div>
        )}

        {/* Mistake Details — hidden when Socratic mode is active unless user clicks reveal */}
        {isMistake && (!coaching.socratic_question || showFullExplanation) && (
          <>
            {/* Problem */}
            {coaching.current_problem && (
              <div className="bg-red-500/10 rounded-lg p-3 border border-red-500/30 group">
                <p className="text-xs text-red-700 dark:text-red-300 mb-1">The problem</p>
                <p className="text-foreground text-sm inline">{coaching.current_problem}</p>
                <InlineFlag section="current_problem" flaggedText={coaching.current_problem} context={flagCtx} />
              </div>
            )}
            
            {/* Consequence */}
            {coaching.consequence && (
              <div className="bg-orange-500/10 rounded-lg p-3 border border-orange-500/30">
                <p className="text-xs text-orange-700 dark:text-orange-300 mb-1 flex items-center gap-1">
                  <ArrowRight className="w-3 h-3" /> What happens next
                </p>
                <p className="text-foreground text-sm">{coaching.consequence}</p>
              </div>
            )}
            
            {/* Better Approach */}
            {coaching.better_approach && (
              <div className="bg-emerald-500/10 rounded-lg p-3 border border-emerald-500/30">
                <p className="text-xs text-emerald-700 dark:text-emerald-300 mb-1">Better approach</p>
                <p className="text-foreground text-sm">{coaching.better_approach}</p>
              </div>
            )}
            
            {/* Candidate Moves - Clickable! */}
            {coaching.candidate_moves?.length > 0 && (
              <CandidateMovesSection 
                candidates={coaching.candidate_moves}
                onShowMove={onShowAlternativeMove}
                flagCtx={flagCtx}
              />
            )}
            
            {/* Transferable Learning */}
            {coaching.transferable_learning && (
              <TransferableLearningSection
                learning={coaching.transferable_learning}
                conceptId={coaching.concept_id}
                isAcknowledged={isAcknowledged}
                onAcknowledge={handleAcknowledge}
                acknowledging={acknowledging}
                showButton={showAcknowledgeButton && !isAcknowledged}
                flagCtx={flagCtx}
              />
            )}
            
            {/* Pattern Memory — "You've missed this 3 times" */}
            {coaching.pattern_memory && (
              <div
                className="bg-amber-500/10 rounded-lg p-3 border border-amber-500/30 group"
                data-testid="pattern-memory-note"
              >
                <p className="text-xs text-amber-700 dark:text-amber-300 font-medium flex items-center gap-1.5">
                  <svg className="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-2.5L13.732 4c-.77-.833-1.964-.833-2.732 0L4.082 16.5c-.77.833.192 2.5 1.732 2.5z" />
                  </svg>
                  <span className="inline">{coaching.pattern_memory}</span>
                  <InlineFlag section="pattern_memory" flaggedText={coaching.pattern_memory} context={flagCtx} />
                </p>
              </div>
            )}
            
            {/* Theory Applied — "You played the book move" */}
            {coaching.theory_applied && (
              <div
                className="bg-emerald-500/10 rounded-lg p-3 border border-emerald-500/30 group"
                data-testid="theory-applied-note"
              >
                <p className="text-xs text-emerald-700 dark:text-emerald-300 font-medium flex items-center gap-1.5">
                  <svg className="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                  </svg>
                  <span className="inline">{coaching.theory_applied}</span>
                  <InlineFlag section="theory_applied" flaggedText={coaching.theory_applied} context={flagCtx} />
                </p>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};


/**
 * Socratic Coaching Section — Fundamentals-first teaching
 * Shows question → hint → plan instead of revealing the answer
 */
const SocraticCoachingSection = ({
  question,
  hint,
  plan,
  openingIdea,
  fundamentalLabel,
  showHint,
  setShowHint,
  showFullExplanation,
  setShowFullExplanation,
}) => {
  return (
    <div className="space-y-3">
      {/* Fundamental badge */}
      {fundamentalLabel && (
        <div className="flex items-center gap-2">
          <Badge variant="outline" className="text-purple-700 dark:text-purple-300 border-purple-500/30 bg-purple-500/10">
            <ClipboardCheck className="w-3 h-3 mr-1" />
            {fundamentalLabel}
          </Badge>
        </div>
      )}

      {/* Question card */}
      <div className="bg-purple-500/10 rounded-lg p-3 border border-purple-500/30">
        <p className="text-xs text-purple-700 dark:text-purple-300 mb-1 flex items-center gap-1">
          <HelpCircle className="w-3 h-3" /> Think about this
        </p>
        <p className="text-sm text-foreground font-medium">{question}</p>
      </div>

      {/* Hint toggle */}
      {hint && (
        <div>
          <button
            onClick={() => setShowHint(!showHint)}
            className="flex items-center gap-1.5 text-xs text-amber-700 dark:text-amber-300 hover:text-amber-800 dark:hover:text-amber-200 transition-colors"
          >
            <Lightbulb className="w-3 h-3" />
            {showHint ? "Hide hint" : "Show hint"}
            <ChevronDown className={`w-3 h-3 transition-transform ${showHint ? "rotate-180" : ""}`} />
          </button>
          {showHint && (
            <div className="mt-2 bg-amber-500/10 rounded-lg p-3 border border-amber-500/30">
              <p className="text-sm text-foreground">{hint}</p>
            </div>
          )}
        </div>
      )}

      {/* Plan card */}
      {plan && (
        <div className="bg-blue-500/10 rounded-lg p-3 border border-blue-500/30">
          <p className="text-xs text-blue-700 dark:text-blue-300 mb-1 flex items-center gap-1">
            <Target className="w-3 h-3" /> Your focus
          </p>
          <p className="text-sm text-foreground">{plan}</p>
        </div>
      )}

      {/* Opening idea */}
      {openingIdea && (
        <div className="bg-emerald-500/10 rounded-lg p-3 border border-emerald-500/30">
          <p className="text-xs text-emerald-700 dark:text-emerald-300 mb-1 flex items-center gap-1">
            <BookOpen className="w-3 h-3" /> Opening idea
          </p>
          <p className="text-sm text-foreground">{openingIdea}</p>
        </div>
      )}

      {/* Reveal full explanation */}
      {!showFullExplanation && (
        <button
          onClick={() => setShowFullExplanation(true)}
          className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors pt-1"
        >
          <ArrowRight className="w-3 h-3" />
          Show full explanation
        </button>
      )}
    </div>
  );
};


/**
 * Candidate Moves Section - Shows Stockfish alternatives with clickable moves
 */
const CandidateMovesSection = ({ candidates, onShowMove, flagCtx }) => {
  if (!candidates?.length) return null;
  
  return (
    <div 
      className="bg-blue-500/10 rounded-lg p-3 border border-blue-500/20"
      data-testid="candidate-moves-section"
    >
      <p className="text-xs text-blue-700 dark:text-blue-300 mb-2 flex items-center gap-1">
        <Lightbulb className="w-3 h-3" /> Alternative ideas in this position
      </p>
      <div className="space-y-2">
        {candidates.map((candidate, idx) => (
          <div 
            key={idx}
            className={`flex items-start gap-2 p-2 rounded cursor-pointer transition-all hover:scale-[1.01] group ${
              candidate.is_best 
                ? 'bg-emerald-500/10 border border-emerald-500/30 hover:bg-emerald-500/20' 
                : 'bg-muted/50 hover:bg-muted'
            }`}
            onClick={() => onShowMove?.(candidate.move)}
            title={`Click to see ${candidate.move} on the board`}
          >
            <button
              className={`font-mono font-bold text-sm min-w-[50px] px-2 py-1 rounded hover:ring-2 ring-offset-1 ring-offset-background ${
                candidate.is_best 
                  ? 'text-emerald-700 dark:text-emerald-300 bg-emerald-500/20 hover:ring-emerald-500/50' 
                  : 'text-blue-400 bg-blue-500/20 hover:ring-blue-500/50'
              }`}
              onClick={(e) => {
                e.stopPropagation();
                onShowMove?.(candidate.move);
              }}
            >
              {candidate.move}
            </button>
            <div className="flex-1">
              <span className="text-sm text-foreground inline">{candidate.idea}</span>
              {flagCtx && <InlineFlag section={`candidate_${candidate.move}`} flaggedText={`${candidate.move}: ${candidate.idea}`} context={flagCtx} />}
              {candidate.type && (
                <Badge 
                  variant="outline" 
                  className={`mt-1 text-xs ${MOVE_TYPE_COLORS[candidate.type] || MOVE_TYPE_COLORS.engine_choice}`}
                >
                  {candidate.type?.replace('_', ' ')}
                </Badge>
              )}
            </div>
            {candidate.is_best && (
              <Trophy className="w-4 h-4 text-emerald-700 dark:text-emerald-300 flex-shrink-0" />
            )}
          </div>
        ))}
      </div>
    </div>
  );
};


/**
 * Transferable Learning Section - Golden rules with "I understand" button
 */
const TransferableLearningSection = ({
  learning,
  conceptId,
  isAcknowledged,
  onAcknowledge,
  acknowledging,
  showButton,
  flagCtx
}) => {
  return (
    <div 
      className="bg-amber-500/10 rounded-lg p-4 border border-amber-500/30 group"
      data-testid="transferable-learning-section"
    >
      <div className="flex items-center gap-2 mb-1">
        <GraduationCap className="w-4 h-4 text-amber-700 dark:text-amber-400" />
        <p className="text-xs font-semibold text-amber-700 dark:text-amber-300">Golden Rule</p>
      </div>
      <span className="text-foreground text-sm font-medium inline">{learning}</span>
      {flagCtx && <InlineFlag section="transferable_learning" flaggedText={learning} context={flagCtx} />}
      <div className="mt-3">
      {showButton && conceptId && (
        <Button
          size="sm"
          variant="outline"
          className="w-full border-amber-500/30 text-amber-700 dark:text-amber-300 hover:bg-amber-500/10"
          onClick={onAcknowledge}
          disabled={acknowledging}
        >
          {acknowledging ? (
            <>Processing...</>
          ) : (
            <>
              <Check className="w-4 h-4 mr-2" />
              I understand
            </>
          )}
        </Button>
      )}
      
      {isAcknowledged && (
        <div className="flex items-center gap-2 text-emerald-700 dark:text-emerald-300 text-xs mt-2">
          <CheckCircle2 className="w-4 h-4" />
          You've learned this concept!
        </div>
      )}
      </div>
    </div>
  );
};


/**
 * Compact V5 Coaching Card - For live coaching with less space
 */
export const V5CoachingCardCompact = ({
  coaching,
  moveSan,
  onShowAlternativeMove,
  onAcknowledge
}) => {
  if (!coaching) return null;
  if (coaching.suppress || coaching.severity === "silent") return null;

  const severity = coaching.severity || "context";
  const config = SEVERITY_CONFIG[severity] || SEVERITY_CONFIG.context;
  const isMistake = ["inaccuracy", "mistake", "blunder"].includes(severity);
  
  return (
    <div className="bg-card/80 rounded-lg p-3 border border-border">
      {/* Header with move and severity */}
      <div className="flex items-center gap-2 mb-2">
        <span className="font-mono font-bold text-foreground">{moveSan}</span>
        <Badge variant="outline" className={`${config.text} text-xs`}>
          {config.label}
        </Badge>
      </div>
      
      {/* Narrative */}
      <p className="text-sm text-muted-foreground mb-2">{coaching.narrative}</p>
      
      {/* Quick consequence for mistakes */}
      {isMistake && coaching.consequence && (
        <p className="text-xs text-orange-700 dark:text-orange-300 mb-2">
          {coaching.consequence}
        </p>
      )}
      
      {/* Best alternative */}
      {isMistake && coaching.candidate_moves?.[0] && (
        <button
          className="text-xs text-blue-700 dark:text-blue-300 hover:text-blue-800 dark:hover:text-blue-200 flex items-center gap-1"
          onClick={() => onShowAlternativeMove?.(coaching.candidate_moves[0].move)}
        >
          <Lightbulb className="w-3 h-3" />
          Better: {coaching.candidate_moves[0].move} - {coaching.candidate_moves[0].idea}
        </button>
      )}
      
      {/* Your plan for opponent moves */}
      {severity === "context" && coaching.your_plan_now && (
        <p className="text-xs text-blue-700 dark:text-blue-300 mt-2">
          <Target className="w-3 h-3 inline mr-1" />
          {coaching.your_plan_now}
        </p>
      )}
    </div>
  );
};


export default V5CoachingCard;
