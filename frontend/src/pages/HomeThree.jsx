/**
 * HOME 3 — Home 1's day and plan, with Home 2's conversation as the coach's
 * message. One page, not two pages side by side (Mohit's master spec, 14 Dec,
 * sections 4-11 and 40-43; scope: chessguru_tasks/HOME2_CONV/
 * combined_home_step1.md, approved by the coordinator).
 *
 * Behind the page-2 gate, like Home 2: /home is not touched by this page, and
 * GET /api/home-3 answers 404 to everyone outside the gate.
 *
 * Everything the page says comes from one answer, GET /api/home-3:
 *   since         what happened since the last visit, from stored games
 *   strip         rating, the student's own goal, what this week works on
 *   ask_goal      goals to offer when none is stored (one question, once)
 *   today         the day's activities for the chosen size (daily plan)
 *   conversation  Home 2's talk, answered through /home-2/talk/answer
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { CheckCircle2, ChevronDown, Circle } from "lucide-react";

import Layout from "@/components/Layout";
import HomeConversation from "@/components/Home/conversation/HomeConversation";
import CoachPlanCard from "@/components/Home/CoachPlanCard";
import LastGameCard from "@/components/Home/LastGameCard";
import { API } from "@/App";
import { playFrom } from "@/lib/coachFile";
import "@/styles/coach-palette.css";

const SIZE_WORDS = { short: "Short", normal: "Normal", long: "Long" };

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

function Tick({ done }) {
  return done
    ? <CheckCircle2 className="mt-1 h-5 w-5 shrink-0 text-emerald-600 dark:text-emerald-400" aria-label="done" />
    : <Circle className="mt-1 h-5 w-5 shrink-0 text-muted-foreground/50" aria-label="not yet" />;
}

/** The one thing to do for an activity: open it, play it, or go to the talk. */
function Go({ task, onOpen, small = false }) {
  const navigate = useNavigate();
  const cls = `${small ? "text-meta" : "text-note"} mt-2 inline-flex font-medium text-primary hover:underline`;
  if (task.done) return null;
  if (task.anchor) {
    return (
      <a href={`#${task.anchor}`} className={cls}
        onClick={(e) => { e.preventDefault(); document.getElementById(task.anchor)?.scrollIntoView({ behavior: "smooth" }); }}>
        Go to the conversation
      </a>
    );
  }
  if (task.action === "play_position" && task.position) {
    return (
      <button type="button" className={cls} onClick={() => { onOpen(task); playFrom(task.position, navigate); }}>
        Play it
      </button>
    );
  }
  if (task.action === "games") {
    return <p className="mt-2 text-meta text-muted-foreground">Ticked when the games reach your account.</p>;
  }
  if (!task.url) return null;
  return (
    <Link to={task.url} onClick={() => onOpen(task)} className={cls}>
      {task.action === "puzzles" ? "Start" : "Open"}
    </Link>
  );
}

function Strip({ strip, askGoal, onGoal }) {
  const [other, setOther] = useState("");
  const parts = [];
  if (strip?.rating) parts.push(<span key="r"><strong className="font-semibold text-foreground">{strip.rating}</strong> now</span>);
  if (strip?.goal) parts.push(<span key="g">aiming for <strong className="font-semibold text-foreground">{strip.goal}</strong></span>);
  if (strip?.working_on) parts.push(<span key="w">working on {strip.working_on}</span>);
  return (
    <div className="mt-5" data-testid="home-three-strip">
      {parts.length > 0 && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-note text-muted-foreground">
          {parts.map((p, i) => (
            <span key={i} className="inline-flex items-center gap-3">
              {/* On a phone the parts wrap onto their own lines, where a
                  leading dot reads as a stray mark. */}
              {i > 0 && <span aria-hidden="true" className="hidden text-muted-foreground/40 sm:inline">·</span>}
              {p}
            </span>
          ))}
        </p>
      )}
      {askGoal?.length > 0 && (
        <div className="mt-4 rounded-card border border-border/70 p-4" data-testid="home-three-goal">
          <p className="text-body text-foreground">Where would you like to be?</p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {askGoal.map((g) => (
              <button key={g} type="button" onClick={() => onGoal(g)}
                className="min-h-[40px] rounded-control border border-border px-3.5 py-1.5 text-note font-medium text-foreground transition-colors hover:border-primary hover:text-primary">
                {g}
              </button>
            ))}
            <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (other) onGoal(other); }}>
              <input value={other} onChange={(e) => setOther(e.target.value.replace(/\D/g, "").slice(0, 4))}
                inputMode="numeric" placeholder="Another" aria-label="Another rating"
                className="min-h-[40px] w-24 rounded-control border border-border bg-transparent px-3 text-note" />
              {other && (
                <button type="submit" className="text-note font-medium text-primary hover:underline">Save</button>
              )}
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

function Today({ today, onSize, onOpen }) {
  // One lesson on the page (tester, 14 Dec): the day's lead activities show;
  // the others fold under "More for today". Older payloads have no `lead`.
  const marked = today.activities.some((a) => "lead" in a);
  const lead = marked ? today.activities.filter((a) => a.lead) : today.activities;
  const more = marked ? today.activities.filter((a) => !a.lead) : [];
  const first = lead.find((a) => !a.done) || more.find((a) => !a.done);
  const navigate = useNavigate();
  const start = () => {
    if (!first) return;
    if (first.anchor) {
      document.getElementById(first.anchor)?.scrollIntoView({ behavior: "smooth" });
      return;
    }
    onOpen(first);
    if (first.action === "play_position" && first.position) playFrom(first.position, navigate);
    else if (first.url) navigate(first.url);
  };
  return (
    <section className="mt-10 rounded-panel border border-border/70 bg-card p-6 shadow-e2 md:p-8" data-testid="home-three-today">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <p className="cg-eyebrow">Today{"’"}s coaching</p>
        <div className="flex items-center gap-1 text-meta text-muted-foreground" data-testid="home-three-size">
          {today.sizes.map((s) => (
            <button key={s} type="button" onClick={() => onSize(s)} aria-pressed={s === today.size}
              className={`min-h-[36px] rounded-full px-3 ${s === today.size ? "bg-muted font-semibold text-foreground" : "hover:text-foreground"}`}>
              {SIZE_WORDS[s] || s}
            </button>
          ))}
        </div>
      </div>

      <ol className="mt-5 divide-y divide-border/50">
        {lead.map((a) => (
          <li key={a.id || a.slot} className="flex items-start gap-3.5 py-4 first:pt-0 last:pb-0" data-testid={`home-three-${a.slot}`}>
            <Tick done={a.done} />
            <div className="min-w-0">
              <p className="cg-eyebrow">{a.label}</p>
              <p className={`mt-1 font-heading text-lead font-semibold leading-snug ${a.done ? "text-muted-foreground" : "text-foreground"}`}>{a.title}</p>
              {!a.done && a.text && <p className="mt-1.5 text-body text-muted-foreground">{a.text}</p>}
              <Go task={a} onOpen={onOpen} />
            </div>
          </li>
        ))}
      </ol>
      {more.length > 0 && (
        <details className="group mt-4 border-t border-border/60 pt-3" data-testid="home-three-more">
          <summary className="flex min-h-[44px] cursor-pointer list-none items-center justify-between text-note font-semibold text-muted-foreground">
            More for today, if you have time
            <ChevronDown className="h-4 w-4 transition-transform group-open:rotate-180" aria-hidden="true" />
          </summary>
          <ol className="mt-2 divide-y divide-border/50">
            {more.map((a) => (
              <li key={a.id || a.slot} className="flex items-start gap-3.5 py-4" data-testid={`home-three-${a.slot}`}>
                <Tick done={a.done} />
                <div className="min-w-0">
                  <p className="cg-eyebrow">{a.label}</p>
                  <p className={`mt-1 font-heading text-body font-semibold leading-snug ${a.done ? "text-muted-foreground" : "text-foreground"}`}>{a.title}</p>
                  <Go task={a} onOpen={onOpen} small />
                </div>
              </li>
            ))}
          </ol>
        </details>
      )}

      {first && (
        <div className="mt-6 flex flex-wrap items-center gap-4 border-t border-border/60 pt-5">
          <button type="button" onClick={start} data-testid="home-three-start"
            className="min-h-[44px] rounded-control bg-primary px-5 py-2.5 text-body font-semibold text-primary-foreground transition-opacity hover:opacity-90">
            Start today{"’"}s coaching
          </button>
          <span className="text-meta text-muted-foreground">You can stop whenever you like.</span>
        </div>
      )}
      {!first && today.activities.length > 0 && (
        <p className="mt-5 text-body text-foreground">Done for today.</p>
      )}
    </section>
  );
}

/** Tells coach memory the talk was really looked at: once, when the board
 *  and the question are on screen (POST /coach/topic-event, type "seen"). The
 *  id is "mine:<game_id>:<ply>", and the move is everything after "mine:". */
function useSeen(conversation, view_as) {
  const ref = useRef(null);
  const sent = useRef("");
  useEffect(() => {
    const node = ref.current;
    const id = conversation?.id || "";
    if (!node || view_as || !conversation?.topic_key || !id.startsWith("mine:") || sent.current === id) return undefined;
    if (typeof IntersectionObserver === "undefined") return undefined;
    const seen = new IntersectionObserver((entries) => {
      if (!entries.some((e) => e.isIntersecting) || sent.current === id) return;
      sent.current = id;
      seen.disconnect();
      post("/coach/topic-event", {
        topic_key: conversation.topic_key, type: "seen", surface: "home_3",
        ref: { kind: "game_move", id: id.slice("mine:".length) },
      });
    }, { threshold: 0.5 });
    seen.observe(node);
    return () => seen.disconnect();
  }, [conversation, view_as]);
  return ref;
}

/** Phone: the reference sections fold away under their names (section 42). */
function Fold({ title, children, testid, startOpen, everywhere = false }) {
  // `everywhere`: folded on desktop too, so its rules stay out of sight until
  // asked for (one lesson per page).
  const ref = useRef(null);
  useEffect(() => { if (ref.current && startOpen) ref.current.open = true; }, [startOpen]);
  return (
    <details ref={ref} className={`group border-t border-border/60 py-4 ${everywhere ? "" : "lg:border-0 lg:py-0"}`} data-testid={testid}>
      <summary className={`flex min-h-[44px] cursor-pointer list-none items-center justify-between text-note font-semibold text-foreground ${everywhere ? "" : "lg:hidden"}`}>
        {title}
        <ChevronDown className="h-4 w-4 transition-transform group-open:rotate-180" aria-hidden="true" />
      </summary>
      <div className="mt-3 lg:mt-0">{children}</div>
    </details>
  );
}

export default function HomeThree({ user }) {
  const [data, setData] = useState(null);
  const [state, setState] = useState("loading");
  const [wide, setWide] = useState(() => typeof window !== "undefined" && window.innerWidth >= 1024);

  useEffect(() => {
    const onResize = () => setWide(window.innerWidth >= 1024);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const load = useCallback(async () => {
    try {
      const res = await fetch(`${API}/home-3?tz=${encodeURIComponent(timeZone())}`, { credentials: "include" });
      if (res.status === 404) { setState("hidden"); return; }
      if (!res.ok) throw new Error(String(res.status));
      setData(await res.json());
      setState("ready");
    } catch {
      setState("failed");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const onSize = async (size) => {
    if (size === data?.today?.size) return;
    if (await post("/home-3/size", { size })) load();
  };
  const onGoal = async (goal) => {
    if (await post("/home-3/goal", { goal: Number(goal) })) load();
  };
  const onOpen = (task) => {
    if (!task?.id || task.action === "puzzles" || task.action === "games") return;
    post("/home-3/tick", { task_id: task.id });
  };

  // Before any early return: hooks run in the same order every render.
  const seenRef = useSeen(data?.conversation, Boolean(data?.view_as));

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
  const today = data?.today;
  return (
    <Layout user={user}>
      <div className="cg-page experience-page" data-testid="home-three">
        <div className="mx-auto max-w-[72rem]">
          {/* Greeting, from what is stored (section 6). */}
          <header className="max-w-[44rem]">
            <p className="font-heading text-title text-foreground">
              {name ? `${timeOfDay()}, ${name}.` : `${timeOfDay()}.`}
            </p>
            {data?.since && (
              <p className="mt-2 text-lead leading-relaxed text-foreground/85" data-testid="home-three-since">{data.since}</p>
            )}
            {state === "ready" && <Strip strip={data.strip} askGoal={data.ask_goal} onGoal={onGoal} />}
          </header>

          {state === "loading" && <p className="mt-10 text-body text-muted-foreground">Getting your coach{"…"}</p>}
          {state === "failed" && (
            <p className="mt-10 text-body text-muted-foreground">
              Your coach isn{"’"}t answering just now.{" "}
              <button type="button" onClick={load} className="font-semibold text-primary underline underline-offset-4">Try again</button>
            </p>
          )}

          {state === "ready" && (
            <div className="flex flex-col">
              {/* Phone: Today, then the message (section 42). Desktop: the
                  message, then Today (section 41, the approved mockup). */}
              <div className="order-1 max-w-[52rem] lg:order-2">
                {data.learn_the_moves !== "instead" && today?.state === "ready" && today.activities?.length > 0 && (
                  <Today today={today} onSize={onSize} onOpen={onOpen} />
                )}
                {data.learn_the_moves === "offer" && today?.state === "ready" && today.activities?.length > 0 && (
                  <p className="mt-4 text-note text-muted-foreground" data-testid="home-three-learn-moves-offer">
                    New to chess?{" "}
                    <Link to="/learn-the-moves" className="font-medium text-primary underline underline-offset-4">Learn how the pieces move</Link>.
                  </p>
                )}
                {(data.learn_the_moves === "instead"
                  || (data.learn_the_moves && !(today?.state === "ready" && today.activities?.length > 0))) && (
                  <section className="mt-10 rounded-panel border border-border/70 bg-card p-6 shadow-e2 md:p-8" data-testid="home-three-learn-moves">
                    <p className="cg-eyebrow">Today{"’"}s coaching</p>
                    <p className="mt-2 font-heading text-lead font-semibold text-foreground">Start with how the pieces move.</p>
                    <Link to="/learn-the-moves"
                      className="mt-4 inline-flex min-h-[44px] items-center rounded-control bg-primary px-5 py-2.5 text-body font-semibold text-primary-foreground transition-opacity hover:opacity-90">
                      Learn the moves
                    </Link>
                  </section>
                )}
                {today?.state && today.state !== "ready" && !data.learn_the_moves && (
                  <p className="mt-10 text-body text-muted-foreground">Your coach is still reading your games. Today{"’"}s coaching appears here when that is done.</p>
                )}
              </div>
              {data.conversation && (
                <section id="coach-message" className="order-2 mt-12 scroll-mt-6 lg:order-1 lg:mt-10" data-testid="home-three-message">
                  <p className="cg-eyebrow">A message from your coach</p>
                  <div ref={seenRef} className="cg-coach-surface mt-2">
                    <HomeConversation talk={data.conversation} answerPath="/home-2/talk/answer" onDone={() => {}} />
                  </div>
                </section>
              )}
            </div>
          )}

          {state === "ready" && (
            <div className="mt-12 space-y-0 lg:space-y-10">
              {/* One lesson per page (coordinator, 2026-12-14): "Before your
                  next game" and the last game's teaching line each named a
                  different habit from the week's step, so they stay off Home 3
                  until they follow that step. */}
              <div className="max-w-[52rem]">
                <Fold title="This week's plan" testid="home-three-week" startOpen={false} everywhere>
                  <CoachPlanCard />
                </Fold>
              </div>
              <Fold title="Your last game" testid="home-three-last-game" startOpen={wide}>
                <LastGameCard withLesson={false} />
              </Fold>
            </div>
          )}
        </div>
      </div>
    </Layout>
  );
}
