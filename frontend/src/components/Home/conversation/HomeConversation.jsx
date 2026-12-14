/**
 * Home as a conversation (COACH_KNOWS_THE_PERSON.md, 10 Dec).
 *
 * Not a page of panels. One column, one thing at a time: the coach says
 * hello, says what it noticed, the board shows a moment from this student's
 * own game, they move or answer in their own words, the coach replies, and
 * the next thing on screen is a board they can play.
 *
 * Four rules this file exists to keep:
 *   - Nothing is in a box. A turn is words, a board, or a question.
 *   - Every word comes from the server. This file writes none of them, so
 *     it cannot say "you panic" where the coach only meant to ask.
 *   - Two moments never sit side by side. The second replaces the first on
 *     the same board, because two boards at once is the panel again.
 *   - It never stops dead. A turn that ends the talk still offers a way on.
 *
 * Turn shapes are the contract agreed with the Home brain (93) and the
 * pressure test (df): say, moment, ask, student, test, error.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import newReviewHref from "../../../lib/newReviewLink";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Link } from "react-router-dom";

import LichessBoard from "@/components/LichessBoard";
import { API } from "@/App";

const EASE = [0.22, 1, 0.36, 1];

/* When each board first became answerable, so a move can report how long it
   took. Keyed by turn id, which is unique within a talk. */
const SHOWN = new Map();

function Turn({ children, anchor, pullUp }) {
  const reduce = useReducedMotion();
  const box = useRef(null);

  /* Only the first turn of a new reply moves the page, and it goes to the
     top. Two reasons, both learned from the pictures: on opening, nothing
     scrolls at all, so the student reads the greeting first; and after they
     answer, what the coach says back is above the board rather than pushed
     off the top by it.
     scrollIntoView is no use for this -- it aligns to the window's edge, and
     on a phone the top edge is underneath the fixed header -- so the header
     is measured and allowed for. */
  useEffect(() => {
    if (!anchor || !box.current) return;
    const GAP = 14;                        // the breath left at either edge
    const head = document.querySelector(".experience-mobile-header");
    const hr = head ? head.getBoundingClientRect() : null;
    const roof = hr && hr.height > 0 ? hr.bottom : 0;
    const ceiling = roof + GAP;
    let delta = box.current.getBoundingClientRect().top - ceiling;
    /* When the page is pulled back up to a redrawn board, the question about
       it is further down the column than it would be under a fresh board. If
       the last of it would fall off the bottom, the board gives up the room
       above it first, and no more than that, so the board is never cut at
       the top. (A short window may still not fit both; the board is capped
       by CSS there.) */
    /* `pullUp` counts the turns on screen, so this runs again as the rest of
       the reply arrives: the question is revealed a beat after the board,
       and the first run cannot see it yet. */
    if (pullUp) {
      const talk = box.current.parentElement;
      const last = talk && talk.lastElementChild;
      if (last) {
        /* The floor is the top of the phone's menu bar, not the bottom of
           the window: the bar is fixed over the page, so a line that clears
           the window can still sit behind it. Same allowance as the header
           above, measured the same way. */
        const bar = document.querySelector(".experience-mobile-nav");
        const br = bar ? bar.getBoundingClientRect() : null;
        const floor = (br && br.height > 0 ? br.top : window.innerHeight) - GAP;
        const over = last.getBoundingClientRect().bottom - delta - floor;
        /* Never more than the breath above it: the board keeps its own top
           edge clear of the header rather than buying room at that cost. */
        if (over > 0) delta += Math.min(over, GAP);
      }
    }
    if (Math.abs(delta) < 3) return;
    window.scrollBy({ top: delta, behavior: reduce ? "auto" : "smooth" });
  }, [anchor, pullUp, reduce]);

  return (
    <motion.div
      ref={box}
      initial={reduce ? false : { opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.45, ease: EASE }}
      className="mt-6 first:mt-0 sm:mt-8"
    >
      {children}
    </motion.div>
  );
}

/* The coach speaking. The mark appears once beside the first line, so a run
   of sentences reads as one person talking rather than a feed. */
function Said({ lines, lead }) {
  return (
    <div className="flex gap-3">
      <img
        src="/chessguru-logo.svg"
        alt=""
        className={`mt-1 h-6 w-6 shrink-0 ${lead ? "" : "invisible"}`}
      />
      <div className="min-w-0 space-y-3">
        {(lines || []).map((line) => (
          <p key={line} className="cg-editorial text-lead leading-relaxed text-foreground">
            {line}
          </p>
        ))}
      </div>
    </div>
  );
}

/* What the student said, in their own words, on their own side. */
function Student({ said }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[80%] rounded-card bg-muted px-4 py-2.5 text-body text-foreground">
        {said}
      </p>
    </div>
  );
}

function Board({ view, canMove, onMove, keyHint, turnId }) {
  useEffect(() => {
    if (canMove && turnId && !SHOWN.has(turnId)) SHOWN.set(turnId, performance.now());
  }, [canMove, turnId]);

  return (
    <div className="cg-talk-board w-full">
      <LichessBoard
        key={keyHint}
        fen={view.fen}
        /* The student's own side, never the side to move: a moment from
           their game is seen the way they saw it. */
        orientation={view.orientation === "black" ? "black" : "white"}
        lastMove={view.last_move || undefined}
        arrows={view.arrows || []}
        vividArrows
        showCoordinates={false}
        edgeCoordinates
        interactive={canMove}
        viewOnly={!canMove}
        showDests={canMove}
        movableColor={canMove ? view.side_to_move : null}
        onMove={canMove ? onMove : undefined}
      />
    </div>
  );
}

/* A moment out of their own game. `note` is the coach's line under the
   board -- the clock and the score in its own words, never ours. */
function Moment({ turn, canMove, onMove }) {
  const [shown, setShown] = useState(0);
  const views = useMemo(() => [turn, ...(turn.alternates || [])], [turn]);
  const view = views[Math.min(shown, views.length - 1)];

  return (
    <div>
      <Board view={view} canMove={canMove} onMove={onMove} turnId={turn.id}
             keyHint={`${turn.id}-${shown}`} />
      {view.note && (
        <p className="mt-3 text-note leading-relaxed text-muted-foreground">{view.note}</p>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2">
        {/* The other moment goes in the same place, not beside it. */}
        {views.map((v, i) =>
          i === shown || !v.switch_label ? null : (
            <button
              key={v.switch_label}
              type="button"
              onClick={() => setShown(i)}
              data-testid="home-talk-switch"
              className="text-note font-medium text-foreground underline underline-offset-4 transition-colors hover:text-primary"
            >
              {v.switch_label}
            </button>
          )
        )}
        {view.href && (
          <Link
            to={newReviewHref(view.href)}
            data-testid="home-talk-open-game"
            className="text-note text-muted-foreground underline underline-offset-4 transition-colors hover:text-foreground"
          >
            Open the game
          </Link>
        )}
      </div>
    </div>
  );
}

/* df's calm-then-clock test (branch calm-then-clock-test, df 10 Dec).
   Two arms, and they are not the same screen. The clock arm runs a visible
   countdown, because the clock is the whole point of it. The calm arm shows
   no clock and no timer of any kind: df's rule, and the reason is that a
   student who feels hurried on the calm arm makes the pair measure nothing.
   The two arms are never served in one talk, so this renders one. */
function Test({ turn, canMove, onMove }) {
  const clock = turn.arm === "clock" ? turn.clock_seconds || null : null;
  const [left, setLeft] = useState(clock);

  useEffect(() => {
    if (!canMove || !clock) return undefined;
    setLeft(clock);
    const tick = setInterval(() => setLeft((n) => (n > 0 ? n - 1 : 0)), 1000);
    return () => clearInterval(tick);
  }, [canMove, clock, turn.id]);

  return (
    <div>
      {clock && (
        <p className="mb-3 text-note font-medium text-foreground" data-testid="home-talk-clock">
          {`0:${String(left ?? 0).padStart(2, "0")}`}
        </p>
      )}
      <Board
        view={{ ...turn, orientation: turn.orientation || turn.side_to_move }}
        canMove={canMove}
        onMove={onMove}
        turnId={turn.id}
        keyHint={turn.id}
      />
      {turn.question && (
        <p className="mt-4 cg-editorial text-lead leading-relaxed text-foreground">
          {turn.question}
        </p>
      )}
    </div>
  );
}

/* The question. Choices are words in a row, never a grid, and there is
   always a place to answer in their own words instead. */
function Ask({ turn, answered, busy, onChoose, onSay }) {
  const [typed, setTyped] = useState("");

  return (
    <div>
      {turn.text && <p className="cg-editorial text-lead leading-relaxed text-foreground">{turn.text}</p>}

      {/* "go": buttons that only lead somewhere (a day with no move to talk
          about names today's step), so there is no answer box under them. */}
      {!answered && turn.input === "go" && (
        <div className="mt-5 flex flex-wrap gap-2.5">
          {(turn.choices || []).filter((c) => c.href).map((choice) => (
            <Link key={choice.id} to={choice.href} data-testid="home-talk-go"
              className="inline-flex min-h-[44px] items-center rounded-control border border-border px-5 py-2.5 text-note font-semibold text-foreground transition-colors hover:border-primary hover:text-primary">
              {choice.label}
            </Link>
          ))}
        </div>
      )}

      {!answered && turn.input === "choice" && (
        <>
          <div className="mt-5 flex flex-wrap gap-2.5">
            {(turn.choices || []).map((choice) => {
              const look =
                "rounded-control border border-border px-4 py-2.5 text-note font-medium text-foreground transition-colors hover:border-primary hover:text-primary disabled:opacity-60";
              /* A choice that leads somewhere else leads there. "Let's play"
                 that posts an answer and gets nothing back is the dead end
                 this page exists to stop. */
              return choice.href ? (
                <Link key={choice.id} to={choice.href} data-testid="home-talk-choice" className={look}>
                  {choice.label}
                </Link>
              ) : (
                <button
                  key={choice.id}
                  type="button"
                  disabled={busy}
                  onClick={() => onChoose(choice)}
                  data-testid="home-talk-choice"
                  className={look}
                >
                  {choice.label}
                </button>
              );
            })}
          </div>
          <form
            className="mt-4 flex items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              const said = typed.trim();
              if (!said) return;
              setTyped("");
              onSay(said);
            }}
          >
            <input
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              disabled={busy}
              data-testid="home-talk-type"
              placeholder="Or say it in your own words"
              className="min-w-0 flex-1 rounded-control border border-border bg-transparent px-4 py-2.5 text-body text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
            />
            <button
              type="submit"
              disabled={busy || !typed.trim()}
              className="rounded-control px-3 py-2.5 text-note font-semibold text-primary disabled:opacity-40"
            >
              Send
            </button>
          </form>
        </>
      )}

      {!answered && turn.input === "move" && turn.move_prompt && (
        <p className="mt-4 text-note text-muted-foreground">{turn.move_prompt}</p>
      )}
    </div>
  );
}

/* What a move on any board sends back. `ms` is measured from the board
   appearing, not from the page loading. */
function played(turn, move) {
  const body = {
    turn_id: turn.id,
    move: `${move.from}${move.to}`,
    move_san: move.san,
    ms: Math.max(0, Math.round(performance.now() - (SHOWN.get(turn.id) ?? performance.now()))),
  };
  if (turn.pair_id) { body.pair_id = turn.pair_id; body.arm = turn.arm; }
  if (turn.puzzle_id) body.puzzle_id = turn.puzzle_id;
  return body;
}

export default function HomeConversation({ talk, answerPath = "/home/conversation/answer",
                                          onFirstTouch, onDone, surface, boardHost }) {
  const [talkTurns, setTurns] = useState(talk?.turns || []);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(null);
  const live = useRef(true);

  useEffect(() => {
    live.current = true;
    return () => { live.current = false; };
  }, []);

  /* Keyed on the talk's id, not on the object. A refetch that returns the
     same talk must not wipe what the student has already said: that is the
     "coming back to the tab starts it over" bug (Game Review, 10 Dec). */
  const talkId = talk?.id;
  useEffect(() => {
    setTurns(talk?.turns || []);
    setFailed(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [talkId]);

  const answer = useCallback(async (body) => {
    if (busy || !talk?.id) return;
    onFirstTouch?.();
    setBusy(true);
    setFailed(null);
    try {
      const res = await fetch(`${API}${answerPath}`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        // `surface`: the page the talk is on, for coach memory's events.
        body: JSON.stringify({ conversation_id: talk.id, ...body, ...(surface ? { surface } : {}) }),
      });
      if (!res.ok) throw new Error(String(res.status));
      const next = await res.json();
      if (!live.current) return;
      /* Answering the same turn twice gives the same reply, so a retry is
         always safe. No turns back means the talk is over for today. */
      if (next?.turns?.length) setTurns((prev) => [...prev, ...next.turns]);
      else onDone?.();
    } catch {
      if (live.current) setFailed(body);
    } finally {
      if (live.current) setBusy(false);
    }
  }, [busy, talk, answerPath, onFirstTouch, onDone, surface]);

  /* Everything above the student's last answer is history; everything below
     it is still open. A moment and the question under it are one unit, so
     the board stays playable while its question is unanswered -- which is
     why this is not simply "the last turn". */
  const liveFrom = useMemo(() => {
    let at = 0;
    (talkTurns || []).forEach((t, i) => { if (t.kind === "student") at = i + 1; });
    return at;
  }, [talkTurns]);

  /* One thing at a time: a new run of turns arrives in sequence rather than
     all at once, because four things landing together is a page again. */
  const [shown, setShown] = useState(1);
  useEffect(() => {
    setShown((n) => Math.max(n, liveFrom + 1));
  }, [liveFrom]);
  useEffect(() => {
    if (shown >= talkTurns.length) return undefined;
    const wait = talkTurns[shown - 1]?.kind === "say" ? 1100 : 800;
    const t = setTimeout(() => setShown((n) => n + 1), wait);
    return () => clearTimeout(t);
  }, [shown, talkTurns]);

  /* The third rule at the top of this file, made available to the coach: a
     later moment may REDRAW the board already on screen instead of adding a
     second one under it. The later turn names the earlier one in `replaces`
     and is then drawn in its place, so the student still sees one board.
     Opt-in -- a talk that sends no `replaces` behaves exactly as before.
     One hop only: the map keeps the last turn that claims a given board. */
  const redrawn = useMemo(() => {
    const by = new Map();
    talkTurns.slice(0, shown).forEach((t, i) => {
      if (t.kind === "moment" && t.replaces) by.set(t.replaces, i);
    });
    return by;
  }, [talkTurns, shown]);

  /* Where the page goes once he has answered. Normally the first line of the
     reply -- but when the reply redraws the board above, it goes back to that
     board instead, because the arrow drawn on it, or the question asked about
     it, IS the reply. Scrolling to the words underneath would leave the board
     off the top of the screen, unseen. */
  const anchorAt = useMemo(() => {
    if (liveFrom <= 0) return -1;
    // With the board drawn beside the talk it never leaves the screen.
    if (boardHost) return liveFrom;
    const redraw = talkTurns.slice(liveFrom, shown)
      .find((t) => t.kind === "moment" && t.replaces);
    const at = redraw ? talkTurns.findIndex((t) => t.id === redraw.replaces) : -1;
    return at >= 0 ? at : liveFrom;
  }, [talkTurns, shown, liveFrom, boardHost]);

  if (!talkTurns.length) return null;

  const turns = talkTurns.slice(0, shown);
  const drawnElsewhere = (t) => t.kind === "moment" && t.replaces
    && turns.some((o) => o.id === t.replaces);
  /* `boardHost` (My Coach, desktop): a place beside the talk where the board
     lives. The latest moment is drawn there and the column keeps only words,
     so there is still one board on screen. Without it nothing changes. */
  let hosted = null;
  if (boardHost) {
    let hostAt = -1;
    turns.forEach((t, i) => { if (t.kind === "moment" && !drawnElsewhere(t)) hostAt = i; });
    if (hostAt >= 0) {
      const t = turns[hostAt];
      const at = redrawn.has(t.id) ? redrawn.get(t.id) : hostAt;
      const live = turns[at] || t;
      hosted = createPortal(
        <div data-testid="home-talk-hosted-board">
          <Moment
            turn={live}
            canMove={at >= liveFrom && live.input === "move" && !busy}
            onMove={(move) => answer(played(live, move))}
          />
        </div>,
        boardHost,
      );
    }
  }

  return (
    <section
      data-testid="home-talk"
      /* No bottom padding of its own: the page and the layout already leave
         208px under the last turn on a phone, which is the room the scroll
         above needs to lift a question clear of the menu bar. Adding more
         only puts an empty screen under the talk. */
      className={`mx-auto max-w-[34rem]${redrawn.size ? " cg-talk-redrawn" : ""}`}
    >
      <AnimatePresence initial={false}>
        {turns.map((turn, i) => {
          const key = turn.id || `${turn.kind}-${i}`;
          const past = i < liveFrom;

          if (turn.kind === "say") {
            const lead = i === 0 || turns[i - 1].kind !== "say";
            return <Turn key={key} anchor={i === anchorAt} pullUp={anchorAt < liveFrom ? turns.length : 0}><Said lines={turn.lines} lead={lead} /></Turn>;
          }
          if (turn.kind === "student") {
            return <Turn key={key} anchor={i === anchorAt} pullUp={anchorAt < liveFrom ? turns.length : 0}><Student said={turn.said} /></Turn>;
          }
          if (turn.kind === "moment") {
            /* Its board is this same position redrawn above; drawing it here
               too is the two-boards-at-once this file forbids. */
            if (drawnElsewhere(turn)) return null;
            /* Whoever last claimed this board is what the board now shows,
               and the move goes to that turn, not to the one it replaced. */
            const at = redrawn.has(turn.id) ? redrawn.get(turn.id) : i;
            const live = turns[at] || turn;
            if (boardHost) return null;  // drawn beside the talk, below
            return (
              <Turn key={key} anchor={i === anchorAt} pullUp={anchorAt < liveFrom ? turns.length : 0}>
                <Moment
                  turn={live}
                  canMove={at >= liveFrom && live.input === "move" && !busy}
                  onMove={(move) => answer(played(live, move))}
                />
              </Turn>
            );
          }
          if (turn.kind === "test") {
            return (
              <Turn key={key} anchor={i === anchorAt} pullUp={anchorAt < liveFrom ? turns.length : 0}>
                <Test
                  turn={turn}
                  canMove={!past && !busy}
                  onMove={(move) => answer(played(turn, move))}
                />
              </Turn>
            );
          }
          if (turn.kind === "ask") {
            return (
              <Turn key={key} anchor={i === anchorAt} pullUp={anchorAt < liveFrom ? turns.length : 0}>
                <Ask
                  turn={turn}
                  answered={past}
                  busy={busy}
                  onChoose={(choice) => answer({ turn_id: turn.id, choice: choice.id })}
                  onSay={(said) => answer({ turn_id: turn.id, said })}
                />
              </Turn>
            );
          }
          return null;
        })}
      </AnimatePresence>
      {hosted}

      {/* Something went wrong on the way to the coach. The student keeps
          their answer and can send it again. */}
      {failed && (
        <Turn>
          <p className="text-note text-muted-foreground">
            That didn{"’"}t reach me.{" "}
            <button
              type="button"
              onClick={() => answer(failed)}
              data-testid="home-talk-retry"
              className="font-semibold text-primary underline underline-offset-4"
            >
              Try again
            </button>
          </p>
        </Turn>
      )}
    </section>
  );
}
