/**
 * A live Lichess game: everything except how it looks.
 *
 * Taken out of PlayVsHuman.jsx (20 Dec 2026) so that Play with Coach 2 can
 * show the same game in its own look. The rules live here once, for both.
 *
 * The rule they live under: while the game is live NOTHING may help the player
 * choose a move. This file asks the server for the board, the clocks and the
 * moves, and for nothing else. See live_play_guard.py.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { captured as capturedFrom, replay } from "./LiveGameSurfaces";

// The API base ends in /api, the same as App.js's `API`, so a call is
// `${API}/coach/...`. This file used to keep the bare backend URL and add
// /api in every call; next to the shared base, that is how a doubled /api spread.
// Not imported from App.js: that pulls the whole router into this file's tests.
export const API = `${process.env.REACT_APP_BACKEND_URL || ""}/api`;
const POLL_MS = 1500;
// How long we keep asking for the rating after a rated game ends.
// 8 x 2s = 16s, which is comfortably past the 15s timeout on the server's
// own call to Lichess's export endpoint.
const RATING_POLL_MS = 2000;
const RATING_TRIES = 8;

// How long we keep asking where the review is, and how often. Fast while the
// answer is plausibly seconds away, then slower, because a student still on
// the card after three minutes is not helped by another ask every three
// seconds. After this we stop and SAY so, rather than spinning in silence.
export const REVIEW_STOP_MS = 10 * 60 * 1000;

// Of a game's worth of written captions, the one to lead the card with.
//
// A lost game leads with the move the game turned on, because that is the
// move the game's own story is about, and a card that named a different one
// would be arguing with the page it opens. Every other game leads with the
// move that cost the most. Either way the caption has to be a real finding:
// a move the pipeline itself graded fine is not one, and neither is a line
// its fallback rule wrote, which says a better move existed without saying
// anything about this one. When nothing qualifies this returns null, and
// the card shows no finding at all -- that is a normal answer, not a gap to
// fill with something weaker.
const GRADED_FINE = ["okay", "good", "fine", "best", "excellent"];

export function pickFinding(captions) {
  const real = (captions || []).filter(
    (c) =>
      c &&
      c.is_user_move &&
      (c.text || "").trim() &&
      !String(c.source || "").startsWith("R_FALLBACK") &&
      !GRADED_FINE.includes(String(c.severity_word || "").toLowerCase())
  );
  if (!real.length) return null;
  const turned = real.find((c) => c.turned_the_game);
  if (turned) return turned;
  let worst = null;
  for (const c of real) {
    if (!worst || (c.cp_loss || 0) > (worst.cp_loss || 0)) worst = c;
  }
  return worst;
}

/** How long to wait before asking again, given how long we have waited. */
export function reviewWait(waited) {
  if (waited < 60000) return 3000;       // the first minute: as it was
  if (waited < 180000) return 5000;      // minutes two and three
  return 15000;                          // after that, quietly
}

// Nothing here waited for an answer that never came. A phone that loses its
// signal mid-request left the whole room stuck: the request never settled, so
// the in-flight flag never cleared, and the buttons it disabled stayed dead
// with no way back (21 Dec). Every call now gives up and says so.
const CALL_TIMEOUT_MS = 12000;

async function call(path, options = {}) {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), CALL_TIMEOUT_MS);
  let response;
  try {
    response = await fetch(`${API}/coach/play/live${path}`, {
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      signal: stop.signal,
      ...options,
    });
  } catch (exc) {
    const error = new Error(
      stop.signal.aborted
        ? "That took too long. Check your connection and try again."
        : "Something went wrong."
    );
    error.status = 0;
    error.timedOut = stop.signal.aborted;
    throw error;
  } finally {
    clearTimeout(timer);
  }
  let body = null;
  try {
    body = await response.json();
  } catch (_) {
    body = null;
  }
  if (!response.ok) {
    const detail = body && body.detail;
    const error = new Error(
      (detail && (detail.message || detail)) || "Something went wrong."
    );
    error.status = response.status;
    error.reason = detail && detail.reason;
    throw error;
  }
  return body;
}

export default function useLiveLichessGame() {
  const [timeControls, setTimeControls] = useState(["10+0", "10+5", "15+10"]);
  const [chosen, setChosen] = useState("10+0");
  // Rated by default because the casual pool is a fraction of the size, and
  // casual-by-default reads as "nobody is here". It moves the player's real
  // Lichess rating, so the choice is on screen, not hidden in a default.
  const [rated, setRated] = useState(true);
  // The player's real Lichess handle and rating, shown on the search screen.
  const [me, setMe] = useState(null);
  // What stands between this account and a game, if anything. Known before a
  // single choice is made, so the screen never sets someone up and then
  // refuses them.
  const [blocker, setBlocker] = useState(null);
  // A 401 means the ChessGuru session ended, which has nothing to do with
  // Lichess -- but the page used to swallow it, so the lobby still looked
  // signed in and the Play button still looked live. Clicking it then did
  // nothing visible, which reads as "matchmaking is broken" rather than
  // "you are logged out". Reported live on 2026-11-26 after twelve 401s in
  // fifteen seconds left the page looking perfectly normal.
  const [signedOut, setSignedOut] = useState(false);
  // Which half-move the board is showing. null means "follow the live game";
  // a number means the player has deliberately stepped back to look at that
  // half-move. It used to start at 0 and only be read once the game ended,
  // which had two costs: the move list was dead the whole time you were
  // playing, and the board jumped to the STARTING position the moment a game
  // finished, because 0 was still sitting there.
  const [ply, setPly] = useState(null);
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState(false);
  // Two kinds of trouble, kept apart on purpose. The poll's error is about
  // the link and is right to clear itself the moment the link is back. An
  // action's error is the answer to something the student ASKED for, and it
  // used to share this one slot: the 1.5s poll wiped it, so a resign that
  // failed said nothing at all and the student just saw a dead button
  // (21 Dec). An action's word stays until the next action.
  const [error, setError] = useState(null);
  const [actError, setActError] = useState(null);
  const [reconnect, setReconnect] = useState(null);
  const [review, setReview] = useState(null);
  // The result pop-up shows once per game and then stays shut. The same
  // result keeps standing in the sidebar, so dismissing it costs nothing.
  const [resultSeen, setResultSeen] = useState(false);
  const [askResign, setAskResign] = useState(false);
  // True only while we are still asking Lichess what the game was worth.
  const [ratingPending, setRatingPending] = useState(false);

  const game = state && state.game;
  const seeking = Boolean(state && state.seeking);
  const playing = Boolean(game && !game.finished);

  // Who the player is, and their rating. It can only be read outside a game, so
  // it is asked on opening, again when a game ends (a reload in the middle was
  // refused it), and again back in the lobby, where the rating has moved.
  const stage = !game ? "lobby" : game.finished ? "over" : "live";
  const asked = useRef(false);
  const chose = useRef(false);
  useEffect(() => {
    const first = !asked.current;
    asked.current = true;
    if (!first && stage === "live") return undefined;
    let alive = true;
    call("/time-controls")
      .then((data) => {
        if (alive && data && data.options) {
          setTimeControls(data.options);
          // Only once: the second game keeps the choices made for the first.
          if (!chose.current) {
            chose.current = true;
            setChosen(data.default || data.options[0]);
            if (typeof data.default_rated === "boolean") setRated(data.default_rated);
          }
          if (data.me) setMe(data.me);
          setBlocker(data.blocker || null);
        }
      })
      .catch((e) => {
        // Was a bare swallow. A 401 here is the whole reason the lobby could
        // sit there looking usable with a dead session behind it.
        if (alive && e && e.status === 401) setSignedOut(true);
      });
    return () => {
      alive = false;
    };
  }, [stage]);

  const poll = useCallback(async () => {
    try {
      const next = await call("/state");
      setState(next);
      setError(null);
      setSignedOut(false);
    } catch (e) {
      if (e.status === 401) setSignedOut(true);
      else if (e.status === 409) setReconnect(e.message);
      else setError(e.message);
    }
  }, []);

  // A push, so the board does not wait for the next poll. The server says one
  // word -- it moved, or it is over -- and we fetch the position the same way
  // the poll does. It carries no board, no move and no clock by design: this
  // is a live game, where nothing engine-derived may reach the player, and a
  // channel with no game content in it cannot break that rule by accident.
  //
  // The poll below STAYS. A browser or a proxy that cannot hold an open
  // connection then loses speed and nothing else.
  useEffect(() => {
    if (!playing) return undefined;
    let feed;
    try {
      feed = new EventSource(`${API}/coach/play/live/events`, { withCredentials: true });
    } catch (_) {
      return undefined;  // no push; the poll still runs
    }
    feed.addEventListener("message", () => { poll(); });
    feed.addEventListener("error", () => {
      // EventSource reconnects on its own, and the poll covers the gap.
    });
    return () => { try { feed.close(); } catch (_) {} };
  }, [playing, poll]);

  // Poll while there is anything to watch, and stop once the game is over, so
  // a finished board does not keep a timer alive for the rest of the session.
  //
  // This used to clear a stored interval id and null it out, which stopped the
  // poll for the whole session rather than for the finished game: `poll` never
  // changes identity, so the effect that created the interval never ran again.
  // The path that exposes it is the one every player takes -- finish a game,
  // press New game, look for another opponent -- and the search screen then
  // sat there forever, because the pairing it was waiting for only ever
  // arrives on a /state poll. Making the interval's existence a function of
  // whether there is something to watch means it comes back on its own.
  const watching = !(game && game.finished);
  useEffect(() => {
    poll();
    if (!watching) return undefined;
    const id = setInterval(poll, POLL_MS);
    return () => clearInterval(id);
  }, [poll, watching]);

  // A new game means the announcement is owed again, and the board goes back
  // to following the live position rather than staying wherever the last
  // game was left parked.
  const gameId = game ? game.game_id : null;
  useEffect(() => {
    setResultSeen(false);
    setPly(null);
  }, [gameId]);

  // The rating arrives AFTER the result does, and the main poll has already
  // stopped by then.
  //
  // The server learns the game is over from the Lichess game stream, marks it
  // finished, and only then asks /game/export what the game was worth --
  // a network round trip. Any /state answered inside that window is correctly
  // finished and correctly has no rating in it. Since the poll above shuts
  // down on the first finished payload, that empty one used to be the last
  // word the browser ever got, and the rating line simply never appeared.
  //
  // So: keep asking, slower, for a bounded time, and only on a rated game
  // (a casual game has no rating change to wait for).
  const needRating = Boolean(
    game && game.finished && game.rated && game.our_rating == null
  );
  useEffect(() => {
    if (!needRating) {
      setRatingPending(false);
      return undefined;
    }
    setRatingPending(true);
    let alive = true;
    let tries = 0;
    const id = setInterval(async () => {
      tries += 1;
      if (tries > RATING_TRIES) {
        clearInterval(id);
        // Say nothing rather than wait forever. Lichess owns this number and
        // sometimes does not give it to us.
        if (alive) setRatingPending(false);
        return;
      }
      try {
        const next = await call("/state");
        if (alive) setState(next);
      } catch (_) {
        // A failed catch-up costs the rating line and nothing else.
      }
    }, RATING_POLL_MS);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [needRating, gameId]);

  // The game is over, so the seal is lifted and we may ask where the review is.
  //
  // This used to stop after 20 tries at 3s -- about a minute -- and then say
  // "Analysing your game..." for as long as the student stayed, whatever
  // happened afterwards. Measured on Mohit's own game oywlkXd3 (2026-12-23):
  // it ended at 07:53:53 and the first read copy appeared at 07:54:45, so the
  // button lit at roughly fifty-five seconds of a sixty-second budget. The
  // three live games before it took longer than that to be read at all, so
  // their cards would have sat there dead. Giving up on the student is never
  // the right answer while they are still looking at the card: keep asking,
  // slower and slower, and when the wait really is unreasonable say plainly
  // where the review will be instead of spinning forever.
  useEffect(() => {
    if (!game || !game.finished) return;
    let alive = true;
    let timer = null;
    let waited = 0;
    const ask = async () => {
      let data = null;
      try {
        data = await call(`/review/${game.game_id}`);
      } catch (_) {
        data = null;             // a dropped ask is a retry, not an answer
      }
      if (!alive) return;
      if (data) {
        // Forwards only. The server can still answer with a copy that has
        // just arrived and not been read yet; once a student has been told
        // their review is ready, taking it away again is the worst version
        // of this screen.
        setReview((had) => (had && had.ready && !data.ready ? had : data));
        if (data.ready) return;
      }
      if (waited >= REVIEW_STOP_MS) {
        setReview((had) => (had && had.ready ? had : { ...(had || {}), gaveUp: true }));
        return;
      }
      const next = reviewWait(waited);
      waited += next;
      timer = setTimeout(ask, next);
    };
    ask();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [game]);

  // The one thing worth saying about the game they just played, taken from
  // the review that has already been written and checked. Asked for once,
  // and only once the review is ready; a card that cannot find one says
  // nothing rather than reaching for something weaker.
  const [finding, setFinding] = useState(null);
  const askedFor = useRef(null);
  useEffect(() => {
    if (!review || !review.ready || !review.game_id) return undefined;
    if (askedFor.current === review.game_id) return undefined;
    askedFor.current = review.game_id;
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`${API}/coach/decryption/per-move/${review.game_id}`, {
          credentials: "include",
        });
        if (!res.ok) return;
        const data = await res.json();
        if (alive) setFinding(pickFinding(data.captions));
      } catch (_) {
        // the card reads fine without it
      }
    })();
    return () => {
      alive = false;
    };
  }, [review]);

  // Seconds spent searching, so a quiet pool reads as "still looking" rather
  // than "this button does nothing".
  const [waited, setWaited] = useState(0);
  useEffect(() => {
    if (!seeking) {
      setWaited(0);
      return undefined;
    }
    const started = Date.now();
    const tick = setInterval(
      () => setWaited(Math.floor((Date.now() - started) / 1000)),
      1000
    );
    return () => clearInterval(tick);
  }, [seeking]);

  // One flag used to cover every action, moves included, so from the moment a
  // piece was released until the move AND the follow-up poll came back, Draw
  // and Resign were both dead. Mohit hit exactly that in a rated game on
  // 21 Dec. Each action now waits only on itself, and `busy` keeps its old
  // meaning for the seek screen, where there is only one button anyway.
  const [inFlight, setInFlight] = useState({});
  const acting = (path) => Boolean(inFlight[path]);

  const act = async (path, body) => {
    setInFlight((was) => ({ ...was, [path]: true }));
    setBusy(true);
    setActError(null);
    try {
      await call(path, { method: "POST", body: JSON.stringify(body || {}) });
      await poll();
    } catch (e) {
      if (e.status === 409) setReconnect(e.message);
      else setActError(e.message);
    } finally {
      setInFlight((was) => {
        const next = { ...was };
        delete next[path];
        return next;
      });
      setBusy(false);
    }
  };

  // LichessBoard hands us {from, to, ...}; it already promotes to a queen
  // internally, so a promoting move needs the q suffix in the UCI we relay.
  const onBoardMove = (moveData) => {
    // `!game.our_turn` matters more since premove than it did when it was
    // written: the board used to be frozen on the opponent's clock and is now
    // live, so a stray drag there would otherwise have chessground's own
    // check (dist/board.js:216-221, turnColor === piece.color) as the only
    // thing between it and a move sent to Lichess. This is the second lock.
    if (!moveData || !playing || !game.our_turn) return;
    // Nothing may be sent from a position the player has stepped back to.
    // The comment by `shownPly` below used to claim the board itself froze
    // the pieces while browsing; it does not (LichessBoard treats any
    // `movableColor` as interactive, whatever `viewOnly` says), so a drag on
    // move 4 of a live rated game would have been relayed as this move.
    if (ply !== null) return;
    const { from, to } = moveData;
    // The board says whether the move promotes and what the student picked.
    // It used to be worked out here from `moveData.piece`, a field the board
    // has never sent: `promoting` was therefore always false, and a promotion
    // went to Lichess as "e7e8" with no piece on the end -- which is not a
    // legal UCI move, so the promotion was refused and the board sat there.
    const promotion = String(moveData.promotion || "").toLowerCase();
    act("/move", {
      uci: `${from}${to}${"qrbn".includes(promotion) ? promotion : ""}`,
    });
  };

  return {
    timeControls, chosen, setChosen, rated, setRated, me, blocker, signedOut,
    ply, setPly, state, game, seeking, playing, busy, acting, reconnect, review,
    finding,
    error: actError || error,
    resultSeen, setResultSeen, askResign, setAskResign, ratingPending, waited,
    act, onBoardMove,
  };
}

/** What the board shows for this game at this half-move. */
export function boardView(game, ply, setPly) {
  const finished = Boolean(game.finished);
  const ourColor = game.color || "white";
  const { sans, fens } = replay(game.initial_fen, game.moves);
  const livePly = sans.length;
  // Browsing the moves played so far is not outside help -- it is what every
  // chess client, Lichess's own board included, does with the arrow keys. The
  // rule this screen lives under is that nothing may help you CHOOSE a move:
  // no evaluation, no arrow, no hint. Stepping back over your own game is
  // none of those, and `onBoardMove` above refuses to relay anything while
  // you are not on the live position, so a move can never be sent from a
  // past one. (It says so there because the board does NOT freeze the pieces
  // for us, which this comment used to claim.)
  //
  // Following is the default (ply === null), so a new move always brings the
  // board back to the game on its own.
  const shownPly = ply === null ? livePly : Math.min(ply, livePly);
  const shownFen = fens[shownPly] || game.fen;
  // Asking for the newest half-move means "show me the game", not "park me
  // here". On screen the two are the same picture, so a tap on the newest
  // move looked like nothing happened -- and then the board quietly stopped
  // following, with no "Back to the game" button to say so, because the
  // screen still believed it was live. Reported from a real game.
  const seek = (next) => setPly(next >= livePly ? null : next);
  const atLive = shownPly === livePly;

  const taken = capturedFrom(shownFen);
  const ourTaken = ourColor === "white" ? taken.white : taken.black;
  const theirTaken = ourColor === "white" ? taken.black : taken.white;
  const edge = ourColor === "white" ? taken.advantage : -taken.advantage;

  const ourClock = ourColor === "white" ? game.white_time_ms : game.black_time_ms;
  const theirClock = ourColor === "white" ? game.black_time_ms : game.white_time_ms;
  // Whose clock is running is the server's call, not ours: it is the only side
  // that knows whether the stream is still alive and whose turn it is. While we
  // are browsing a finished game, neither clock runs.
  const theirColor = ourColor === "white" ? "black" : "white";
  const ourClockRunning = game.ticking === ourColor;
  const theirClockRunning = game.ticking === theirColor;
  const ourTurn = Boolean(!finished && game.our_turn);

  return {
    sans, livePly, shownPly, shownFen, seek, atLive, ourTaken, theirTaken, edge,
    ourClock, theirClock, ourClockRunning, theirClockRunning, ourTurn,
  };
}
