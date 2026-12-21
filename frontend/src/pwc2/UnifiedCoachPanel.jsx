import { RotateCcw } from "lucide-react";
import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/button";
import ClockRunStep from "@/components/coach/ClockRunStep";

const Face = () => (
  <span className="pwc-room-face" aria-hidden="true">♞</span>
);

const Head = ({ now, mine = false }) => (
  <header className="pwc-room-head pwc-hold-aside">
    <Face />
    <div className="min-w-0">
      <p className="pwc-room-name">Your coach</p>
      <p className="pwc-room-now" data-mine={mine} data-testid="unified-whose-turn">{now}</p>
    </div>
  </header>
);

/** What the coach is saying now. One voice: the caller picks a single speech. */
const Speech = ({ words, after, kind, children }) => (
  <div className="pwc-room-speech" data-kind={kind} data-testid="unified-speech">
    <p className="pwc-room-words">{words}</p>
    {after && !words.includes(after) && <p className="pwc-room-words">{after}</p>}
    {children}
  </div>
);

/** The game so far, two moves to a row. A game from a set position can begin
 *  with Black, so the first row may start half empty. */
const Moves = ({ history, userColor }) => {
  const end = useRef(null);
  const count = history?.length || 0;
  useEffect(() => {
    if (end.current) end.current.scrollTop = end.current.scrollHeight;
  }, [count]);
  if (!count) return null;
  const coachIsWhite = userColor === "black";
  const cells = history.map((entry) => entry.move);
  if ((history[0].by === "coach") !== coachIsWhite) cells.unshift("…");
  const rows = [];
  for (let i = 0; i < cells.length; i += 2) rows.push(cells.slice(i, i + 2));
  return (
    <div className="pwc-room-moves" data-testid="unified-moves">
      <p className="pwc-room-movehead">
        <span>White{coachIsWhite ? " (coach)" : " (you)"}</span>
        <span>Black{coachIsWhite ? " (you)" : " (coach)"}</span>
      </p>
      <ol ref={end}>
        {rows.map(([white, black], i) => (
          <li key={i} data-last={i === rows.length - 1}>
            <span>{white}</span>
            <span>{black}</span>
          </li>
        ))}
      </ol>
    </div>
  );
};

/** The first words of a game. What the student is working on is named in the
 *  line below; its instruction is about positions that have not come up yet
 *  ("Look at every check"), and said on move one it was untrue. */
const firstWords = ({ practising, userColor, coachHasMoved }) => {
  if (practising) return "Take your time. What do you see?";
  if (userColor === "white") return "You start. I’ll speak up when something matters.";
  return coachHasMoved
    ? "I’ve made the first move. I’ll speak up when something matters."
    : "I’ll start.";
};

/** Words about the student's move are written before I answer it: "That lets
 *  me take your pawn on e4". Once I have answered, they say what happened. */
const afterMyReply = (text, myMove) => {
  if (!text || myMove?.by !== "coach" || !myMove.uci) return text;
  const found = /^(?:That lets me|Now I can) (take|attack) your (\w+) on ([a-h][1-8])/.exec(text);
  if (!found) {
    // "Your king was guarding the pawn on d2. Now I can take it."
    const where = text.match(/ on ([a-h][1-8])/g)?.at(-1).slice(-2);
    const took = myMove.uci.slice(2, 4) === where;
    return text
      .replace(/\bNow I can take it\.$/, took ? "Then I took it." : "I could have taken it.")
      .replace(/\bso I can take it\.$/, took ? "so I took it." : "so I could have taken it.");
  }
  const [opening, verb, piece, square] = found;
  const rest = text.slice(opening.length);
  if (verb === "take" && myMove.uci.slice(2, 4) === square) {
    return `That let me take your ${piece} on ${square}${rest}`;
  }
  return `I could have ${verb === "take" ? "taken" : "attacked"} your ${piece} on ${square}${rest}`;
};

const UnifiedCoachPanel = ({
  gameMode,
  coachingContext,
  activeMoment,
  stripMoment,
  pendingMove,
  isPlayerTurn,
  isCoachThinking,
  gameOver,
  gameResult,
  summary,
  helpAnswer,
  helpLoading,
  onDismissHelp,
  onTryAnother,
  onPlayAnyway,
  onNewGame,
  onPostgameAction,
  moveHistory,
  userColor,
  // Whether the board already shows the coach's answer. The student's own move
  // is on it a moment before either move reaches moveHistory.
  coachHasAnswered,
  // A position from one of the student's own games, opened to practise one decision.
  practiceObjective,
  practiceVerdict,
  // What the coach's last move threatens. It comes before anything else the
  // coach could say about the move the student made.
  threat,
  // What the coach just won, with one chance to take the move back.
  takeBack,
  takeBackBusy,
  onTakeBack,
  onPlayOn,
  // Why the student's last move was good. Anything else the coach has to say
  // comes before it.
  goodMove,
  // While an opening is being practised its own card speaks, above this panel.
  openingVoice,
  // Clock practice: the next position of the run.
  onClockNext,
}) => {
  const navigate = useNavigate();
  const primaryFocus = coachingContext?.primary_focus;
  const verdict = summary?.pattern_verdict;
  const visibleMoment = openingVoice?.speaking ? null : activeMoment || stripMoment;

  // Clock practice: a position from one of the student's own games, with a
  // short clock. It starts as a plain game, so nothing else here speaks: the
  // question, then the coach's word on the move and the run's next step. The
  // card stays when the game ends (a mating move), so the run goes on; the
  // game-over words would put "Play another game" where Next belongs.
  if (practiceObjective?.clock) {
    const words = practiceVerdict?.coaching;
    // Once the move has its answer the position is finished, whatever the
    // board does next: "Your move" there asked for a move nobody wanted.
    const turn = words ? "Done"
      : gameOver ? "Game over"
        : isCoachThinking ? "I’m thinking…"
          : isPlayerTurn ? "Your move" : "My move";
    return (
      <section className="pwc-room-panel" data-testid="unified-coach-panel" aria-live="polite">
        <Head now={turn} mine={!words && !gameOver && !isCoachThinking && Boolean(isPlayerTurn)} />
        {words ? (
          <Speech words={words} kind={practiceVerdict.verdict}>
            <ClockRunStep objective={practiceObjective} onNext={onClockNext} />
          </Speech>
        ) : (
          <div data-testid="unified-practice-goal">
            <p className="pwc-room-small mb-3">{practiceObjective.recall || "From one of your own games."}</p>
            {practiceObjective.question && <Speech words={practiceObjective.question} />}
          </div>
        )}
      </section>
    );
  }

  if (gameOver) {
    const unifiedSummary = summary?.unified_summary;
    const story = unifiedSummary?.story
      || verdict?.message
      || summary?.coach_summary
      || (gameResult === "win"
        ? "Well played, you won. Let me look back over our game."
        : "Thanks for the game. Let me look back over it.");
    const detail = unifiedSummary?.detail
      || verdict?.detail
      || summary?.instruction_verdict?.message
      || null;
    const actionLabel = unifiedSummary?.next_action?.label
      || verdict?.cta_label
      || (summary?.has_data ? "Use the next step" : "Play another game");

    const takeNextAction = () => {
      const actionHref = unifiedSummary?.next_action?.href || verdict?.cta_href;
      onPostgameAction?.(
        actionHref ? "recommended_next_action" : "new_game"
      );
      if (actionHref) {
        navigate(actionHref);
      } else {
        onNewGame();
      }
    };

    // The one idea this game teaches (services/coach_game_idea.py): every
    // finished game ends on one, and the move it came from is in its proof.
    const idea = unifiedSummary?.idea;
    // "Good game." in front of a lost bishop and a resignation was not true
    // (coordinator, 14 Dec): thanks is true of any game.
    const greeting = idea?.lead || (gameResult === "win" ? "Well played." : "Thanks for the game.");

    return (
      <section className="pwc-room-panel" data-testid="unified-coach-panel">
        <Head now="Game over" />
        {idea ? (
          <Speech words={greeting}>
            <div className="mt-3" data-testid="unified-game-idea" data-case={idea.case}>
              <p className="pwc-room-words"><strong>{idea.headline}</strong></p>
              {idea.principle && <p className="pwc-room-words mt-1">{idea.principle}</p>}
              {idea.proof && <p className="pwc-room-small mt-2">{idea.proof}</p>}
            </div>
          </Speech>
        ) : (
          <Speech words={story}>
            {detail && <p className="pwc-room-small mt-3">{detail}</p>}
          </Speech>
        )}
        {!idea && unifiedSummary?.focus_label && (
          <p className="pwc-room-today">
            Today’s work: <strong>{unifiedSummary.focus_label}</strong>
          </p>
        )}
        <Button className="h-12 w-full text-base" onClick={takeNextAction}>
          {actionLabel}
        </Button>
        {unifiedSummary?.next_action?.href && (
          <Button
            variant="outline"
            className="mt-2 h-12 w-full text-base"
            data-testid="unified-play-again"
            onClick={() => { onPostgameAction?.("new_game"); onNewGame(); }}
          >
            Play again
          </Button>
        )}
        {/* The game he has just played. The panel already says "we can look
            back over it together afterwards", and until now nothing here
            did (ad, 10 Dec). The server sends this only once the review is
            really written. */}
        {unifiedSummary?.review?.href && (
          <button
            type="button"
            className="pwc-room-small mt-3 w-full text-center underline underline-offset-4 hover:text-foreground"
            data-testid="unified-review-this-game"
            onClick={() => {
              onPostgameAction?.("review_this_game");
              navigate(unifiedSummary.review.href);
            }}
          >
            {unifiedSummary.review.label || "Look at this game"}
          </button>
        )}
      </section>
    );
  }

  const now = isCoachThinking
    ? "I’m thinking…"
    : isPlayerTurn ? "Your move" : "My move";
  const mine = !isCoachThinking && Boolean(isPlayerTurn);

  if (gameMode === "play") {
    return (
      <section className="pwc-room-panel" data-testid="unified-coach-panel">
        <Head now={now} mine={mine} />
        <Speech words="Your game. No hints." />
        <p className="pwc-room-small">We can look back over it together afterwards.</p>
      </section>
    );
  }

  const stopping = Boolean(activeMoment && pendingMove);
  const askedAbout = helpAnswer?.action === "explain_last_move"
    ? "About my last move:" : null;
  const todaysWords = primaryFocus?.instruction_text;
  const myMoves = (moveHistory || []).filter((m) => m?.by === "player").length;
  // The one move the position was about; after the next it is an ordinary game.
  const verdictWords = myMoves <= 1 ? practiceVerdict?.coaching : null;
  const goal = practiceObjective?.objectiveKey && myMoves === 0
    ? practiceObjective : null;
  const quiet = !stopping && !takeBack && !threat && !verdictWords && !goal && !goodMove && !visibleMoment?.text && !helpAnswer?.answer && !helpLoading;

  return (
    <section
      className="pwc-room-panel"
      data-testid="unified-coach-panel"
      aria-live="polite"
    >
      <Head now={stopping ? `Before you play ${pendingMove.san}…` : now} mine={mine} />

      {stopping ? (
        <Speech words={activeMoment.text} after={activeMoment.instruction} kind="stop">
          <div className="mt-4 grid grid-cols-2 gap-2">
            <Button className="h-11" onClick={onTryAnother} data-testid="unified-try-another">
              <RotateCcw className="mr-2 h-4 w-4" />
              Try another
            </Button>
            <Button className="h-11" variant="outline" onClick={onPlayAnyway} data-testid="unified-play-anyway">
              Play it anyway
            </Button>
          </div>
        </Speech>
      ) : takeBack ? (
        <Speech words={takeBack.text} after="Take that move back?" kind="stop">
          <div className="mt-4 grid grid-cols-2 gap-2">
            <Button className="h-11" onClick={onTakeBack} disabled={takeBackBusy} data-testid="unified-take-back">
              Take it back
            </Button>
            <Button className="h-11" variant="outline" onClick={onPlayOn} disabled={takeBackBusy} data-testid="unified-play-on">
              Play on
            </Button>
          </div>
        </Speech>
      ) : helpLoading ? (
        <Speech words="Let me look…" />
      ) : verdictWords && !helpAnswer?.answer ? (
        <Speech words={verdictWords} kind={practiceVerdict.verdict} />
      ) : threat && !helpAnswer?.answer && !openingVoice?.speaking ? (
        <Speech words={threat} />
      ) : visibleMoment?.text && !helpAnswer?.answer ? (
        <Speech words={afterMyReply(visibleMoment.text, coachHasAnswered ? (moveHistory || []).at(-1) : null)} />
      ) : goal?.question && !helpAnswer?.answer ? (
        <div data-testid="unified-practice-goal">
          <p className="pwc-room-small mb-3">{goal.recall || "From one of your own games."}</p>
          <Speech words={goal.question} />
        </div>
      ) : helpAnswer?.answer ? (
        <div>
          {askedAbout && <p className="pwc-room-small pwc-room-spare mb-3">{askedAbout}</p>}
          <Speech words={helpAnswer.answer} after={helpAnswer.instruction}>
            <Button variant="ghost" size="sm" className="pwc-room-spare -ml-3 mt-2 h-11 text-base" onClick={onDismissHelp}>
              Got it
            </Button>
          </Speech>
        </div>
      ) : goodMove && !openingVoice?.practising ? (
        <Speech words={goodMove} />
      ) : !openingVoice?.practising && myMoves === 0 && (
        <Speech
          words={firstWords({
            practising: Boolean(practiceObjective),
            userColor,
            coachHasMoved: Boolean(moveHistory?.length),
          })}
        />
      )}

      {!openingVoice?.practising && primaryFocus?.label && (!quiet || myMoves > 0 || todaysWords) && (
        <p className={`pwc-room-today pwc-hold-aside${quiet && myMoves > 0 ? " pwc-room-quiet" : ""}`}>
          Today we’re working on <strong>{primaryFocus.label.charAt(0).toLowerCase() + primaryFocus.label.slice(1)}</strong>.
        </p>
      )}
      <Moves history={moveHistory} userColor={userColor} />
    </section>
  );
};


export { Head, Moves, Speech };
export default UnifiedCoachPanel;
