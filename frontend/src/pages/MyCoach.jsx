/**
 * MY COACH — the classroom (chessguru_tasks/HOME_AND_MY_COACH/scope.md,
 * piece 3, approved by the coordinator).
 *
 * Today's activities, one at a time, in order. REFLECT is Home 2's talk,
 * played inside this page with the board on the left; every other step opens
 * its own existing page with `?from=my-coach`, and the layout shows a link
 * back here. Desktop: board left, talk right. Phone: one column.
 *
 * One answer, GET /api/my-coach: the same answer as Home 3 under its own
 * surface name. Answers go to /home-2/talk/answer, ticks to /home-3/tick and
 * the day's size to /home-3/size: one store each, nothing copied.
 *
 * Where the student is (piece 4) is kept on the server, on today's plan:
 * `session: {activity, step, done[]}`, read with the page and written to
 * POST /my-coach/session. A refresh, a second device or "Back to My Coach"
 * opens the same step, and `done` is a set, so nothing is counted twice.
 *
 * A new route beside /home; /home is not touched. Behind the page-2 gate:
 * the server answers 404 outside it.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { CheckCircle2, ChevronLeft, ChevronRight } from "lucide-react";

import Layout from "@/components/Layout";
import HomeConversation from "@/components/Home/conversation/HomeConversation";
import { useTalkMemory } from "@/components/Home/conversation/coachMemory";
import { API } from "@/App";
import { playFrom } from "@/lib/coachFile";
import "@/styles/coach-palette.css";

const SIZE_WORDS = { short: "Short", normal: "Normal", long: "Long" };
const WIDE = "(min-width: 1024px)";
// Rows done by opening them: daily_plan.tick accepts only these.
const TICK_ON_OPEN = ["open", "play_position"];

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

/** The url with `from=my-coach` added, so the page shows the way back. */
export function withFrom(url) {
  if (!url) return url;
  const [path, hash] = url.split("#");
  const joined = `${path}${path.includes("?") ? "&" : "?"}from=my-coach`;
  return hash !== undefined ? `${joined}#${hash}` : joined;
}

/** Today's steps in order: the lead activities, then the rest. */
export function stepsOf(today) {
  const all = today?.activities || [];
  const marked = all.some((a) => "lead" in a);
  if (!marked) return all;
  return [...all.filter((a) => a.lead), ...all.filter((a) => !a.lead)];
}

const keyOf = (a) => a?.id || a?.slot || "";

function useWide() {
  const read = () => typeof window !== "undefined" && Boolean(window.matchMedia?.(WIDE)?.matches);
  const [wide, setWide] = useState(read);
  useEffect(() => {
    const q = window.matchMedia?.(WIDE);
    if (!q?.addEventListener) return undefined;
    const follow = () => setWide(q.matches);
    follow();
    q.addEventListener("change", follow);
    return () => q.removeEventListener("change", follow);
  }, []);
  return wide;
}

function Progress({ steps, at, onPick, isDone }) {
  return (
    <ol className="mt-4 flex items-center gap-2" aria-label="Today's steps" data-testid="my-coach-progress">
      {steps.map((s, i) => (
        <li key={keyOf(s) || i}>
          <button type="button" onClick={() => onPick(i)} aria-current={i === at ? "step" : undefined}
            aria-label={`${i + 1}. ${s.label || ""}${isDone(s) ? ", done" : ""}`}
            className={`block h-2 rounded-full transition-all ${i === at ? "w-8 bg-primary" : isDone(s) ? "w-4 bg-emerald-500/70" : "w-4 bg-muted-foreground/25 hover:bg-muted-foreground/40"}`} />
        </li>
      ))}
    </ol>
  );
}

/** A step that lives on another page: what it is, and one way to open it. */
function Card({ task, onOpen }) {
  const navigate = useNavigate();
  const go = () => {
    onOpen(task);
    if (task.action === "play_position" && task.position) {
      playFrom(task.position, (url) => navigate(withFrom(url)), task.practice_url);
    } else if (task.url) {
      navigate(withFrom(task.url));
    }
  };
  const canOpen = (task.action === "play_position" && task.position) || (task.url && task.action !== "games");
  return (
    <section className="rounded-panel border border-border/70 bg-card p-6 shadow-e2 md:p-8" data-testid={`my-coach-card-${task.slot}`}>
      <p className="font-heading text-title font-semibold leading-snug text-foreground">{task.title}</p>
      {task.text && <p className="mt-3 text-body text-muted-foreground">{task.text}</p>}
      {task.done && (
        <p className="mt-4 flex items-center gap-2 text-note text-emerald-700 dark:text-emerald-400">
          <CheckCircle2 className="h-4 w-4" aria-hidden="true" /> Done today
        </p>
      )}
      {task.action === "games" && !task.done && (
        <p className="mt-4 text-meta text-muted-foreground">Ticked when the games reach your account.</p>
      )}
      {canOpen && (
        <button type="button" onClick={go} data-testid="my-coach-open"
          className="mt-6 inline-flex min-h-[44px] items-center rounded-control bg-primary px-5 py-2.5 text-body font-semibold text-primary-foreground transition-opacity hover:opacity-90">
          {task.done ? "Open again" : task.action === "play_position" ? "Play it" : task.action === "puzzles" ? "Start" : "Open"}
        </button>
      )}
    </section>
  );
}

export default function MyCoach({ user }) {
  const [data, setData] = useState(null);
  const [state, setState] = useState("loading");
  const [at, setAt] = useState(null);
  const [host, setHost] = useState(null);
  const wide = useWide();

  const load = useCallback(async () => {
    try {
      const res = await fetch(`${API}/my-coach?tz=${encodeURIComponent(timeZone())}`, { credentials: "include" });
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
  const talk = data?.conversation;
  const [session, setSession] = useState(null);
  useEffect(() => { setSession(data?.session || null); }, [data]);
  const finished = useMemo(() => new Set(session?.done || []), [session]);
  const isDone = useCallback((s) => Boolean(s?.done) || finished.has(keyOf(s)), [finished]);

  // A talk answered before this visit comes back with the answer in it.
  const [talked, setTalked] = useState(false);
  useEffect(() => {
    setTalked((talk?.turns || []).some((t) => t.kind === "student"));
  }, [talk]);

  // Where to start: where the student left off, else the first step not done.
  useEffect(() => {
    if (!steps.length) return;
    setAt((now) => {
      if (now !== null && now < steps.length) return now;
      // From the server's answer itself: the session state is set a render later.
      const saved = data?.session || {};
      const back = steps.findIndex((s) => keyOf(s) === saved.activity);
      if (back >= 0) return back;
      const before = new Set(saved.done || []);
      const open = steps.findIndex((s) => !s.done && !before.has(keyOf(s)));
      return open >= 0 ? open : 0;
    });
  }, [steps, data]);

  /* Tell the server where the student is. Saying it twice changes nothing,
     so a lost answer is simply sent again next time. View-as stores nothing. */
  const remember = useCallback(async (activity, done) => {
    if (data?.view_as || !activity) return;
    try {
      const res = await fetch(`${API}/my-coach/session`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ activity, ...(done ? { done } : {}), tz: timeZone() }),
      });
      if (res.ok) setSession((await res.json()).session || null);
    } catch { /* the step still changes on screen */ }
  }, [data]);

  const go = (i, done) => {
    setAt(i);
    remember(keyOf(steps[i]), done);
    window.scrollTo({ top: 0 });
  };

  const [seenRef, onFirstTouch, skipTalk] = useTalkMemory(talk, Boolean(data?.view_as), "my_coach");
  const touched = () => { setTalked(true); onFirstTouch(); };

  const onOpen = (task) => {
    skipTalk();
    // Opening is doing, for a step that is done by opening it. Puzzles and
    // games are done from their proof, and Apply when its game ends
    // (piece 6), so for those only where he is gets saved.
    // The same rule as the server's tick (daily_plan.tick): a class, puzzles
    // and games are done from their own proof.
    const ticks = Boolean(task?.id) && !task.anchor && TICK_ON_OPEN.includes(task.action)
      && task.ticks !== "game_end";
    remember(keyOf(task), ticks ? keyOf(task) : undefined);
    if (ticks) post("/home-3/tick", { task_id: task.id });
  };
  const onSize = async (size) => {
    if (size === today?.size) return;
    if (await post("/home-3/size", { size })) { setAt(null); load(); }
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

  const step = at !== null ? steps[at] : null;
  const onTalk = Boolean(step?.anchor && talk);
  const last = at !== null && at >= steps.length - 1;

  return (
    <Layout user={user}>
      <div className="cg-page experience-page" data-testid="my-coach">
        <div className="mx-auto max-w-[76rem]">
          <header className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="cg-eyebrow">My Coach</p>
              {step && (
                <p className="mt-1 font-heading text-lead font-semibold text-foreground" data-testid="my-coach-step-label">
                  {onTalk ? "Reflect" : step.label}
                  <span className="ml-2 font-normal text-muted-foreground">{at + 1} of {steps.length}</span>
                </p>
              )}
              {steps.length > 1 && <Progress steps={steps} at={at} onPick={(i) => go(i)} isDone={isDone} />}
            </div>
            {today?.sizes?.length > 0 && (
              <div className="flex items-center gap-1 text-meta text-muted-foreground" data-testid="my-coach-size">
                {today.sizes.map((s) => (
                  <button key={s} type="button" onClick={() => onSize(s)} aria-pressed={s === today.size}
                    className={`min-h-[36px] rounded-full px-3 ${s === today.size ? "bg-muted font-semibold text-foreground" : "hover:text-foreground"}`}>
                    {SIZE_WORDS[s] || s}
                  </button>
                ))}
              </div>
            )}
          </header>

          {state === "loading" && <p className="mt-10 text-body text-muted-foreground">Getting your coach{"…"}</p>}
          {state === "failed" && (
            <p className="mt-10 text-body text-muted-foreground">
              Your coach isn{"’"}t answering just now.{" "}
              <button type="button" onClick={load} className="font-semibold text-primary underline underline-offset-4">Try again</button>
            </p>
          )}
          {state === "ready" && !steps.length && (
            <p className="mt-10 text-body text-muted-foreground" data-testid="my-coach-empty">
              {data?.learn_the_moves
                ? <>Start with how the pieces move. <Link to="/learn-the-moves" className="font-medium text-primary underline underline-offset-4">Learn the moves</Link>.</>
                : "Your coach is still reading your games. Today’s coaching appears here when that is done."}
            </p>
          )}

          {state === "ready" && steps.length > 0 && (
            <div className="mt-8">
              {/* The talk stays mounted while other steps show, so going back
                  to it keeps what was said, and the coach memory hears "seen"
                  only once it is really on screen. */}
              {talk && steps.some((s) => s.anchor) && (
                <div data-testid="my-coach-reflect" aria-hidden={!onTalk || undefined}
                  className={!onTalk ? "hidden" : wide ? "grid grid-cols-[53fr_47fr] items-start gap-10" : "block"}>
                  {wide && (
                    <div ref={setHost} className="cg-coach-surface cg-my-coach-board sticky top-6" data-testid="my-coach-board" />
                  )}
                  <div ref={seenRef} className="cg-coach-surface">
                    <HomeConversation talk={talk} answerPath="/home-2/talk/answer" surface="my_coach"
                      boardHost={wide ? host : null} onFirstTouch={touched} onDone={() => {}} />
                  </div>
                </div>
              )}
              {step && !onTalk && (
                <div className="max-w-[44rem]"><Card task={{ ...step, done: isDone(step) }} onOpen={onOpen} /></div>
              )}

              <nav className="mt-10 flex items-center justify-between gap-4 border-t border-border/60 pt-5" aria-label="Steps">
                {at > 0 ? (
                  <button type="button" onClick={() => go(at - 1)} data-testid="my-coach-previous"
                    className="inline-flex min-h-[44px] items-center gap-1.5 rounded-control px-3 text-note font-medium text-muted-foreground hover:text-foreground">
                    <ChevronLeft className="h-4 w-4" aria-hidden="true" /> Previous
                  </button>
                ) : <span />}
                {!last ? (
                  <button type="button" data-testid="my-coach-next"
                    onClick={() => {
                      if (onTalk) skipTalk();
                      // The talk is finished once he has answered in it.
                      go(at + 1, onTalk && talked ? keyOf(step) : undefined);
                    }}
                    className="inline-flex min-h-[44px] items-center gap-1.5 rounded-control border border-border px-5 text-note font-semibold text-foreground transition-colors hover:border-primary hover:text-primary">
                    Next activity <ChevronRight className="h-4 w-4" aria-hidden="true" />
                  </button>
                ) : (
                  <span className="text-note text-muted-foreground" data-testid="my-coach-last">
                    {steps.every(isDone) ? "Done for today." : "That is everything for today."}
                  </span>
                )}
              </nav>
            </div>
          )}
        </div>
      </div>
    </Layout>
  );
}
