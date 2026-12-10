/**
 * /home — the student's coaching room (spec part B).
 *
 * One call fills it: GET /api/home/coach (HOME_contract.md, owned by the
 * Home brain). The page decides nothing about chess or about the student:
 * every sentence on it arrives ready to print, and anything the coach has
 * nothing to say about is simply absent -- no empty cards, no filler.
 *
 * The order is the brief's: who is here and what the coach has read, then
 * the one thing to do now, done HERE on a real board when it can be, then
 * what we are working on, then the smaller things.
 *
 * Three rules worth keeping in sight while editing this file:
 *   - Pick the view by `teach.type`, never by `stage`. A beginner who has
 *     played a game is "ready" and still gets a lesson.
 *   - If the call fails, greet by the time of day and show the way out. An
 *     error once made a student with a history look brand new; it must not
 *     do that again.
 *   - Never interrupt a student who is in the middle of the board.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import {
  ArrowRight,
  BookOpen,
  Eye,
  Gamepad2,
  GraduationCap,
  Moon,
  PlayCircle,
  Puzzle,
  Sparkles,
  Swords,
} from "lucide-react";

import Layout from "@/components/Layout";
import ChessLoader from "@/components/ChessLoader";
import LichessBoard from "@/components/LichessBoard";
import CoachChat from "@/components/coach-play/CoachChat";
import CoachLesson from "@/components/Home/coach/CoachLesson";
import CoachMoment from "@/components/Home/coach/CoachMoment";
import HomeConversation from "@/components/Home/conversation/HomeConversation";
import { Focus, More, News, Noticed } from "@/components/Home/coach/HomeAside";
import { API } from "@/App";
import "@/styles/coach-palette.css";

const EASE = [0.22, 1, 0.36, 1];
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

/* The tab was away this long before we ask the coach again. */
const STALE_MS = 30_000;
/* The coach is still thinking: ask once more, then leave it alone. */
const UPDATING_MS = 15_000;

/* `kind` picks an icon and nothing else -- the words are the coach's. */
const KIND_ICON = {
  lesson: GraduationCap,
  position: Eye,
  practice: Puzzle,
  review: BookOpen,
  play: Gamepad2,
  watch: Eye,
  opening: Swords,
  rest: Moon,
};

/* Only used when the coach could not be reached at all. */
function timeOfDayGreeting() {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning.";
  if (hour < 18) return "Good afternoon.";
  return "Good evening.";
}

const FALLBACK_LINKS = [
  { key: "understand", label: "Understand my chess", href: "/progress" },
  { key: "teach", label: "Teach me something", href: "/learn" },
  { key: "challenge", label: "Challenge me", href: "/training" },
  { key: "talk", label: "Talk to my coach", href: null },
];

export default function HomePageNew({ user }) {
  const navigate = useNavigate();
  const reduce = useReducedMotion();

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);

  /* How the coach tells "opened" from "finished": the id of the thing the
     student has already touched. Declared here because `engagedRef` below
     is derived from it. */
  const openedRef = useRef(null);

  /* True while the student is answering on the board. Nothing may swap the
     page under them while this is true. */
  const engagedRef = useRef(false);
  /* A talk counts as engaged from the moment it is on screen, not from the
     first tap. Game Review, 10 Dec: coming back to the tab after half a
     minute started the talk over, because a conversation has no `teach` and
     the reload ran. Nothing may swap the page under a talk in progress. */
  engagedRef.current =
    Boolean(data?.conversation)
    || (Boolean(openedRef.current) && Boolean(data?.teach));
  const hiddenAtRef = useRef(0);
  const updatingRef = useRef(false);

  const load = useCallback(async ({ keepBoard = false } = {}) => {
    try {
      const res = await fetch(`${API}/home/coach`, { credentials: "include" });
      if (!res.ok) throw new Error(String(res.status));
      const next = await res.json();
      setData(next);
      setFailed(false);
      if (!keepBoard) openedRef.current = null;
      return next;
    } catch {
      setFailed(true);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  /* The coach is finishing its thinking in the background. Ask once more,
     and only when the student is not in the middle of the board. */
  useEffect(() => {
    if (!data?.updating || updatingRef.current) return undefined;
    updatingRef.current = true;
    const timer = setTimeout(() => {
      if (!engagedRef.current) load({ keepBoard: false });
    }, UPDATING_MS);
    return () => clearTimeout(timer);
  }, [data?.updating, load]);

  /* Back from another tab after a while: the coach may have read a new game. */
  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState === "hidden") {
        hiddenAtRef.current = Date.now();
        return;
      }
      const away = Date.now() - hiddenAtRef.current;
      if (hiddenAtRef.current && away >= STALE_MS && !engagedRef.current) load();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [load]);

  const doNext = data?.do_next || null;
  const teach = data?.teach || null;
  /* The coach talking (COACH_KNOWS_THE_PERSON.md). When it has something to
     say, that IS the page: no greeting block above it, no column beside it,
     no links under it. One thing at a time. */
  const talk = data?.conversation || null;
  const [talkDone, setTalkDone] = useState(false);

  /* Sent once, not waited on: the student should never watch a spinner to
     start. */
  const markOpened = useCallback(() => {
    const id = doNext?.id;
    if (!id || openedRef.current === id) return;
    openedRef.current = id;
    fetch(`${API}/home/coach/opened`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    }).catch(() => {});
  }, [doNext]);

  const begin = () => {
    if (!doNext) return;
    markOpened();
    if (doNext.where === "page" && doNext.href) navigate(doNext.href);
  };

  const Icon = KIND_ICON[doNext?.kind] || Sparkles;
  const resting = doNext?.kind === "rest";

  /* No board means a short page. Beside what, then? */
  const hasBoard = Boolean(data?.teach);

  /* "Practise" and "Practise this" side by side, both going to the same
     page. The main button wins; the card keeps its words. */
  const focusIsDoNext = Boolean(
    doNext?.href && data?.focus?.href && doNext.href === data.focus.href
  );

  /* Is there anything to put beside the teaching moment? */
  const hasAside = Boolean(
    hasBoard && !failed && (data?.focus || data?.noticed?.length || data?.news?.length)
  );

  const moreLinks = useMemo(
    () => (failed ? FALLBACK_LINKS : data?.more || []),
    [failed, data]
  );

  if (talk) {
    return (
      <Layout user={user}>
        <div
          className="cg-coach-surface experience-page cg-page"
          data-testid="home-page"
        >
          {talk.sample_wording && (
            <p className="mx-auto mb-8 max-w-[36rem] text-meta uppercase tracking-[0.2em] text-muted-foreground sm:max-w-[38rem]">
              Sample wording
            </p>
          )}
          <HomeConversation
            talk={talk}
            onFirstTouch={markOpened}
            /* When the coach has nothing more to send, say so. A last
               button that does nothing is worse than no button. */
            onDone={() => setTalkDone(true)}
          />
          {talkDone && (
            <p className="mx-auto mt-8 max-w-[34rem] cg-editorial text-lead leading-relaxed text-foreground">
              That{"\u2019"}s us for today.
            </p>
          )}
        </div>
      </Layout>
    );
  }

  if (loading) {
    return (
      <Layout user={user}>
        <div className="grid min-h-[60vh] place-items-center">
          <ChessLoader label="Opening your coaching room" />
        </div>
      </Layout>
    );
  }

  return (
    <Layout user={user}>
      <div
        className="cg-coach-surface experience-page cg-page cg-page--wide"
        data-testid="home-page"
      >
        <div
          className={
            hasAside
              ? "lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,18rem)] lg:gap-12 xl:gap-16"
              : hasBoard
              ? "mx-auto max-w-[62rem]"
              : "mx-auto max-w-[46rem]"
          }
        >
        <div className="min-w-0">
        <motion.header
          initial={reduce ? false : { opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, ease: EASE }}
          data-testid="home-greeting"
        >
          {/* The onboarding mark. There is no separate coach character in
              the repo -- this is the face the student already knows. On a
              phone with a board below, the "Your coach" label is the first
              thing pushing the board under the bottom bar, and the mark
              beside the greeting already says it. */}
          <div className={`flex items-center gap-2.5 ${hasBoard ? "hidden sm:flex" : ""}`}>
            <img src="/chessguru-logo.svg" alt="" className="h-7 w-7" />
            <p className="cg-eyebrow">Your coach</p>
          </div>
          {/* The coach's own line, set in Newsreader rather than the
              interface face: it is speech, not a page title. */}
          <h1
            className={`max-w-[26ch] cg-editorial font-medium leading-[1.15] tracking-tight text-foreground sm:mt-3 sm:text-4xl ${
              hasBoard ? "flex items-center gap-2.5 text-xl sm:block" : "mt-3 text-3xl"
            }`}
          >
            {hasBoard && (
              <img src="/chessguru-logo.svg" alt="" className="h-6 w-6 shrink-0 sm:hidden" />
            )}
            <span>{failed ? timeOfDayGreeting() : data?.greeting}</span>
          </h1>
        </motion.header>

        {failed ? (
          <p className="mt-5 max-w-[54ch] text-lead leading-relaxed text-muted-foreground">
            I could not reach your coaching notes just now. Everything below still works, and
            reloading in a moment will bring them back.
          </p>
        ) : (
          doNext && (
            <motion.section
              data-testid="home-do-next"
              initial={reduce ? false : { opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.5, delay: reduce ? 0 : 0.08, ease: EASE }}
              /* Tighter on a phone when a board follows: every pixel above
                 it decides whether the whole board clears the bottom bar. */
              className={`rounded-panel border border-border shadow-e1 sm:mt-8 sm:p-7 ${
                teach ? "mt-5 p-4" : "mt-7 p-5"
              } ${resting ? "bg-muted/30" : "bg-card"}`}
            >
              {/* With a board under it this is a label, not a headline:
                  the title, the reason, the panel's own heading and its
                  question were four ways of saying one thing, and together
                  they pushed the board off a phone screen. */}
              {/* With a board under it the panel has its own label -- what
                  we are working on, or which question of the check this is --
                  and two labels stacked say one thing twice. */}
              {teach ? null : (
                <div className="flex items-start gap-3">
                  <span className="grid h-9 w-9 shrink-0 place-items-center rounded-control bg-muted">
                    <Icon className="h-4 w-4 text-muted-foreground" aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1">
                    <h2 className="font-heading text-2xl font-semibold leading-snug tracking-tight text-foreground">
                      {doNext.title}
                    </h2>
                    <p className="mt-2 max-w-[56ch] text-body leading-relaxed text-foreground/90">
                      {doNext.why}
                    </p>
                  </div>
                </div>
              )}

              {/* The teaching is here from the moment the page opens. A
                  button in front of it only put the one thing to do below the
                  fold on a phone, behind the bottom bar. The first move or
                  tap is the start. */}
              {teach?.type === "position" && (
                <CoachMoment
                  teach={teach}
                  onFirstTouch={markOpened}
                  onFinished={() => load({ keepBoard: false })}
                  onConflict={() => load({ keepBoard: false })}
                />
              )}

              {teach?.type === "lesson" && (
                <CoachLesson
                  teach={teach}
                  onFirstTouch={markOpened}
                  onFinished={() => load({ keepBoard: false })}
                  onConflict={() => load({ keepBoard: false })}
                />
              )}

              {/* Work that happens somewhere else still needs its button. */}
              {!teach && doNext.button && (
                <div className="mt-6">
                  <button
                    type="button"
                    onClick={begin}
                    data-testid="home-do-next-button"
                    className="cg-primary-action"
                  >
                    <PlayCircle className="h-4 w-4" aria-hidden />
                    {doNext.button}
                    <ArrowRight className="h-4 w-4" aria-hidden />
                  </button>
                </div>
              )}
            </motion.section>
          )
        )}

        {!failed && !doNext && (
          <p className="mt-10 text-body text-muted-foreground">
            Nothing is waiting for you right now. Play a game and I will read it.
          </p>
        )}
        </div>

        {/* Beside the teaching moment on a wide screen, under it on a phone:
            what we are working on, what the coach noticed, what is new. */}
        {/* One column beside the moment -- but only when the coach has
            something to put in it. A student it has nothing to say about yet
            would otherwise get a column holding four links and a lot of
            nothing, so then the links run under the page instead. */}
        {hasAside ? (
          <aside className="min-w-0 lg:pt-14">
            <Focus focus={data?.focus} hideLink={focusIsDoNext} />
            <Noticed items={data?.noticed} />
            <News items={data?.news} />
            <More items={moreLinks} onTalk={() => setChatOpen(true)} />
          </aside>
        ) : (
          <div className="min-w-0">
            {!failed && !hasBoard && (
              <>
                <Focus focus={data?.focus} hideLink={focusIsDoNext} />
                <Noticed items={data?.noticed} />
                <News items={data?.news} />
              </>
            )}
            <More items={moreLinks} onTalk={() => setChatOpen(true)} />
          </div>
        )}
        </div>

        {/* Mounted only once opened: left mounted it draws its own "Ask your
            coach" bar, which said the same thing as the coach's own
            "Talk to my coach" link and sat on top of it. */}
        {chatOpen && (
          <CoachChat
            sessionId={null}
            open
            onOpenChange={setChatOpen}
            gameOver={false}
            fen={teach?.step?.fen || START_FEN}
          />
        )}
      </div>
    </Layout>
  );
}
