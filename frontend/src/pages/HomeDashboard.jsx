/**
 * HOME DASHBOARD (chessguru_tasks/HOME_AND_MY_COACH/scope.md, piece 5).
 *
 * Home 1 as a dashboard: the greeting, rating and goal, today's coaching
 * with Short / Normal / Long, and one button into My Coach, where the talk
 * lives. Below, folded: this week's focus, before your next game, and what
 * the coach is watching. Colours and type from the brief, sections 43-45
 * (styles/home-dashboard.css); layout after ref_home_desktop.png and
 * ref_home_mobile.png.
 *
 * One answer, GET /api/home-dashboard: Home 3's answer under its own surface,
 * without the talk. Size and goal go to Home 3's endpoints: one store each.
 * A row, or the button, opens My Coach at that step (My Coach's own
 * "where the student was" key), so My Coach knows which step was chosen.
 *
 * A new route beside /home; /home is not touched. Behind the page-2 gate:
 * the server answers 404 outside it.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight, CheckCircle2, ChevronDown, ChevronRight, Clock3, Eye, History,
  Lightbulb, MessageCircle, Swords, Target,
} from "lucide-react";

import Layout from "@/components/Layout";
import CoachPlanCard from "@/components/Home/CoachPlanCard";
import { API } from "@/App";
import "@/styles/home-dashboard.css";

const SIZE_WORDS = { short: "Short", normal: "Normal", long: "Long" };
// My Coach's key for the step to open (pages/MyCoach.jsx, AT_KEY).
const MY_COACH_AT = "my_coach_at";
const SLOT_ICON = { fix: Target, new: Lightbulb, look_back: History, play: Swords, reflect: MessageCircle };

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

function RatingCard({ strip, askGoal, onGoal }) {
  const [other, setOther] = useState("");
  const rating = strip?.rating;
  const goal = strip?.goal;
  if (!rating && !goal && !askGoal?.length) return null;
  const toGo = rating && goal && goal > rating ? goal - rating : null;
  return (
    <section className="mt-6 rounded-card border border-border bg-card p-4 shadow-e1 sm:p-5" data-testid="home-dash-rating">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        {rating && (
          <div>
            <p className="text-note text-muted-foreground">Your rating</p>
            <p className="hd-title text-title font-semibold text-foreground">{rating}</p>
          </div>
        )}
        {rating && goal && <ArrowRight className="h-4 w-4 text-muted-foreground" aria-hidden="true" />}
        {goal && (
          <div>
            <p className="text-note text-muted-foreground">Your goal</p>
            <p className="hd-title text-title font-semibold text-foreground">{goal}</p>
          </div>
        )}
        {toGo && (
          <span className="ml-auto rounded-full bg-muted px-3 py-1 text-note font-semibold text-primary" data-testid="home-dash-to-go">
            {toGo} to go
          </span>
        )}
      </div>
      {askGoal?.length > 0 && (
        <div className={rating ? "mt-4 border-t border-border pt-4" : ""} data-testid="home-dash-goal">
          <p className="text-body text-foreground">Where would you like to be?</p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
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

function Row({ task, onOpen }) {
  const Icon = SLOT_ICON[task.slot] || Target;
  return (
    <li>
      <button type="button" onClick={() => onOpen(task)} data-testid={`home-dash-${task.slot}`}
        className="group flex w-full items-start gap-3 py-4 text-left">
        <span className="hd-icon mt-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-control">
          {task.done
            ? <CheckCircle2 className="h-5 w-5" aria-label="done" />
            : <Icon className="h-5 w-5" aria-hidden="true" />}
        </span>
        <span className="min-w-0 flex-1">
          <span className="hd-label block">{task.label}</span>
          <span className={`mt-0.5 block text-body font-semibold leading-snug ${task.done ? "text-muted-foreground" : "text-foreground"}`}>
            {task.title}
          </span>
          {!task.done && task.text && <span className="mt-1 block text-note text-muted-foreground">{task.text}</span>}
        </span>
        <ChevronRight className="mt-3 h-5 w-5 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
      </button>
    </li>
  );
}

function Today({ today, steps, onSize, onOpen, onStart }) {
  const state = dayState(steps);
  return (
    <section className="mt-4 rounded-card border border-border bg-card p-4 shadow-e1 sm:p-6" data-testid="home-dash-today">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="hd-title text-lead font-semibold text-foreground">Today{"’"}s coaching</h2>
        <div className="flex items-center gap-1 rounded-full bg-muted p-1" role="group" aria-label="How long today" data-testid="home-dash-size">
          {today.sizes.map((s) => (
            <button key={s} type="button" onClick={() => onSize(s)} aria-pressed={s === today.size}
              className={`min-h-[36px] rounded-full px-3.5 text-note font-semibold transition-colors ${s === today.size ? "bg-card text-foreground shadow-e1" : "text-muted-foreground hover:text-foreground"}`}>
              {SIZE_WORDS[s] || s}
            </button>
          ))}
        </div>
      </div>
      <ol className="mt-2 divide-y divide-border">
        {steps.map((a) => <Row key={keyOf(a)} task={a} onOpen={onOpen} />)}
      </ol>
      {state === "done" ? (
        <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-border pt-4">
          <p className="text-body font-semibold text-foreground" data-testid="home-dash-done">Done for today.</p>
          <button type="button" onClick={onStart} className="text-note font-semibold text-primary hover:underline">
            Open My Coach
          </button>
        </div>
      ) : (
        <button type="button" onClick={onStart} data-testid="home-dash-start"
          className="mt-3 min-h-[48px] w-full rounded-card bg-primary px-5 py-3 text-body font-semibold text-primary-foreground transition-opacity hover:opacity-90">
          {state === "continue" ? "Continue today’s coaching" : "Start today’s coaching"}
        </button>
      )}
    </section>
  );
}

function Fold({ title, icon: Icon, children, testid }) {
  return (
    <details className="group rounded-card border border-border bg-card" data-testid={testid}>
      <summary className="flex min-h-[56px] cursor-pointer list-none items-center gap-3 px-4 sm:px-6">
        <span className="hd-icon flex h-8 w-8 shrink-0 items-center justify-center rounded-control">
          <Icon className="h-4 w-4" aria-hidden="true" />
        </span>
        <span className="hd-title flex-1 text-body sm:text-lead font-semibold text-foreground">{title}</span>
        <ChevronDown className="h-5 w-5 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden="true" />
      </summary>
      <div className="border-t border-border px-4 py-4 sm:px-6">{children}</div>
    </details>
  );
}

export default function HomeDashboard({ user }) {
  const [data, setData] = useState(null);
  const [state, setState] = useState("loading");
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

  useEffect(() => { load(); }, [load]);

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
  const learn = data?.learn_the_moves;
  return (
    <Layout user={user}>
      <div className="cg-home-dash" data-testid="home-dashboard">
        <div className="hd-panel mx-auto max-w-[48rem] rounded-panel px-3 py-5 sm:px-8 sm:py-8">
          <header>
            <p className="hd-eyebrow">Your personal chess coach</p>
            <h1 className="hd-title mt-3 text-title font-semibold text-foreground sm:text-display">
              {name ? `${timeOfDay()}, ${name}.` : `${timeOfDay()}.`}
            </h1>
            {data?.since && (
              <p className="mt-2 text-body leading-relaxed text-foreground/85 sm:text-lead" data-testid="home-dash-since">{data.since}</p>
            )}
            {data?.strip?.working_on && (
              <p className="mt-1 text-note text-muted-foreground sm:text-body" data-testid="home-dash-working-on">
                This week we are working on {data.strip.working_on}.
              </p>
            )}
          </header>

          {state === "loading" && <p className="mt-8 text-body text-muted-foreground">Getting your coach{"…"}</p>}
          {state === "failed" && (
            <p className="mt-8 text-body text-muted-foreground">
              Your coach isn{"’"}t answering just now.{" "}
              <button type="button" onClick={load} className="font-semibold text-primary underline underline-offset-4">Try again</button>
            </p>
          )}

          {state === "ready" && (
            <>
              <RatingCard strip={data.strip} askGoal={data.ask_goal} onGoal={onGoal} />

              {learn !== "instead" && hasDay && (
                <Today today={today} steps={steps} onSize={onSize} onOpen={openAt} onStart={onStart} />
              )}
              {learn === "offer" && hasDay && (
                <p className="mt-3 text-note text-muted-foreground" data-testid="home-dash-learn-moves-offer">
                  New to chess?{" "}
                  <Link to="/learn-the-moves" className="font-semibold text-primary underline underline-offset-4">Learn how the pieces move</Link>.
                </p>
              )}
              {(learn === "instead" || (learn && !hasDay)) && (
                <section className="mt-4 rounded-card border border-border bg-card p-5 sm:p-6" data-testid="home-dash-learn-moves">
                  <h2 className="hd-title text-lead font-semibold text-foreground">Today{"’"}s coaching</h2>
                  <p className="mt-2 text-body text-foreground">Start with how the pieces move.</p>
                  <Link to="/learn-the-moves"
                    className="mt-4 inline-flex min-h-[48px] items-center rounded-card bg-primary px-5 py-3 text-body font-semibold text-primary-foreground transition-opacity hover:opacity-90">
                    Learn the moves
                  </Link>
                </section>
              )}
              {today?.state && today.state !== "ready" && !learn && (
                <p className="mt-6 text-body text-muted-foreground">Your coach is still reading your games. Today{"’"}s coaching appears here when that is done.</p>
              )}

              <div className="mt-6 space-y-3">
                <Fold title={"This week’s focus"} icon={Target} testid="home-dash-week">
                  <CoachPlanCard oneStep flush />
                </Fold>
                {data.clock_advice?.headline && (
                  <Fold title="Before your next game" icon={Clock3} testid="home-dash-next-game">
                    <p className="text-body font-semibold text-foreground">{data.clock_advice.headline}</p>
                    {data.clock_advice.detail && <p className="mt-1 text-body text-muted-foreground">{data.clock_advice.detail}</p>}
                  </Fold>
                )}
                {data.watchlist?.length > 0 && (
                  <Fold title="What your coach is watching" icon={Eye} testid="home-dash-watchlist">
                    <ul className="divide-y divide-border">
                      {data.watchlist.map((w) => (
                        <li key={w.key} className="py-3 first:pt-0 last:pb-0">
                          <p className="text-body font-semibold text-foreground">{w.title}</p>
                          <p className="mt-0.5 text-note text-muted-foreground">{w.line}</p>
                        </li>
                      ))}
                    </ul>
                  </Fold>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </Layout>
  );
}
