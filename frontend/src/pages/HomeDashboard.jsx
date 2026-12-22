/**
 * HOME DASHBOARD (chessguru_tasks/HOME_AND_MY_COACH/scope.md, piece 5;
 * re-laid out after Mohit's mockup, 22 Dec: "Home is the coach's reception
 * room").
 *
 * Desktop, two columns:
 *   Your coach (the reading + one button)    | Our current focus
 *   Today's session (Short / Normal / Long)  | Ask your coach
 *   Watch with Coach (a game ready to watch) | Before your next game (Play)
 *   Your learning plan, folded, full width
 * Phone, one column: coach, today, focus, ask, next game, watch, plan.
 *
 * One primary button on the page: "Start today's session", which opens My
 * Coach at the first step not done. Watch and Play are secondary.
 *
 * Every sentence about the student comes from the server, never from here:
 *   coach      home_dashboard.coach_reading: the week's lead objective (the
 *              same one the day's steps come from) and, as its reason, what
 *              the student told the coach about how it goes wrong.
 *   since      home_three.since_line, plus the watchlist rows whose verdict
 *              passed carry_verdict's rules (`shows`), so "going better" is
 *              said only where the week line would say it.
 *   watch      GET /coach/watch/games: the newest game ready to watch.
 *   reading    behind COACH_READING_CARD: when a model has read about ten of
 *              his whole games and every fact checked out, the coach card
 *              speaks the reading's words, and its teaching moment is a board
 *              he answers here (POST /home-dashboard/reading/answer: the
 *              engine judges the move, the reading's own lines answer).
 *
 * A new route beside /home; /home is not touched. Behind the page-2 gate:
 * the server answers 404 outside it.
 */
import { Suspense, lazy, useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight, Brain, CheckCircle2, ChevronDown, ChevronRight, History, Lightbulb, MessageCircle,
  Play, Sparkles, Swords, Target,
} from "lucide-react";

import Layout from "@/components/Layout";
import LichessBoard from "@/components/LichessBoard";
import CoachPlanCard from "@/components/Home/CoachPlanCard";
import AskYourCoach from "@/components/Home/AskYourCoach";
import { API } from "@/App";
import "@/styles/home-dashboard.css";

const WatchOverlay = lazy(() => import("@/components/review/WatchWithCoach")
  .then((m) => ({ default: m.WatchOverlay })));

const SIZE_WORDS = { short: "Short", normal: "Normal", long: "Long" };
// My Coach's key for the step to open (pages/MyCoach.jsx, AT_KEY).
const MY_COACH_AT = "my_coach_at";
const PWC = "/play-with-coach-2";
const SLOT_ICON = { fix: Target, develop: Brain, new: Lightbulb, look_back: History, play: Swords, reflect: MessageCircle };
const CARD = "rounded-card border border-border bg-card p-5 shadow-e1 sm:p-6";
const SECOND_BUTTON = "inline-flex min-h-[44px] items-center gap-2 rounded-card border border-primary px-5 py-2.5 text-body font-semibold text-primary transition-colors hover:bg-primary hover:text-primary-foreground";

function timeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch {
    return "";
  }
}

function timeOfDay() {
  const h = new Date().getHours();
  if (h < 5) return "Up late";
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
}

function firstNameOf(user) {
  const raw = user?.display_name || user?.name || user?.email?.split("@")[0] || "";
  const first = raw.split(/[\s._-]/).filter(Boolean)[0] || "";
  return first.length <= 12 ? first.charAt(0).toUpperCase() + first.slice(1).toLowerCase() : "";
}

async function post(path, body) {
  try {
    const res = await fetch(`${API}${path}`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, tz: timeZone() }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

const keyOf = (a) => a?.id || a?.slot || "";

/** Today's steps in My Coach's order: the lead activities, then the rest. */
export function stepsOf(today) {
  const all = today?.activities || [];
  if (!all.some((a) => "lead" in a)) return all;
  return [...all.filter((a) => a.lead), ...all.filter((a) => !a.lead)];
}

/** "start", "continue" or "done", from the day's own ticks. No session store
 *  exists yet, so "continue" means some steps are done and some are not. */
export function dayState(steps) {
  const done = steps.filter((s) => s.done).length;
  if (!steps.length || done === 0) return "start";
  return done === steps.length ? "done" : "continue";
}

/** The game to offer on Home: the newest one ready to watch with at least one
 *  stop (the list comes newest first), else null. */
export function gameToWatch(games) {
  return (games || []).find((g) => g.state === "ready" && !g.old_rules && (g.stops || 0) > 0) || null;
}

/** "14 Dec" from a PGN date ("2026.12.14") or a stored time; "" if unreadable. */
export function dayOf(value) {
  const raw = String(value || "").trim();
  const iso = /^\d{4}\.\d{2}\.\d{2}$/.test(raw) ? raw.replace(/\./g, "-") : raw;
  const d = new Date(iso);
  return raw && !Number.isNaN(d.getTime())
    ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })
    : "";
}

/** Where "Play with Coach" goes: today's Apply row when it opens the coach
 *  (its url carries the lesson and the row, so the game's end ticks it),
 *  else the coach on its own. */
export function playUrl(steps) {
  const row = (steps || []).find((s) => s.slot === "play" && !s.done
    && typeof s.url === "string" && s.url.startsWith(PWC));
  return row?.url || PWC;
}

function RatingCard({ strip, askGoal, onGoal }) {
  const [other, setOther] = useState("");
  const rating = strip?.rating;
  const goal = strip?.goal;
  if (!rating && !goal && !askGoal?.length) return null;
  const toGo = rating && goal && goal > rating ? goal - rating : null;
  return (
    <section className="rounded-card border border-border bg-card px-4 py-3 shadow-e1" data-testid="home-dash-rating">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        {rating && (
          <div>
            <p className="text-meta text-muted-foreground">Your rating</p>
            <p className="hd-title text-lead font-semibold text-foreground">{rating}</p>
          </div>
        )}
        {rating && goal && <ArrowRight className="h-4 w-4 text-muted-foreground" aria-hidden="true" />}
        {goal && (
          <div>
            <p className="text-meta text-muted-foreground">Your goal</p>
            <p className="hd-title text-lead font-semibold text-foreground">{goal}</p>
          </div>
        )}
        {toGo && (
          <span className="ml-auto rounded-full bg-muted px-3 py-1 text-note font-semibold text-primary" data-testid="home-dash-to-go">
            {toGo} to go
          </span>
        )}
      </div>
      {askGoal?.length > 0 && (
        <div className={rating ? "mt-3 border-t border-border pt-3" : ""} data-testid="home-dash-goal">
          <p className="text-body text-foreground">Where would you like to be?</p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {askGoal.map((g) => (
              <button key={g} type="button" onClick={() => onGoal(g)}
                className="min-h-[40px] rounded-full border border-border px-4 py-1.5 text-note font-semibold text-foreground transition-colors hover:border-primary hover:text-primary">
                {g}
              </button>
            ))}
            <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (other) onGoal(other); }}>
              <input value={other} onChange={(e) => setOther(e.target.value.replace(/\D/g, "").slice(0, 4))}
                inputMode="numeric" placeholder="Another" aria-label="Another rating"
                className="min-h-[40px] w-24 rounded-full border border-border bg-transparent px-3 text-note" />
              {other && <button type="submit" className="text-note font-semibold text-primary hover:underline">Save</button>}
            </form>
          </div>
        </div>
      )}
    </section>
  );
}

/** Since we last met: the since line, and the watched topics whose verdict
 *  passed carry_verdict's rules. Nothing when neither is there. */
function Since({ since, wins }) {
  if (!since && !wins.length) return null;
  return (
    <div className="mt-5 border-t border-border pt-4" data-testid="home-dash-since">
      <p className="hd-eyebrow">Since we last met</p>
      {since && <p className="mt-1.5 text-body text-foreground">{since}</p>}
      {wins.length > 0 && (
        <ul className="mt-2 space-y-1.5">
          {wins.map((w) => (
            <li key={w.key} className="flex items-start gap-2 text-note text-foreground" data-testid="home-dash-since-item">
              {w.shows === "applied"
                ? <Sparkles className="hd-gold mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                : <History className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />}
              <span><span className="font-semibold">{w.title}.</span> {w.line}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The reading's teaching moment: the position from his game, the coach's
 *  question, and the coach's answer once he moves. One more try after a
 *  wrong move; then the better move and the one question to carry. */
export function ReadingTalk({ reading }) {
  const [attempt, setAttempt] = useState(1);
  const [reply, setReply] = useState(null);
  const [busy, setBusy] = useState(false);
  const [boardKey, setBoardKey] = useState(0);
  // A habit lesson: his question first, then the board (coordinator, 22 Dec).
  const habit = reading.lesson === "habit";
  const [draft, setDraft] = useState("");
  const [question, setQuestion] = useState(habit ? "" : null);
  const done = Boolean(reply?.done);
  const side = reading.orientation === "black" ? "black" : "white";
  const canMove = !done && !busy && (!habit || Boolean(question));

  const onMove = useCallback(async (move) => {
    if (busy || done || !move?.san) return;
    setBusy(true);
    try {
      const res = await fetch(`${API}/home-dashboard/reading/answer`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ san: move.san, attempt, ...(question ? { question } : {}) }),
      });
      if (!res.ok) throw new Error(String(res.status));
      const out = await res.json();
      setReply(out);
      if (!out.done) setAttempt(2);
    } catch {
      setReply({ failed: true });
    } finally {
      setBusy(false);
      // Back to the position: for the second try, or to look at it again.
      setBoardKey((k) => k + 1);
    }
  }, [attempt, busy, done, question]);

  return (
    <div className="mt-5" id="coach-reading" data-testid="home-dash-reading">
      <div className="mx-auto w-full max-w-[22rem] sm:mx-0">
        <LichessBoard
          key={boardKey}
          fen={reading.fen}
          orientation={side}
          showCoordinates={false}
          edgeCoordinates
          interactive={canMove}
          viewOnly={!canMove}
          showDests={canMove}
          movableColor={canMove ? side : null}
          onMove={canMove ? onMove : undefined}
        />
      </div>
      {reading.note && <p className="mt-2 text-note text-muted-foreground" data-testid="home-dash-reading-note">{reading.note}</p>}
      {reading.question && !done && (
        <p className="mt-3 text-body font-semibold text-foreground" data-testid="home-dash-reading-question">{reading.question}</p>
      )}
      {habit && !question && (
        <form className="mt-3" data-testid="home-dash-reading-ask"
          onSubmit={(e) => { e.preventDefault(); if (draft.trim()) setQuestion(draft.trim()); }}>
          <label htmlFor="reading-question" className="text-note text-foreground">{reading.ask}</label>
          <div className="mt-2 flex flex-col gap-2 sm:flex-row">
            <input id="reading-question" type="text" value={draft} maxLength={200}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Type your question"
              className="min-h-[44px] flex-1 rounded-control border border-border bg-background px-3 text-body text-foreground" />
            <button type="submit" disabled={!draft.trim()}
              className="min-h-[44px] rounded-card bg-primary px-4 text-note font-semibold text-primary-foreground disabled:opacity-50">
              Now play your move
            </button>
          </div>
          <button type="button" onClick={() => setQuestion("I am not sure")}
            className="mt-2 text-note font-semibold text-primary underline underline-offset-4">
            I am not sure
          </button>
        </form>
      )}
      {habit && question && !reply && (
        <p className="mt-3 text-note text-muted-foreground" data-testid="home-dash-reading-yours">
          Your question: {"\u201c"}{question}{"\u201d"} Now play your move on the board.
        </p>
      )}
      {busy && <p className="mt-3 text-note text-muted-foreground">Your coach is looking at your move{"…"}</p>}
      {reply?.failed && (
        <p className="mt-3 text-note text-muted-foreground" data-testid="home-dash-reading-failed">
          Your coach could not read that move just now. Try it again.
        </p>
      )}
      {reply && !reply.failed && (
        <div className="mt-3 space-y-2" data-testid="home-dash-reading-reply">
          {reply.your_question && <p className="text-note text-muted-foreground">Your question: {"\u201c"}{reply.your_question}{"\u201d"}</p>}
          {reply.say && <p className="text-body text-foreground">{reply.say}</p>}
          {reply.check && <p className="text-note text-muted-foreground">{reply.check}</p>}
          {!reply.done && <p className="text-note font-semibold text-foreground">Have one more try.</p>}
          {reply.done && !reply.good && reply.best_san && (
            <p className="text-note text-foreground" data-testid="home-dash-reading-best">The move I was looking for is {reply.best_san}.</p>
          )}
          {reply.done && reply.takeaway && (
            <p className="text-body font-semibold text-foreground" data-testid="home-dash-reading-takeaway">
              For your next game: {reply.takeaway}
            </p>
          )}
        </div>
      )}
      {reading.letter && (
        <details className="mt-4" data-testid="home-dash-letter">
          <summary className="cursor-pointer text-note font-semibold text-primary">Read my letter about your games</summary>
          <p className="mt-2 whitespace-pre-line text-note leading-relaxed text-foreground/85">{reading.letter}</p>
        </details>
      )}
    </div>
  );
}

/** Your coach: the reading, one button, and what changed since last time. */
function CoachCard({ coach, reading, since, wins, showSince, hasDay, state, building, onStart, className }) {
  const headline = coach?.headline
    || (building ? "I am still reading your games." : hasDay ? "Today’s coaching is ready." : null);
  return (
    <section className={`${CARD} ${className}`} data-testid="home-dash-coach">
      <p className="hd-label">Your coach</p>
      {headline && (
        <h2 className="hd-title mt-2 text-title font-semibold leading-tight text-foreground" data-testid="home-dash-headline">
          {headline}
        </h2>
      )}
      {coach?.body && (
        <p className="mt-3 max-w-[42rem] text-body leading-relaxed text-foreground/85" data-testid="home-dash-body">{coach.body}</p>
      )}
      {reading?.fen && <ReadingTalk reading={reading} />}
      {hasDay && (state === "done" ? (
        <p className="mt-5 text-body font-semibold text-foreground" data-testid="home-dash-done">
          Done for today.{" "}
          <button type="button" onClick={onStart} className="text-note font-semibold text-primary underline underline-offset-4">
            Open My Coach
          </button>
        </p>
      ) : (
        <button type="button" onClick={onStart} data-testid="home-dash-start"
          className="mt-5 inline-flex min-h-[48px] items-center gap-2 rounded-card bg-primary px-6 py-3 text-body font-semibold text-primary-foreground shadow-e1 transition-opacity hover:opacity-90">
          {state === "continue" ? "Continue today’s session" : "Start today’s session"}
          <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </button>
      ))}
      {showSince && <Since since={since} wins={wins} />}
    </section>
  );
}

function Row({ task, onOpen }) {
  const Icon = SLOT_ICON[task.slot] || Target;
  return (
    <li>
      <button type="button" onClick={() => onOpen(task)} data-testid={`home-dash-${task.slot}`}
        className="group flex w-full items-center gap-3 rounded-control border border-border px-3 py-3 text-left transition-colors hover:border-primary/50 sm:px-4">
        <span className="hd-icon flex h-10 w-10 shrink-0 items-center justify-center rounded-control">
          {task.done
            ? <CheckCircle2 className="h-5 w-5" aria-label="done" />
            : <Icon className="h-5 w-5" aria-hidden="true" />}
        </span>
        <span className="min-w-0 flex-1">
          <span className={`block text-body font-semibold leading-snug ${task.done ? "text-muted-foreground" : "text-foreground"}`}>
            {task.title}
          </span>
          {!task.done && task.text && <span className="mt-0.5 block text-note text-muted-foreground">{task.text}</span>}
        </span>
        <ChevronRight className="h-5 w-5 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
      </button>
    </li>
  );
}

function Today({ today, steps, onSize, onOpen, offerLearn, className }) {
  return (
    <section className={`${CARD} ${className}`} data-testid="home-dash-today" id="today">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="hd-title text-lead font-semibold text-foreground">Today{"’"}s session</h2>
        <div className="flex items-center gap-1 rounded-full border border-border bg-background p-1" role="group" aria-label="How long today" data-testid="home-dash-size">
          {today.sizes.map((s) => (
            <button key={s} type="button" onClick={() => onSize(s)} aria-pressed={s === today.size}
              className={`min-h-[34px] rounded-full px-3.5 text-note font-semibold transition-colors ${s === today.size ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"}`}>
              {SIZE_WORDS[s] || s}
            </button>
          ))}
        </div>
      </div>
      <ol className="mt-4 space-y-2.5">
        {steps.map((a) => <Row key={keyOf(a)} task={a} onOpen={onOpen} />)}
      </ol>
      {offerLearn && (
        <p className="mt-4 text-note text-muted-foreground" data-testid="home-dash-learn-moves-offer">
          New to chess?{" "}
          <Link to="/learn-the-moves" className="font-semibold text-primary underline underline-offset-4">Learn how the pieces move</Link>.
        </p>
      )}
    </section>
  );
}

function FocusCard({ focus, since, wins, className }) {
  return (
    <section className={`${CARD} ${className}`} data-testid="home-dash-focus">
      <h2 className="hd-title text-lead font-semibold text-foreground">Our current focus</h2>
      <div className="mt-4 rounded-card bg-muted/60 p-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <p className="text-body font-semibold text-foreground" data-testid="home-dash-focus-title">{focus.title}</p>
          {focus.status && (
            <span className="rounded-full bg-card px-2.5 py-0.5 text-meta font-semibold text-primary">{focus.status}</span>
          )}
        </div>
        {focus.line && (
          <p className="mt-3 border-t border-border pt-3 text-note text-muted-foreground" data-testid="home-dash-focus-line">
            {focus.line}
          </p>
        )}
      </div>
      <Since since={since} wins={wins} />
    </section>
  );
}

function NextGameCard({ clock, focusTitle, href, onPlan, className }) {
  const keep = focusTitle ? `${focusTitle.charAt(0).toLowerCase()}${focusTitle.slice(1)}` : "";
  return (
    <section className={`${CARD} ${className}`} data-testid="home-dash-next-game">
      <h2 className="hd-title text-lead font-semibold text-foreground">Before your next game</h2>
      {clock?.headline ? (
        <>
          <p className="mt-2 text-body text-foreground">{clock.headline}</p>
          {clock.detail && <p className="mt-1 text-note text-muted-foreground">{clock.detail}</p>}
        </>
      ) : (
        <p className="mt-2 text-body text-foreground">
          {keep ? `In your next game, remember our focus: ${keep}.` : "In your next game, use what we are working on."}
        </p>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-3">
        <Link to={href} data-testid="home-dash-play" className={SECOND_BUTTON}>
          <Swords className="h-4 w-4" aria-hidden="true" /> Play with Coach
        </Link>
        <button type="button" onClick={onPlan} data-testid="home-dash-plan-link"
          className="text-note font-semibold text-primary underline underline-offset-4">
          View my learning plan
        </button>
      </div>
    </section>
  );
}

function WatchCard({ games, onWatch, className }) {
  if (!games?.length) return null;
  const game = gameToWatch(games);
  const when = game ? dayOf(game.played_at) : "";
  return (
    <section className={`${CARD} ${className}`} data-testid="home-dash-watch">
      <h2 className="hd-title text-lead font-semibold text-foreground">Watch a game with your coach</h2>
      {game ? (
        <>
          <p className="mt-2 text-body text-foreground" data-testid="home-dash-watch-game">
            Your game against {game.opponent || "your opponent"}{when ? `, ${when}` : ""}.
          </p>
          <p className="mt-1 text-note text-muted-foreground">
            Your coach plays it back and stops at each mistake, yours and theirs.
          </p>
        </>
      ) : (
        <p className="mt-2 text-body text-foreground">
          Your coach can play any of your games back and stop at each mistake.
        </p>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-3">
        {game && (
          <button type="button" onClick={() => onWatch(game)} data-testid="home-dash-watch-open" className={SECOND_BUTTON}>
            <Play className="h-4 w-4 fill-current" aria-hidden="true" /> Watch with Coach
          </button>
        )}
        <Link to="/watch" className="text-note font-semibold text-primary underline underline-offset-4">
          {game ? "All your games" : "Choose a game"}
        </Link>
      </div>
    </section>
  );
}

function PlanFold({ open, setOpen, watchlist, className }) {
  return (
    <details className={`group rounded-card border border-border bg-card ${className}`} data-testid="home-dash-week"
      id="learning-plan" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="flex min-h-[56px] cursor-pointer list-none items-center gap-3 px-5 sm:px-6">
        <span className="hd-icon flex h-8 w-8 shrink-0 items-center justify-center rounded-control">
          <Target className="h-4 w-4" aria-hidden="true" />
        </span>
        <span className="hd-title flex-1 text-body font-semibold text-foreground sm:text-lead">Your learning plan</span>
        <ChevronDown className="h-5 w-5 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden="true" />
      </summary>
      <div className="border-t border-border px-5 py-4 sm:px-6">
        <CoachPlanCard oneStep flush />
        {watchlist?.length > 0 && (
          <div className="mt-6" data-testid="home-dash-watchlist">
            <p className="hd-eyebrow">What your coach is watching</p>
            <ul className="mt-2 divide-y divide-border">
              {watchlist.map((w) => (
                <li key={w.key} className="py-3 first:pt-1 last:pb-0">
                  <p className="text-body font-semibold text-foreground">{w.title}</p>
                  <p className="mt-0.5 text-note text-muted-foreground">{w.line}</p>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </details>
  );
}

export default function HomeDashboard({ user }) {
  const [data, setData] = useState(null);
  const [state, setState] = useState("loading");
  const [games, setGames] = useState(null);
  const [watching, setWatching] = useState(null);
  const [planOpen, setPlanOpen] = useState(false);
  const navigate = useNavigate();

  const load = useCallback(async () => {
    try {
      const res = await fetch(`${API}/home-dashboard?tz=${encodeURIComponent(timeZone())}`, { credentials: "include" });
      if (res.status === 404) { setState("hidden"); return; }
      if (!res.ok) throw new Error(String(res.status));
      setData(await res.json());
      setState("ready");
    } catch {
      setState("failed");
    }
  }, []);

  // The games to watch: their own endpoint, so a slow list never holds the
  // page. Off for the account, or unread: no card.
  const loadGames = useCallback(async () => {
    try {
      const res = await fetch(`${API}/coach/watch/games`, { credentials: "include" });
      if (!res.ok) return;
      const body = await res.json();
      setGames(body?.games || []);
    } catch { /* no card */ }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (state === "ready") loadGames(); }, [state, loadGames]);

  const today = data?.today;
  const steps = useMemo(() => stepsOf(today), [today]);

  const onSize = async (size) => {
    if (size === today?.size) return;
    if (await post("/home-3/size", { size })) load();
  };
  const onGoal = async (goal) => {
    if (await post("/home-3/goal", { goal: Number(goal) })) load();
  };
  // My Coach opens at the step its key names; it ticks the step there.
  const openAt = (task) => {
    try {
      if (task) sessionStorage.setItem(MY_COACH_AT, keyOf(task));
      else sessionStorage.removeItem(MY_COACH_AT);
    } catch { /* private mode */ }
    navigate("/my-coach");
  };
  const onStart = () => openAt(steps.find((s) => !s.done) || null);
  const showPlan = () => {
    setPlanOpen(true);
    setTimeout(() => document.getElementById("learning-plan")?.scrollIntoView?.({ behavior: "smooth", block: "start" }), 0);
  };

  if (state === "hidden") {
    return (
      <Layout user={user}>
        <div className="cg-page mx-auto max-w-[34rem] py-16">
          <p className="text-body text-muted-foreground">
            There{"’"}s nothing here. <Link to="/home" className="text-primary underline underline-offset-4">Go to Home</Link>.
          </p>
        </div>
      </Layout>
    );
  }

  const name = firstNameOf(user);
  const hasDay = today?.state === "ready" && steps.length > 0;
  const building = Boolean(today?.state && today.state !== "ready");
  const learn = data?.learn_the_moves;
  const coach = data?.coach || null;
  // The focus card already says what this week showed for its own topic.
  const wins = (data?.watchlist || []).filter((w) => w.shows && w.title !== coach?.focus?.title);
  const showToday = learn !== "instead" && hasDay;

  return (
    <Layout user={user}>
      <div className="cg-home-dash" data-testid="home-dashboard">
        <div className="hd-panel mx-auto max-w-[76rem] rounded-panel px-3 py-5 sm:px-8 sm:py-8">
          <header className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
            <div>
              <h1 className="hd-title text-title font-semibold text-foreground sm:text-display">
                {name ? `${timeOfDay()}, ${name}` : timeOfDay()}
              </h1>
              <p className="mt-1 text-body text-muted-foreground">Your coaching journey</p>
            </div>
            {state === "ready" && <RatingCard strip={data.strip} askGoal={data.ask_goal} onGoal={onGoal} />}
          </header>

          {state === "loading" && <p className="mt-8 text-body text-muted-foreground">Getting your coach{"…"}</p>}
          {state === "failed" && (
            <p className="mt-8 text-body text-muted-foreground">
              Your coach isn{"’"}t answering just now.{" "}
              <button type="button" onClick={load} className="font-semibold text-primary underline underline-offset-4">Try again</button>
            </p>
          )}

          {state === "ready" && (
            <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)] lg:gap-5">
              <CoachCard coach={coach} reading={data.reading} since={data.since} wins={wins} showSince={!coach?.focus} hasDay={showToday} state={dayState(steps)}
                building={building && !learn} onStart={onStart} className="lg:col-start-1 lg:row-start-1" />

              {showToday && (
                <Today today={today} steps={steps} onSize={onSize} onOpen={openAt} offerLearn={learn === "offer"}
                  className="lg:col-start-1 lg:row-start-2" />
              )}
              {(learn === "instead" || (learn && !hasDay)) && (
                <section className={`${CARD} lg:col-start-1 lg:row-start-2`} data-testid="home-dash-learn-moves">
                  <h2 className="hd-title text-lead font-semibold text-foreground">Today{"’"}s session</h2>
                  <p className="mt-2 text-body text-foreground">Start with how the pieces move.</p>
                  <Link to="/learn-the-moves"
                    className="mt-4 inline-flex min-h-[48px] items-center rounded-card bg-primary px-5 py-3 text-body font-semibold text-primary-foreground transition-opacity hover:opacity-90">
                    Learn the moves
                  </Link>
                </section>
              )}

              {coach?.focus && <FocusCard focus={coach.focus} since={data.since} wins={wins} className="lg:col-start-2 lg:row-start-1" />}

              <section className={`${CARD} lg:col-start-2 lg:row-start-2`} data-testid="home-dash-ask">
                <AskYourCoach />
              </section>

              <NextGameCard clock={data.clock_advice} focusTitle={coach?.focus?.title} href={playUrl(steps)}
                onPlan={showPlan} className="lg:col-start-2 lg:row-start-3" />

              <WatchCard games={games} onWatch={setWatching} className="lg:col-start-1 lg:row-start-3" />

              <PlanFold open={planOpen} setOpen={setPlanOpen} watchlist={data.watchlist}
                className="lg:col-span-2 lg:row-start-4" />
            </div>
          )}
        </div>
      </div>
      {watching && createPortal(
        <Suspense fallback={null}>
          <WatchOverlay gameId={watching.game_id} userColor={watching.user_color} backLabel="Back to Home"
            onClose={() => { setWatching(null); loadGames(); }} />
        </Suspense>,
        document.body,
      )}
    </Layout>
  );
}
