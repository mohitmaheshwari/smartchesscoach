import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ChevronLeft, ChevronRight, ChevronsRight, Flag, Handshake, X } from "lucide-react";
import { toast } from "sonner";

import Layout from "@/components/Layout";
import { Button } from "@/components/ui/button";
import BoardSoundToggle from "@/components/BoardSoundToggle";
import ResignConfirm from "@/components/coach/ResignConfirm";
import {
  CapturedRow, FirstWords, RatingDelta, ResultModal, clockText, resultWords, useLiveClock,
} from "@/components/coach/LiveGameSurfaces";
import useLiveLichessGame, { API, boardView } from "@/components/coach/useLiveLichessGame";
import LichessBoard from "./LichessBoard";
import SearchingStage from "./SearchingStage";
import { Speech } from "./UnifiedCoachPanel";
import useRoomFonts from "./useRoomFonts";
import "@/styles/pwc-theme.css";
import "./pwc-room.css";

const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
export const CONNECT = "/oauth/lichess/connect?next=play_2";
const SLOW_POOL_S = 45;
const OLD_RESULT_MS = 15 * 60 * 1000;

/** The server keeps the last game until the student leaves it. Coming back much
 *  later, they want the next game, not the old result again. */
const longOver = (game) => {
  const at = Date.parse(game?.last_event_at || "");
  return Boolean(game?.finished && at && Date.now() - at > OLD_RESULT_MS);
};

const minutes = (tc) => {
  const [base, inc] = String(tc).split("+");
  return Number(inc) > 0 ? `${base} min + ${inc}s` : `${base} min`;
};

const Name = ({ who, rating }) => (
  <span className="truncate">
    {who}{rating ? <span className="ml-1.5 font-medium text-muted-foreground">{rating}</span> : null}
  </span>
);

/** A name, what they have taken, and their clock. */
const PlayerBar = ({ color, who, rating, pieces, ahead, clockMs, clockAgeMs, running, active, testId }) => {
  const left = useLiveClock(clockMs, clockAgeMs, running);
  return (
    <div className="pwc-room-bar" data-active={active} data-testid={testId}>
      <div className="pwc-room-who">
        <span className="pwc-room-dot" data-color={color} />
        <div className="min-w-0">
          <Name who={who} rating={rating} />
          {pieces.length > 0 && <CapturedRow pieces={pieces} advantage={ahead} />}
        </div>
      </div>
      <span
        className="pwc-room-clock"
        data-low={left !== null && left <= 30000}
        data-testid={`${testId}-clock`}
      >
        {clockText(left)}
      </span>
    </div>
  );
};

/** A row of one-of-these choices. */
const Pick = ({ label, options, value, onPick, testId }) => (
  <div className="pwc-live-pick" role="radiogroup" aria-label={label}>
    {options.map((option) => (
      <button
        key={String(option.value)}
        type="button"
        role="radio"
        aria-checked={value === option.value}
        className="pwc-room-chip"
        onClick={() => onPick(option.value)}
        data-testid={`${testId}-${option.id}`}
      >
        {option.label}
      </button>
    ))}
  </div>
);

/** Before the game: the board is already here, and it is the same board after. */
const Lobby = ({ user, live, onExit }) => {
  const [params] = useSearchParams();
  const {
    timeControls, chosen, setChosen, rated, setRated, me, blocker, signedOut,
    state, seeking, busy, error, reconnect, waited, act,
  } = live;
  const needs = reconnect ? { reason: "needs_board_play_scope", message: reconnect } : blocker;
  const isNew = needs?.reason === "lichess_not_connected";
  const pool = state?.seek || {};
  const poolRated = pool.rated !== false;

  let words = "I’ll find you a real person on Lichess. I stay quiet until the game is over.";
  let after = null;
  if (signedOut) {
    words = "You have been signed out. Sign in again and we can play.";
  } else if (needs) {
    words = needs.message;
    after = params.get("lichess_error") ? "Lichess was not connected that time. You can try again." : null;
  } else if (seeking) {
    words = "Looking for someone to play you.";
    after = "Keep this page open. The game starts by itself.";
    if (waited >= SLOW_POOL_S) {
      after = poolRated
        ? "It is quiet right now. Cancel and try 10 min, where most people wait."
        : "Few people wait for casual games. Cancel and try Rated.";
    }
  }

  return (
    <Layout user={user} fullBleed>
      <div className="experience-page experience-pwc-page pwc-root pwc-unified pwc-lesson pwc-door pwc-live flex flex-col flex-1 min-h-0" data-choosing={!seeking && !needs && !signedOut}>
        <div className="pwc-shell" data-testid="lichess-lobby">
          <div className="pwc-board-col">
            <div className="flex flex-1 min-h-0 flex-col">
              <div className="w-full mx-auto">
                <div className="pwc-room-bar">
                  <div className="pwc-room-who">
                    <span className="pwc-room-dot" data-color="black" />
                    <span className="truncate">{seeking ? "Looking…" : "Someone on Lichess"}</span>
                  </div>
                  {seeking ? (
                    <span className="pwc-room-clock" data-testid="lichess-waited">{`${Math.floor(waited / 60)}:${String(waited % 60).padStart(2, "0")}`}</span>
                  ) : null}
                </div>
                <div className="experience-board-stage relative aspect-square overflow-hidden rounded-lg">
                  <LichessBoard
                    fen={START_FEN} orientation="white" interactive={false} viewOnly sound={false}
                    showCoordinates={false} disableArrows
                  />
                  {seeking && (
                    <SearchingStage
                      rated={poolRated}
                      timeControl={minutes(pool.time_control || chosen)}
                      opponent={state?.opponent || null}
                      waited={waited}
                    />
                  )}
                </div>
                <div className="pwc-room-bar mt-2">
                  <div className="pwc-room-who" data-testid="lichess-me">
                    <span className="pwc-room-dot" data-color="white" />
                    <Name who={me?.username || "You"} rating={me?.rating} />
                  </div>
                </div>
              </div>
            </div>
          </div>
          <div className="pwc-coach-col pwc-sheet-hold">
            <div className="pwc-coach-body">
              <section className="pwc-room-panel" aria-live="polite" data-testid="lichess-panel">
                <header className="pwc-room-head pwc-hold-aside">
                  <span className="pwc-room-face" aria-hidden="true">♞</span>
                  <p className="pwc-room-name">Your coach</p>
                </header>
                <Speech words={words} after={after} />
                {signedOut ? (
                  <Button asChild className="h-12 w-full text-base"><a href="/login">Sign in</a></Button>
                ) : needs ? (
                  <Button asChild className="h-12 w-full text-base">
                    <a href={`${API}${CONNECT}`} data-testid="lichess-connect">
                      {isNew ? "Connect Lichess" : "Reconnect Lichess"}
                    </a>
                  </Button>
                ) : seeking ? (
                  <Button
                    variant="outline" className="h-12 w-full text-base" disabled={busy}
                    onClick={() => act("/seek/cancel")} data-testid="lichess-cancel"
                  >
                    Cancel
                  </Button>
                ) : (
                  <>
                    <Pick
                      label="Time" testId="lichess-time" value={chosen} onPick={setChosen}
                      options={timeControls.map((tc) => ({ value: tc, id: tc, label: minutes(tc) }))}
                    />
                    <Pick
                      label="Rated or casual" testId="lichess" value={rated} onPick={setRated}
                      options={[{ value: true, id: "rated", label: "Rated" }, { value: false, id: "casual", label: "Casual" }]}
                    />
                    <p className="pwc-room-small" data-testid="lichess-rated-note">
                      {rated
                        ? `This counts on your Lichess rating${me?.rating ? `, now ${me.rating}` : ""}.`
                        : "Your rating stays the same, but you may wait longer."}
                    </p>
                    <Button
                      className="h-12 w-full text-base" disabled={busy}
                      onClick={() => act("/seek", { time_control: chosen, rated })}
                      data-testid="lichess-find"
                    >
                      {busy ? "One moment…" : "Find an opponent"}
                    </Button>
                  </>
                )}
                {error && <p className="pwc-live-error" role="alert">{error}</p>}
                {!seeking && (
                  <div className="pwc-door-links">
                    {isNew && !signedOut && (
                      <a href="https://lichess.org/signup" target="_blank" rel="noreferrer">Make a free Lichess account</a>
                    )}
                    <button type="button" onClick={onExit} data-testid="lichess-exit">Play with the coach</button>
                  </div>
                )}
              </section>
            </div>
          </div>
        </div>
      </div>
    </Layout>
  );
};

const Moves = ({ sans, ply, onSeek }) => {
  const here = useRef(null);
  useEffect(() => { here.current?.scrollIntoView?.({ block: "nearest" }); }, [ply, sans.length]);
  const rows = [];
  for (let i = 0; i < sans.length; i += 2) rows.push(i);
  const cell = (i) => (sans[i] ? (
    <button
      type="button" onClick={() => onSeek(i + 1)} data-here={ply === i + 1}
      ref={ply === i + 1 ? here : null}
    >
      {sans[i]}
    </button>
  ) : <span />);
  return (
    <div className="pwc-room-moves" data-testid="live-move-list">
      <div className="pwc-room-movehead"><span>White</span><span>Black</span></div>
      <ol>{rows.map((i) => <li key={i}>{cell(i)}{cell(i + 1)}</li>)}</ol>
    </div>
  );
};

/**
 * The game itself. The board, the clocks, the moves, draw and resign: nothing
 * else may be here while it is live. That is why there is no app Layout around
 * it either: its menu can be holding a word about the student's last games.
 */
const Game = ({ live, onExit }) => {
  const {
    ply, setPly, game, playing, me, busy, acting, error, review, finding, ratingPending,
    resultSeen, setResultSeen, askResign, setAskResign, act, onBoardMove,
  } = live;
  const finished = Boolean(game.finished);
  const ourColor = game.color || "white";
  const theirColor = ourColor === "white" ? "black" : "white";
  const opponent = game.opponent || {};
  const view = boardView(game, ply, setPly);
  const { sans, livePly, shownPly, shownFen, seek, atLive, ourTurn } = view;
  const canMove = playing && ourTurn && atLive;
  // Premove. Every prop here is held STEADY across a turn change on purpose.
  // LichessBoard re-creates its chessground whenever these change, so a prop
  // that flips with the turn destroyed the board the instant the opponent
  // moved -- taking the queued premove with it, and rebuilding the board on
  // every single move. React runs child effects before parent ones, so the
  // room's own playPremove then ran on a board that had never heard of it and
  // the premove was silently dropped, every time. Caught in review and
  // reproduced: 2 boards on mount, 3 after one opponent move.
  //
  // Leaving premove switched on during OUR turn costs nothing: chessground
  // refuses to queue one there anyway, because isPremovable needs
  // turnColor !== piece.color (chessground 9.2.1 dist/board.js:235-241). And
  // holding movableColor at our colour throughout cannot let a move be made
  // out of turn, because a real move needs turnColor === piece.color
  // (dist/board.js:216-221).
  const liveBoard = playing && atLive && !finished;
  const [queued, setQueued] = useState(null);
  const boardRef = useRef(null);
  const uci = (game.moves || "").split(" ").filter(Boolean)[shownPly - 1];
  const result = finished ? resultWords(game, ourColor) : null;

  // Two countdowns the server hands us as "how long is left", never as an
  // instant, so the two machines' clocks stay out of it. The same hook the
  // player clocks use runs them down between readings.
  const gone = Boolean(game.opponent_gone) && !finished;
  const claimIn = useLiveClock(
    gone ? game.claim_win_in_ms ?? null : null,
    0,
    gone && game.claim_win_in_ms != null
  );
  const moveIn = useLiveClock(
    finished ? null : game.move_deadline_ms ?? null,
    0,
    !finished && game.move_deadline_ms != null
  );
  const canClaim = gone && claimIn !== null && claimIn <= 0;

  // Their move has landed and it is our turn: play what was queued. The board
  // refuses it if the opponent's move made it illegal, and clears it either
  // way, so a premove can never be played into a position it was not meant
  // for. Nothing is queued across the end of a game.
  useEffect(() => {
    if (!ourTurn || !atLive || finished || !queued) return;
    const played = boardRef.current && boardRef.current.playPremove();
    setQueued(null);
    if (!played && boardRef.current) boardRef.current.cancelPremove();
  }, [ourTurn, atLive, finished, queued]);

  // A premove is for the live position only. Stepping back through the moves,
  // or the game ending, drops it rather than leaving it to fire later.
  useEffect(() => {
    if ((atLive && !finished) || !queued) return;
    if (boardRef.current) boardRef.current.cancelPremove();
    setQueued(null);
  }, [atLive, finished, queued]);
  // The arrow keys step through the game. Every chess client does this,
  // Lichess's own board included, and `boardView` already says in writing that
  // browsing your own moves is not outside help -- but nothing had ever been
  // wired to the keyboard here, so the keys did nothing at all. Reported by
  // Mohit, 23 Dec. Left and right are one move; Home and Up jump to the start,
  // End and Down come back to the live game (our choice of keys, not copied
  // from Lichess).
  //
  // A move can never be SENT from a past position: `onBoardMove` refuses while
  // the board is stepped back, so these keys cannot touch the real game.
  useEffect(() => {
    const onKey = (event) => {
      if (event.defaultPrevented) return;
      if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
      // Someone is typing, so the arrows belong to them.
      const el = event.target;
      const tag = el && el.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (el && el.isContentEditable) return;
      // A dialog is up -- resign confirm, the result card. Its keys win.
      if (document.querySelector('[role="dialog"],[role="alertdialog"]')) return;
      let next = null;
      if (event.key === "ArrowLeft") next = Math.max(0, shownPly - 1);
      else if (event.key === "ArrowRight") next = Math.min(livePly, shownPly + 1);
      else if (event.key === "Home" || event.key === "ArrowUp") next = 0;
      else if (event.key === "End" || event.key === "ArrowDown") next = livePly;
      else return;
      event.preventDefault();
      seek(next);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [shownPly, livePly, seek]);

  // Called off before both sides moved: there is no game to look at.
  const calledOff = finished && livePly < 2;

  // A message from the page before this one may be a coach's. It goes.
  useEffect(() => { toast.dismiss(); }, [game.game_id]);

  return (
    <div className="experience-v1 pwc-live-page">
      <div className="experience-page experience-pwc-page pwc-root pwc-unified pwc-lesson pwc-live pwc-live-game flex flex-col flex-1 min-h-0">
        <ResignConfirm
          open={askResign && !finished}
          onOpenChange={setAskResign}
          onResign={() => { setAskResign(false); act("/resign"); }}
        />
        {finished && !calledOff && !resultSeen && (
          <ResultModal
            game={game} ourColor={ourColor} me={me} review={review} finding={finding}
            ratingPending={ratingPending}
            onDismiss={() => setResultSeen(true)} onNewGame={() => act("/finish")} busy={busy} tone="room"
          />
        )}
        <div className="pwc-shell" data-testid="lichess-game">
          <div className="pwc-board-col">
            <div className="flex flex-1 min-h-0 flex-col">
              <div className="w-full mx-auto">
                <PlayerBar
                  color={theirColor} who={opponent.username || "Opponent"} rating={opponent.rating}
                  pieces={view.theirTaken} ahead={view.edge < 0 ? -view.edge : 0}
                  clockMs={view.theirClock} clockAgeMs={game.clock_age_ms} running={view.theirClockRunning}
                  active={!finished && !ourTurn} testId="live-opponent-card"
                />
                <div className="experience-board-stage relative aspect-square overflow-hidden rounded-lg" data-testid="live-board">
                  <LichessBoard
                    ref={boardRef}
                    fen={shownFen}
                    orientation={ourColor}
                    lastMove={uci ? [uci.slice(0, 2), uci.slice(2, 4)] : null}
                    onMove={onBoardMove}
                    interactive={canMove || liveBoard}
                    viewOnly={!(canMove || liveBoard)}
                    movableColor={canMove || liveBoard ? ourColor : null}
                    premoveColor={liveBoard ? ourColor : null}
                    promotionChoice={liveBoard}
                    onPremoveSet={(orig, dest) => setQueued(`${orig}${dest}`)}
                    onPremoveUnset={() => setQueued(null)}
                    arrows={[]} circles={[]} highlights={[]}
                    showCoordinates={false}
                    edgeCoordinates
                    disableArrows
                  />
                </div>
                <div className="mt-2">
                  <PlayerBar
                    color={ourColor} who={me?.username || "You"} rating={me?.rating}
                    pieces={view.ourTaken} ahead={view.edge > 0 ? view.edge : 0}
                    clockMs={view.ourClock} clockAgeMs={game.clock_age_ms} running={view.ourClockRunning}
                    active={ourTurn} testId="live-our-card"
                  />
                </div>
              </div>
            </div>
          </div>
          <div className="pwc-coach-col pwc-sheet-hold">
            <div className="pwc-coach-body">
              <section className="pwc-room-panel" data-testid="lichess-game-panel">
                <header className="pwc-live-head">
                  <div className="min-w-0">
                    <p className="pwc-room-now" data-mine={ourTurn} data-testid="live-turn" aria-live="polite">
                      {finished ? result.headline : ourTurn ? "Your move" : "Their move"}
                    </p>
                    <p className="pwc-room-name">
                      {finished ? result.reason : `${game.rated ? "Rated" : "Casual"} game on Lichess`}
                      {finished ? <span className="ml-2"><RatingDelta diff={game.our_rating_diff} testId="live-rating-diff" tone="room" /></span> : null}
                    </p>
                  </div>
                  <BoardSoundToggle className="pwc-room-tool shrink-0" iconClass="h-5 w-5" />
                </header>

                {/* Before the first reading there is no link yet to have lost. */}
                {game.reconnecting && view.ourClock != null && (
                  <p className="pwc-room-small" role="alert">
                    We lost the link to this game. It is still running on{" "}
                    <a className="underline" href={game.lichess_url} target="_blank" rel="noreferrer">lichess.org</a>.
                    You can finish it there.
                  </p>
                )}

                {/* Why the board has stopped. Before this the student watched
                    a frozen position with a running clock and no word at all;
                    Lichess had told us, and we dropped it. */}
                {gone && (
                  <div className="pwc-room-speech" data-testid="live-opponent-gone">
                    <p className="font-semibold">Your opponent has left the game.</p>
                    {canClaim ? (
                      <>
                        <p className="pwc-room-small">You can take the win now.</p>
                        <div className="mt-2">
                          <button
                            type="button" className="pwc-room-chip"
                            disabled={acting("/claim-victory")}
                            onClick={() => act("/claim-victory")}
                            data-testid="live-claim-win"
                          >
                            Take the win
                          </button>
                        </div>
                      </>
                    ) : claimIn !== null ? (
                      <p className="pwc-room-small" data-testid="live-claim-wait">
                        {`If they do not come back, you can take the win in ${Math.ceil(claimIn / 1000)}s.`}
                      </p>
                    ) : (
                      <p className="pwc-room-small">
                        Their clock is still running. Wait a moment — they may come back.
                      </p>
                    )}
                  </div>
                )}

                {/* Lichess's own deadline for the side to move. */}
                {!finished && !gone && moveIn !== null && (
                  <p className="pwc-room-small" data-testid="live-move-deadline">
                    {ourTurn
                      ? `Move in ${Math.ceil(moveIn / 1000)}s or the game is called off.`
                      : `They have ${Math.ceil(moveIn / 1000)}s to move.`}
                  </p>
                )}

                {!finished && game.takeback_from === theirColor && (
                  <div className="pwc-room-speech" data-testid="live-takeback-offer">
                    <p className="font-semibold">Your opponent wants to take their move back.</p>
                    <p className="pwc-room-small">It is your choice. You can say no.</p>
                    <div className="mt-2 flex gap-2">
                      <button
                        type="button" className="pwc-room-chip" disabled={acting("/takeback")}
                        onClick={() => act("/takeback", { accept: true })} data-testid="live-takeback-yes"
                      >
                        Allow it
                      </button>
                      <button
                        type="button" className="pwc-room-chip" disabled={acting("/takeback")}
                        onClick={() => act("/takeback", { accept: false })} data-testid="live-takeback-no"
                      >
                        No
                      </button>
                    </div>
                  </div>
                )}

                {!finished && game.draw_offer_from === theirColor && (
                  <div className="pwc-room-speech" data-testid="live-draw-offer">
                    <p className="font-semibold">Your opponent offers a draw.</p>
                    <div className="mt-2 flex gap-2">
                      <button type="button" className="pwc-room-chip" onClick={() => act("/draw", { accept: true })}>Accept</button>
                      <button type="button" className="pwc-room-chip" onClick={() => act("/draw", { accept: false })}>Decline</button>
                    </div>
                  </div>
                )}

                <Moves sans={sans} ply={shownPly} onSeek={seek} />

                <div className="pwc-live-actions">
                  <div className="pwc-room-tools">
                    <button
                      type="button" className="pwc-room-tool" aria-label="One move back"
                      disabled={shownPly === 0} onClick={() => seek(Math.max(0, shownPly - 1))} data-testid="live-nav-prev"
                    >
                      <ChevronLeft className="h-5 w-5" aria-hidden="true" />
                    </button>
                    <button
                      type="button" className="pwc-room-tool" aria-label="One move forward"
                      disabled={atLive} onClick={() => seek(shownPly + 1)} data-testid="live-nav-next"
                    >
                      <ChevronRight className="h-5 w-5" aria-hidden="true" />
                    </button>
                    {!atLive && !finished && (
                      <button type="button" className="pwc-room-tool pwc-live-back" onClick={() => seek(livePly)} data-testid="live-back-to-live">
                        <ChevronsRight className="h-5 w-5" aria-hidden="true" />Back to the game
                      </button>
                    )}
                  </div>
                  {!finished && atLive && (
                    <div className="pwc-room-tools">
                      {livePly < 2 ? (
                        <button type="button" className="pwc-room-tool" disabled={acting("/abort")} onClick={() => act("/abort")} data-testid="live-abort">
                          <X className="h-4 w-4" aria-hidden="true" />Cancel game
                        </button>
                      ) : (
                        <>
                          {game.draw_offer_from !== theirColor && (
                            <button
                              type="button" className="pwc-room-tool" onClick={() => act("/draw", { accept: true })}
                              disabled={acting("/draw") || game.draw_offer_from === ourColor} data-testid="live-draw"
                            >
                              <Handshake className="h-4 w-4" aria-hidden="true" />
                              {game.draw_offer_from === ourColor ? "Draw offered" : "Draw"}
                            </button>
                          )}
                          {/* Never disabled, on purpose. Giving up a game you
                              are losing is the one thing that must always
                              work, and it used to go dead while a move was
                              being sent -- Mohit, a rated game, 21 Dec. */}
                          <button type="button" className="pwc-room-tool" onClick={() => setAskResign(true)} data-testid="live-resign">
                            <Flag className="h-4 w-4" aria-hidden="true" />Resign
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </div>

                {finished ? (
                  <div className="flex flex-col gap-2">
                    {/* The coach is in the room before the engine is. */}
                    {!calledOff && <FirstWords said={review?.first_words} finding={finding} />}
                    {calledOff ? (
                      <p className="pwc-room-small">The game was called off. There is nothing to look at.</p>
                    ) : review?.ready ? (
                      <Button asChild className="h-12 w-full text-base">
                        {/* At the move the coach just named, not at move one. */}
                        <a
                          href={finding?.move_number != null
                            ? `${review.review_url}?move=${finding.move_number}`
                            : review.review_url}
                          data-testid="live-open-review"
                        >
                          Look at it with your coach
                        </a>
                      </Button>
                    ) : (
                      <p className="pwc-room-small" data-testid={review?.gaveUp ? "live-review-gave-up" : "live-review-pending"}>
                        {review?.gaveUp
                          ? "This one is taking a while. It will be on your Games page."
                          : review?.imported
                          ? "I’m reading your game now. It opens here when I’m done."
                          : "I’m getting your game from Lichess."}
                      </p>
                    )}
                    <div className="pwc-door-links">
                      <button type="button" disabled={busy} onClick={() => act("/finish")} data-testid="live-new-game">New game</button>
                      <button type="button" onClick={() => { act("/finish"); onExit?.(); }} data-testid="live-exit">Play with the coach</button>
                    </div>
                  </div>
                ) : (
                  <p className="pwc-room-small" data-testid="live-review-panel">
                    No coaching while you play. Lichess does not allow it. Your review opens when the game ends.
                  </p>
                )}
                {error && <p className="pwc-live-error" role="alert" data-testid="live-error">{error}</p>}
              </section>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

/** A real person from Lichess, on version 2's board. */
export default function LichessRoom({ user, onExit, onPlaying }) {
  const live = useLiveLichessGame();
  useRoomFonts();
  // The page around this one must not put the coach back while a game runs.
  useEffect(() => { onPlaying?.(live.playing); }, [onPlaying, live.playing]);
  // Only on the way in: a result being looked at is never taken away.
  const stale = useRef(null);
  if (stale.current === null && live.state) stale.current = longOver(live.game) ? live.game.game_id : false;
  const old = Boolean(live.game) && live.game.game_id === stale.current;
  const { act } = live;
  useEffect(() => { if (old) act("/finish"); }, [old]); // eslint-disable-line react-hooks/exhaustive-deps
  return live.game && !old
    ? <Game live={live} onExit={onExit} />
    : <Lobby user={user} live={live} onExit={onExit} />;
}
