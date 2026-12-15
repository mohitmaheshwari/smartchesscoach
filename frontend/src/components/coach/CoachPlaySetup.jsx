/**
 * CoachPlaySetup — Pre-game setup screen for Play with Coach
 *
 * Shows: color selector, practice mode indicator, past games memory,
 * opening suggestions, and start button.
 */

import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { motion } from "framer-motion";
import { scaleIn, staggerContainer, staggerItem } from "@/lib/motion";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import Layout from "@/components/Layout";
import CurriculumStateStrip from "@/components/curriculum/CurriculumStateStrip";
import { PreGameStreakPopup } from "@/components/streak";
import { API } from "@/App";
import { isOpeningPractice, OPENING_PRACTICE_LEDE } from "@/lib/openingPractice";
import { readCoachAccess } from "@/lib/coachPlayAccess";
import UnifiedCoachPlaySetup from "@/components/coach/UnifiedCoachPlaySetup";
import {
  ArrowLeft,
  Swords,
  Brain,
  Loader2,
  History,
  Target,
  Play,
  Navigation,
  GraduationCap,
  Sparkles,
} from "lucide-react";

/** Opened from a My Coach step (?from=my-coach). */
const fromMyCoach = () => typeof window !== "undefined"
  && new URLSearchParams(window.location.search).get("from") === "my-coach";


/* ── Opening Suggestions sub-component ── */
const OpeningSuggestions = ({ selectedColor, selectedOpening, onSelectOpening }) => {
  const [data, setData] = useState(null);
  useEffect(() => {
    fetch(`${API}/coach/play/opening-suggestions`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setData(d))
      .catch(() => {});
  }, []);

  if (!data || data.total_games === 0) return null;

  const statusCopy = {
    strong: "Feels familiar",
    learning: "Worth another look",
    weak: "Let’s make this clearer",
    new: "Try something new",
  };

  // Show openings for the selected color
  const colorOpenings = selectedColor === "white" ? data.white : data.black;
  if (!colorOpenings?.length) return null;

  // Find best opening
  const best = colorOpenings.reduce((a, b) =>
    (b.win_rate > a.win_rate && b.games >= 3) ? b : a, colorOpenings[0]
  );

  return (
    <motion.div
      variants={scaleIn}
      initial="initial"
      animate="animate"
      className="space-y-4 cg-panel !p-5"
      data-testid="opening-suggestions"
    >
      <div className="flex items-center justify-between">
        <div>
          <p className="cg-eyebrow !mb-1">Choose today’s first conversation</p>
          <p className="font-serif text-xl text-foreground">Which opening shall we explore?</p>
        </div>
        {selectedOpening && (
          <button
            onClick={() => onSelectOpening(null)}
            className="text-[10px] text-muted-foreground hover:text-foreground"
          >
            Clear
          </button>
        )}
      </div>

      <div className="space-y-1">
        {colorOpenings.slice(0, 5).map((o, i) => {
          const isSelected = selectedOpening === o.name;
          const isBest = o.name === best.name && best.games >= 3;
          return (
            <button
              key={i}
              onClick={() => onSelectOpening(isSelected ? null : o.name)}
              className={`w-full flex items-center justify-between text-sm p-3 rounded-xl border transition-all ${
                isSelected
                  ? "border-primary bg-primary/10 ring-1 ring-primary/30"
                  : "border-border hover:border-primary/30 hover:bg-muted/50"
              }`}
            >
              <div className="flex items-center gap-1.5">
                {isBest && <span className="text-amber-500 text-xs" aria-label="Coach's pick">★</span>}
                <span className={`font-medium truncate max-w-[160px] ${isSelected ? "text-primary" : "text-foreground"}`}>
                  {o.name}
                </span>
              </div>
              <span className="text-xs text-muted-foreground">{statusCopy[o.status] || "Explore this"}</span>
            </button>
          );
        })}
      </div>

      {best.games >= 3 && !selectedOpening && (
        <p className="text-xs text-muted-foreground">
          I’d begin with <span className="font-medium text-foreground">{best.name}</span>. It connects naturally to games you already play.
        </p>
      )}
    </motion.div>
  );
};

/* ── Main Pre-Game Setup ── */
const CoachPlaySetup = ({
  user,
  loading,
  practiceMode,
  practicePosition,
  selectedColor,
  setSelectedColor,
  selectedOpening,
  setSelectedOpening,
  guidedMode,
  setGuidedMode,
  gameMode,
  setGameMode,
  evidenceMode,
  setEvidenceMode,
  pastGamesHistory,
  playerIdentityData,
  practiceSuggestion,
  onStartObjectivePractice,
  startGame,
  showPreGameStreakPopup,
  setShowPreGameStreakPopup,
  actuallyStartGame,
  unifiedExperience = false,
  experienceLoading = false,
  experienceConfig = null,
  upgradeInfo = null,
  timeControl = "15+10",
  onUnifiedModeSelected,
  onPlayVsHuman,
  onLearnOpening,
}) => {
  const navigate = useNavigate();
  const openingPractice = practiceMode && isOpeningPractice(practicePosition);

  if (experienceLoading && !experienceConfig) {
    return (
      <Layout user={user}>
        <div
          className="flex min-h-[55vh] items-center justify-center gap-3 text-sm text-muted-foreground"
          data-testid="coach-play-experience-loading"
        >
          <Loader2 className="h-4 w-4 animate-spin" />
          Preparing your game…
        </div>
      </Layout>
    );
  }

  if (unifiedExperience) {
    return (
      <UnifiedCoachPlaySetup
        user={user}
        loading={loading}
        experienceLoading={experienceLoading}
        experienceConfig={experienceConfig}
        upgradeInfo={upgradeInfo}
        practiceMode={practiceMode}
        practicePosition={practicePosition}
        selectedColor={selectedColor}
        setSelectedColor={setSelectedColor}
        selectedOpening={selectedOpening}
        setSelectedOpening={setSelectedOpening}
        gameMode={gameMode}
        setGameMode={setGameMode}
        timeControl={timeControl}
        startGame={startGame}
        onModeSelected={onUnifiedModeSelected}
        onPlayVsHuman={onPlayVsHuman}
        onLearnOpening={onLearnOpening}
      />
    );
  }

  // Same rule as the unified screen: follow the backend's two answers. The
  // start button used to do nothing at all once today's coached game was used.
  const {
    coachAllowed, playAllowed, coachGatedButPlayable, upgradeHref, gatedMessage,
  } = readCoachAccess({ experienceConfig, upgradeInfo, gameMode });
  const coachBlocked = gameMode === "coach" && !coachAllowed;
  const begin = () => {
    if (coachGatedButPlayable) {
      // Passed as well as set: setGameMode is not visible to startGame's
      // closure on this tick.
      setGameMode("play");
      startGame({ gameMode: "play" });
      return;
    }
    if (coachBlocked && !playAllowed) {
      navigate(upgradeHref);
      return;
    }
    startGame();
  };

  return (
    <Layout user={user}>
      <div className="cg-page max-w-3xl" data-testid="coach-play-setup">
        <div className="mb-6">
          <CurriculumStateStrip user={user} surface="play_with_coach" />
        </div>
        {/* Opened from a My Coach step: the layout's "Back to My Coach" is the
            one way back, so this second back link is not drawn. */}
        {!fromMyCoach() && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => navigate("/")}
            className="mb-6 rounded-full"
          >
            <ArrowLeft className="w-4 h-4 mr-2" />
            Back to Home
          </Button>
        )}

        {/* The coach's own suggestion, when it has one.
            This is the join between what the coach understands and what the
            student does next: the objective they are on, a moment out of
            their own games where it showed up, and one tap to stand in it
            again.

            It LEADS the screen. Placed lower down it was below the fold on a
            390x844 phone, behind a Lichess upsell and a hero that says
            nothing about this student -- so the one personal thing on the
            page was the one thing they had to scroll for. Measured
            2026-12-08.

            `has_practice: false` renders nothing at all. Two of the four
            stored objectives have no board source, so a card here would be a
            promise with nothing behind it.
            docs/objective_practice_connection_scope.md */}
        {!practiceMode && practiceSuggestion?.has_practice && (
          <div
            className="mb-6 p-4 rounded-lg bg-primary/5 border border-primary/30"
            data-testid="objective-practice-suggestion"
          >
            <div className="flex items-center gap-2 mb-2">
              <Target className="w-4 h-4 text-primary shrink-0" />
              <span className="font-medium text-sm">I found a moment from your own game</span>
            </div>
            <p className="text-sm text-muted-foreground leading-relaxed">
              {practiceSuggestion.recall}
            </p>
            <p className="text-sm text-foreground leading-relaxed mt-2">
              {practiceSuggestion.question}
            </p>
            {/* What the coach decided because of how the last ones went. */}
            {practiceSuggestion.carry?.opening_line && (
              <p
                className="text-sm text-muted-foreground leading-relaxed mt-2 italic"
                data-testid="practice-carry-line"
              >
                {practiceSuggestion.carry.opening_line}
              </p>
            )}
            {/* Only sent when the coach decided to offer it, so an attempt
                recorded as unaided really was unaided. */}
            {practiceSuggestion.hint && (
              <p
                className="text-sm text-foreground leading-relaxed mt-2 pl-3 border-l-2 border-primary/40"
                data-testid="practice-hint"
              >
                {practiceSuggestion.hint}
              </p>
            )}
            <Button
              onClick={() => onStartObjectivePractice?.(practiceSuggestion)}
              className="w-full mt-3"
              data-testid="start-objective-practice"
            >
              Practise this position
            </Button>
          </div>
        )}

        {/* Appreciation. Shown whether or not there is a position to
            practise, because a student whose objective has no board source
            should still hear what they do well. Every line has passed the
            board verifier and names a real move in a real game of theirs;
            when there is nothing to point at this renders nothing, because
            vague praise is worse than silence. */}
        {!practiceMode && practiceSuggestion?.strengths?.length > 0 && (
          <div
            className="mb-6 p-4 rounded-lg border border-border bg-muted/30"
            data-testid="student-strengths"
          >
            <div className="flex items-center gap-2 mb-2">
              <Sparkles className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
              <span className="font-medium text-sm">Things you already do well</span>
            </div>
            <ul className="space-y-1.5">
              {practiceSuggestion.strengths.map((s) => (
                <li key={s.kind} className="text-sm text-muted-foreground leading-relaxed">
                  {s.text}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Play vs Human. The unified screen shows this as a third mode card;
            this is the same entry for the legacy screen, so neither path
            silently loses the feature. */}
        {onPlayVsHuman && (
          <button
            type="button"
            onClick={onPlayVsHuman}
            data-testid="play-vs-human-entry"
            className="mb-6 w-full rounded-lg border border-border p-4 text-left hover:bg-muted/40"
          >
            <div className="font-medium">Play a Human</div>
            <div className="text-sm text-muted-foreground">
              A real opponent from Lichess, on this board. No coaching while you
              play — your review opens the moment the game ends.
            </div>
          </button>
        )}

        {/* Setup card scales in (0.95 → 1); the sections inside stagger
            via the shared container — fade + scale per the locked spec. */}
        <div className="cg-hero mb-8">
          <p className="cg-eyebrow">At the board with your coach</p>
          <h1 className="cg-title">
            {openingPractice
              ? "Let’s practise your opening."
              : practiceMode ? "Let’s replay the moment." : "Let’s play one thoughtful game."}
          </h1>
          <p className="cg-lede">
            {openingPractice
              ? OPENING_PRACTICE_LEDE
              : practiceMode
              ? "You know what happened before. This time, slow the position down and find a better story."
              : "Choose how you want me beside you. I’ll watch for the habits we’ve been working on."}
          </p>
        </div>

        <motion.div variants={scaleIn} initial="initial" animate="animate">
        <Card className="cg-panel !p-0 overflow-hidden">
          <CardContent className="space-y-6">
            <motion.div
              variants={staggerContainer}
              initial="initial"
              animate="animate"
              className="space-y-6"
            >
            {/* Practice Mode Indicator.
                When the coach chose this position for a stated objective it
                also says which moment it was and what to look for, because
                "a position from your game" on its own does not tell the
                student what they are meant to be doing with it.
                docs/objective_practice_connection_scope.md */}
            {practiceMode && practicePosition && (
              <motion.div
                variants={staggerItem}
                className="p-4 rounded-lg bg-emerald-500/10 border border-emerald-200 dark:border-emerald-900/40"
                data-testid="practice-mode-indicator"
              >
                <div className="flex items-center gap-2 mb-2">
                  <Target className="w-4 h-4 text-emerald-700 dark:text-emerald-400 shrink-0" />
                  <span className="font-medium text-emerald-700 dark:text-emerald-400">
                    {openingPractice ? "Your opening" : "A position from your game"}
                  </span>
                </div>
                {practicePosition.recall ? (
                  <>
                    <p className="text-sm text-muted-foreground leading-relaxed">
                      {practicePosition.recall}
                    </p>
                    <p className="text-sm text-foreground leading-relaxed mt-2">
                      {practicePosition.question}
                    </p>
                  </>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    {openingPractice
                      ? "The board opens on your position. Take your time, then play the move you think is best."
                      : "Start where the game turned. I’ll stay with you while you try a different plan."}
                  </p>
                )}
              </motion.div>
            )}

            {/* Color Selection */}
            <motion.div variants={staggerItem}>
              <label className="text-sm font-medium mb-3 block">
                Which side would you like?
              </label>
              <div className="flex gap-3">
                <Button
                  variant={selectedColor === "white" ? "default" : "outline"}
                  onClick={() => setSelectedColor("white")}
                  className="flex-1"
                  data-testid="select-white"
                  disabled={practiceMode}
                >
                  <div className="w-6 h-6 rounded-full bg-white border mr-2" />
                  White
                </Button>
                <Button
                  variant={selectedColor === "black" ? "default" : "outline"}
                  onClick={() => setSelectedColor("black")}
                  className="flex-1"
                  data-testid="select-black"
                  disabled={practiceMode}
                >
                  <div className="w-6 h-6 rounded-full bg-gray-900 border mr-2" />
                  Black
                </Button>
              </div>
              {practiceMode && (
                <p className="text-xs text-muted-foreground mt-2">
                  {openingPractice
                    ? "Your side is set by the position."
                    : "Color is set based on your original game position."}
                </p>
              )}
            </motion.div>

            {/* Game Mode Selection */}
            {!practiceMode && (
              <motion.div variants={staggerItem}>
                <label className="text-sm font-medium mb-3 block">
                  How close should I stay?
                </label>
                <div className="grid gap-3 md:grid-cols-3">
                  <Button
                    variant={evidenceMode === "practice_assisted" ? "default" : "outline"}
                    onClick={() => {
                      setGameMode("coach");
                      setEvidenceMode("practice_assisted");
                    }}
                    className="flex-1 h-auto py-3"
                    data-testid="evidence-mode-practice"
                  >
                    <div className="flex flex-col items-center gap-1">
                      <Brain className="w-5 h-5" />
                      <span className="text-sm font-medium">Stay with me</span>
                      <span className="text-[10px] text-inherit opacity-70">Gentle questions while you play</span>
                    </div>
                  </Button>
                  <Button
                    variant={evidenceMode === "checkpoint_unassisted" ? "default" : "outline"}
                    onClick={() => {
                      setGameMode("play");
                      setEvidenceMode("checkpoint_unassisted");
                    }}
                    className="flex-1 h-auto py-3"
                    data-testid="evidence-mode-checkpoint"
                  >
                    <div className="flex flex-col items-center gap-1">
                      <Target className="w-5 h-5" />
                      <span className="text-sm font-medium">Test this lesson</span>
                      <span className="text-[10px] text-inherit opacity-70">No help while you play</span>
                    </div>
                  </Button>
                  <Button
                    variant={evidenceMode === "just_play" ? "default" : "outline"}
                    onClick={() => {
                      setGameMode("play");
                      setEvidenceMode("just_play");
                    }}
                    className="flex-1 h-auto py-3"
                    data-testid="evidence-mode-just-play"
                  >
                    <div className="flex flex-col items-center gap-1">
                      <Play className="w-5 h-5" />
                      <span className="text-sm font-medium">Just play</span>
                      <span className="text-[10px] text-inherit opacity-70">We’ll still learn from it later</span>
                    </div>
                  </Button>
                </div>
              </motion.div>
            )}

            {/* Coach memory: reassuring context, not a scorecard. */}
            {!practiceMode && pastGamesHistory?.sessions?.length > 0 && (
              <motion.div
                variants={staggerItem}
                className="p-5 rounded-2xl border border-emerald-900/10 bg-emerald-50/70 dark:bg-emerald-950/20"
              >
                <div className="flex items-center gap-2 mb-3">
                  <History className="w-4 h-4 text-primary" />
                  <span className="font-medium text-sm">I remember your games</span>
                </div>
                <p className="text-sm leading-relaxed text-muted-foreground">
                  {playerIdentityData?.identity_label
                    ? `You tend to play like ${playerIdentityData.identity_label.toLowerCase()}. I’ll keep that in mind without taking the game away from you.`
                    : "I’ll connect what happens today with the patterns I’ve already seen—without interrupting every move."}
                </p>
              </motion.div>
            )}

            {/* Opening Suggestions — animates its own root (it mounts
                later, after its fetch resolves, so it can't join the
                initial stagger; an outer wrapper would leave an empty
                spaced div while it returns null). */}
            {!practiceMode && (
              <OpeningSuggestions
                selectedColor={selectedColor}
                selectedOpening={selectedOpening}
                onSelectOpening={setSelectedOpening}
              />
            )}

            {/* Guide Mode Toggle — only when an opening is selected */}
            {!practiceMode && selectedOpening && (
              <motion.div variants={staggerItem}>
                <label className="text-sm font-medium mb-3 block">
                  How should I help with this opening?
                </label>
                <div className="flex gap-3">
                  <Button
                    variant={guidedMode ? "default" : "outline"}
                    onClick={() => setGuidedMode(true)}
                    className="flex-1 h-auto py-3"
                  >
                    <div className="flex flex-col items-center gap-1">
                      <Navigation className="w-5 h-5" />
                      <span className="text-sm font-medium">Show me the ideas</span>
                      <span className="text-[10px] text-inherit opacity-70">Prompts when the position changes</span>
                    </div>
                  </Button>
                  <Button
                    variant={!guidedMode ? "default" : "outline"}
                    onClick={() => setGuidedMode(false)}
                    className="flex-1 h-auto py-3"
                  >
                    <div className="flex flex-col items-center gap-1">
                      <GraduationCap className="w-5 h-5" />
                      <span className="text-sm font-medium">Let me remember</span>
                      <span className="text-[10px] text-inherit opacity-70">Step in only when I ask</span>
                    </div>
                  </Button>
                </div>
              </motion.div>
            )}

            {/* Start Button */}
            <motion.div variants={staggerItem}>
            <Button
              onClick={begin}
              disabled={loading}
              className="cg-primary-action w-full h-12 text-base"
              data-testid="start-game-btn"
            >
              {loading ? (
                <>
                  <Loader2 className="w-5 h-5 mr-2 animate-spin" />
                  Starting...
                </>
              ) : coachGatedButPlayable ? (
                <>
                  <Play className="w-5 h-5 mr-2" />
                  {practiceMode
                    ? "Replay this position without coaching"
                    : "Play without coaching"}
                </>
              ) : coachBlocked ? (
                "See coaching access"
              ) : practiceMode ? (
                <>
                  <Target className="w-5 h-5 mr-2" />
                  {openingPractice ? "Start from this position" : "Replay this position"}
                </>
              ) : (
                <>
                  <Play className="w-5 h-5 mr-2" />
                  Sit with me at the board
                </>
              )}
            </Button>
            {coachBlocked && (
              <p
                className="mt-3 text-center text-sm leading-relaxed text-muted-foreground"
                data-testid="coach-gated-note"
              >
                {gatedMessage}{" "}
                {playAllowed && (
                  <>
                    You can still play{practiceMode ? " this position" : ""}; I
                    just won’t talk while you do.{" "}
                  </>
                )}
                <button
                  type="button"
                  className="font-medium text-foreground underline underline-offset-4"
                  onClick={() => navigate(upgradeHref)}
                  data-testid="coach-gated-upgrade"
                >
                  See coaching access
                </button>
              </p>
            )}
            </motion.div>

            {/* Info */}
            <motion.div
              variants={staggerItem}
              className="p-4 rounded-xl bg-muted/40 text-sm text-muted-foreground"
            >
              <Brain className="w-4 h-4 inline mr-2" />
              I’ll ask only the questions that matter for this game. You still make every decision.
            </motion.div>
            </motion.div>
          </CardContent>
        </Card>
        </motion.div>
      </div>

      {/* Pre-Game Streak Popup */}
      <PreGameStreakPopup
        userId={user?.user_id}
        isOpen={showPreGameStreakPopup}
        onClose={() => setShowPreGameStreakPopup(false)}
        onStartGame={actuallyStartGame}
      />
    </Layout>
  );
};

export default CoachPlaySetup;
