/**
 * DayCard — today's tasks (docs/daily_coach_plan_scope.md).
 *
 * Fix from this week's plan, one new thing, a look back at something learned
 * a few days ago, and something to play. The server fixes the list when his
 * day starts (in his own time zone) and ticks puzzle and game tasks from their
 * proof; a task that is done by opening it is ticked when he opens it. The
 * week row shows the days he did his work and never counts the others.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { CheckCircle2, Circle, CircleDot } from "lucide-react";

import { API } from "@/App";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { playFrom, useCoachFile } from "@/lib/coachFile";

const SLOT_WORDS = { fix: "Fix", new: "New", look_back: "Look back", develop: "Develop", play: "Play" };
const SIZE_WORDS = { short: "Short", normal: "Normal", long: "Long" };
// Same pace as lib/coachFile.js, which the plan card below uses.
const POLL_MS = 6000;
const MAX_POLLS = 10;

function timeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch {
    return "";
  }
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

function Tick({ done }) {
  return done
    ? <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600 dark:text-emerald-400" aria-label="done" />
    : <Circle className="mt-0.5 h-5 w-5 shrink-0 text-muted-foreground/60" aria-label="not yet" />;
}

function WeekDot({ state }) {
  if (state === "done") return <CheckCircle2 className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-label="done" />;
  if (state === "part") return <CircleDot className="h-4 w-4 text-primary" aria-label="part done" />;
  return <Circle className="h-4 w-4 text-muted-foreground/40" aria-label="" />;
}

function TaskAction({ task, onOpen }) {
  const navigate = useNavigate();
  if (task.done) return null;
  if (task.action === "play_position" && task.position) {
    return (
      <button type="button" onClick={() => { onOpen(task); playFrom(task.position, navigate); }}
        className="mt-2 inline-flex text-note font-medium text-primary hover:underline">
        Play it
      </button>
    );
  }
  if (task.action === "games") {
    return <p className="mt-2 text-meta text-muted-foreground">Ticked when the games reach your account.</p>;
  }
  if (!task.url) return null;
  // A FIX row after a wrong answer: the idea's lesson first, then a fresh
  // position from his games (daily_plan.pick_fix, reason fix_after_wrong).
  if (task.lesson?.url && task.lesson.url !== task.url) {
    return (
      <span className="mt-2 inline-flex flex-wrap gap-x-4 gap-y-1">
        <Link to={task.lesson.url} data-testid="day-task-lesson"
          className="text-note font-medium text-primary hover:underline">
          Learn the idea first
        </Link>
        <Link to={task.url} onClick={() => onOpen(task)}
          className="text-note font-medium text-primary hover:underline">
          Then find it in your game
        </Link>
      </span>
    );
  }
  const label = task.action === "puzzles" ? (task.count > 1 ? "Start" : "Solve") : "Open";
  return (
    <Link to={task.url} onClick={() => onOpen(task)}
      className="mt-2 inline-flex text-note font-medium text-primary hover:underline">
      {label}
    </Link>
  );
}

/** `onStage(stage)`: the day's stage once loaded ("rules" while he is still
 *  learning how the pieces move, "first_game", or null), so Home can hide
 *  what a student in that stage cannot use yet. */
export default function DayCard({ flush = false, onStage }) {
  const [data, setData] = useState(null);
  // The same file CoachPlanCard reads, from the shared cache, so the two
  // cannot disagree about whether there is a plan below.
  const file = useCoachFile();
  const planHasSteps = (file?.plan?.steps?.length || 0) > 0;
  const viewed = useRef(false);
  const stageRef = useRef(onStage);
  stageRef.current = onStage;

  const load = useCallback(async () => {
    try {
      const res = await fetch(`${API}/daily-plan?tz=${encodeURIComponent(timeZone())}`, { credentials: "include" });
      if (!res.ok) { stageRef.current?.(null); return null; }
      const body = await res.json();
      setData(body);
      return body;
    } catch {
      /* Home renders without the day card. */
      stageRef.current?.(null);
      return null;
    }
  }, []);

  // The day is picked from the coach file. While that file is first built
  // (a new student, or every student once after a schema bump) the server
  // answers "building"; read again the way lib/coachFile.js does, so the
  // rows appear on this visit instead of the next one.
  useEffect(() => {
    let alive = true;
    let polls = 0;
    let timer = null;
    const run = async () => {
      const body = await load();
      if (alive && body?.enabled && body.state === "building" && polls < MAX_POLLS) {
        polls += 1;
        timer = setTimeout(run, POLL_MS);
      }
    };
    run();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [load]);
  useEffect(() => {
    if (data && stageRef.current) stageRef.current(data.stage || null);
  }, [data]);

  // Exposure: the day card was on screen, with how much of it was done
  // (docs/coaching_intelligence_scope.md, 1a).
  useEffect(() => {
    if (viewed.current || !data?.enabled || data.state !== "ready" || !data.tasks?.length) return;
    viewed.current = true;
    track(ANALYTICS_EVENTS.DAY_CARD_VIEWED, {
      surface: "home", type: data.size, total_items: data.tasks.length,
      position_index: data.tasks.filter((t) => t.done).length, status: data.all_done ? "done" : "open",
    });
  }, [data]);

  const panel = flush
    ? "mb-7 border-b border-border/60 pb-7"
    : "mb-10 rounded-panel border border-border/70 bg-card p-6 shadow-e2 md:p-8";

  if (data?.enabled && data.state === "building") {
    return (
      <section data-testid="day-card-building" className={panel}>
        <p className="cg-eyebrow">Today</p>
        <p className="mt-3 text-body text-muted-foreground">Your coach is picking today's work. This takes a moment the first time.</p>
      </section>
    );
  }
  if (!data?.enabled || data.state !== "ready" || !data.tasks?.length) return null;

  const onOpen = (task) => {
    track(ANALYTICS_EVENTS.DAY_TASK_OPENED, { content_kind: task.slot, type: task.kind, action_kind: task.action });
    // Ticked by proof, not by opening (a First Steps class: a finished session).
    // "Find the better move": a guess on the board (ticks: "attempt").
    // Develop: done by his answers on the page (ticks: "answers").
    // An AI lesson: done when he finishes it (ticks: "finished").
    if (task.action === "puzzles" || task.action === "games" || task.action === "class"
        || task.ticks === "attempt" || task.ticks === "answers" || task.ticks === "finished") return;
    setData((d) => ({ ...d, tasks: d.tasks.map((t) => (t.id === task.id ? { ...t, done: true } : t)) }));
    post("/daily-plan/tick", { task_id: task.id }).then((ok) => {
      if (!ok) setData((d) => ({ ...d, tasks: d.tasks.map((t) => (t.id === task.id ? { ...t, done: false } : t)) }));
    });
  };
  const onSize = async (size) => {
    if (size === data.size) return;
    track(ANALYTICS_EVENTS.DAY_SIZE_CHANGED, { type: size });
    if (await post("/daily-plan/size", { size })) load();
  };

  return (
    <section
      data-testid="day-card"
      /* `flush` drops this card's own panel so Home can print Today and
         the plan as ONE card. Two identical panels read as two separate
         to-do lists that partly repeat each other, and the player has to
         work out whether doing one ticks the other. The hairline below is
         owned here so it never appears without Today above it. */
      className={panel}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <div>
          <p className="cg-eyebrow">{data.all_done ? "Today · done" : "Today"}</p>
          {/* A First Steps class is not a step of the plan below.

              And the line only speaks when there IS a plan below with steps
              in it. A student with no analysed game still gets these rows,
              because New and Develop are picked at his level and need no
              games, so he read "From step one of your plan, below." directly
              above "Your coach needs a game before he can make you a plan."
              (CoachPlanCard's no_games box). The same held while the file was
              still being built. The rows are the coach's pick for today
              either way; it is this line that promised a plan he does not
              have. */}
          {flush && planHasSteps && !data.tasks.some((t) => t.kind === "steps") && (
            <p className="mt-1 text-meta text-muted-foreground">From step one of your plan, below.</p>
          )}
        </div>
        <div className="flex items-center gap-1 text-meta text-muted-foreground" data-testid="day-card-size">
          <span>Your day:</span>
          {data.sizes.map((s) => (
            <button key={s} type="button" onClick={() => onSize(s)}
              className={`rounded-full px-2 py-0.5 ${s === data.size ? "bg-muted font-semibold text-foreground" : "hover:text-foreground"}`}>
              {SIZE_WORDS[s] || s}
            </button>
          ))}
        </div>
      </div>

      {data.all_done && (
        <p className="mt-3 text-body text-foreground" data-testid="day-card-done">
          Done for today. Tomorrow: something new, and the next step from your games.
        </p>
      )}

      <ol className="mt-5 divide-y divide-border/50">
        {data.tasks.map((task) => (
          <li key={task.id} className="flex items-start gap-3.5 py-4 first:pt-0 last:pb-0" data-testid={`day-task-${task.slot}`}>
            <Tick done={task.done} />
            <div className="min-w-0">
              <p className="cg-eyebrow">{SLOT_WORDS[task.slot] || task.slot}</p>
              <p className={`mt-1 font-heading text-lead font-semibold leading-snug ${task.done ? "text-muted-foreground" : "text-foreground"}`}>{task.title}</p>
              {!task.done && <p className="mt-1.5 text-body text-muted-foreground">{task.text}</p>}
              <TaskAction task={task} onOpen={onOpen} />
            </div>
          </li>
        ))}
      </ol>

      <div className="mt-6 flex flex-wrap items-center gap-4 border-t border-border/60 pt-4" data-testid="day-card-week">
        <span className="text-meta text-muted-foreground">This week</span>
        {data.week.map((w) => (
          <span key={w.day} className={`inline-flex items-center gap-1 text-meta ${w.today ? "font-semibold text-foreground" : "text-muted-foreground"}`}>
            {w.label} <WeekDot state={w.state} />
          </span>
        ))}
      </div>
    </section>
  );
}
