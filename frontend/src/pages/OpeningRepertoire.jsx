/**
 * /openings — the personal opening coach.
 *
 * One read (GET /openings/coach) in one order: what the coach sees, one session
 * to do, an unfinished lesson, what the newest games show, the student's
 * openings by family, and the library folded away at the bottom.
 *
 * The server writes every claim. This page decides only order and layout.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Eye } from "lucide-react";
import Layout from "@/components/Layout";
import LichessBoard from "@/components/LichessBoard";
import ChessLoader from "@/components/ChessLoader";
import CoachFileEmpty from "@/components/coach/CoachFileEmpty";
import SessionBoard from "@/components/openings/SessionBoard";
import OpeningFamilies from "@/components/openings/OpeningFamilies";
import OpeningArchive from "@/components/openings/OpeningArchive";
import { START_FEN, buildStory } from "@/components/openings/openingStory";
import { isNamedOpening, readsCleanly } from "@/components/openings/openingNames";
import { API } from "@/App";
import { ANALYTICS_EVENTS, trackCurriculum } from "@/lib/analytics";

const sideName = (c) => (c === "black" ? "Black" : "White");

function shortDate(iso) {
  const d = new Date(`${String(iso || "").slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

/* The server does not check the model game: the first lookup takes seconds, so
   the page asks after it has drawn and shows the link only on a yes. */
function useModelGame(watch) {
  const [href, setHref] = useState(null);
  const url = watch?.availability_url;
  const target = watch?.href;
  const known = watch?.available;
  useEffect(() => {
    setHref(null);
    if (!target || known === false) return undefined;
    if (known === true) {
      setHref(target);
      return undefined;
    }
    if (!url) return undefined;
    let live = true;
    fetch(`${API}${url.replace(/^\/api/, "")}`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => live && d?.available === true && setHref(target))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [url, target, known]);
  return href;
}

/* A "plans" session has no mistake to show, so its board runs the lesson's own
   line on into the middlegame. Every other kind already has its story. */
function usePlansLine(rec) {
  const [steps, setSteps] = useState(null);
  const key = ["plans", "play"].includes(rec?.objective?.kind) ? rec?.opening?.lesson_key : null;
  const color = rec?.opening?.player_color;
  useEffect(() => {
    setSteps(null);
    if (!key) return undefined;
    let live = true;
    fetch(`${API}/openings/${key}/lesson-plan?player_color=${color}`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        const line = (d?.chapters || []).find((c) => c.key === "main_line")?.play;
        if (live && line?.length) setSteps(line);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [key, color]);
  return steps;
}

function Heading({ children, note }) {
  return (
    <header className="mb-4">
      <h2 className="font-heading text-title font-semibold">{children}</h2>
      {note && <p className="mt-1 text-body text-muted-foreground">{note}</p>}
    </header>
  );
}

function Assessment({ assessment, session }) {
  const why = session?.objective?.why;
  // The session right below carries its own reason; saying it twice in a row
  // is noise.
  const lines = (assessment.body || []).filter((l) => l && l !== why && readsCleanly(l));
  return (
    <header data-testid="opening-assessment" className="max-w-[46rem]">
      <p className="cg-eyebrow">Your openings</p>
      <h1 className="cg-title">{assessment.headline}</h1>
      {lines.length > 0 && <p className="cg-lede">{lines.join(" ")}</p>}
      {assessment.uncertainty && (
        <p className="mt-3 text-note font-semibold text-foreground/80" data-testid="opening-uncertainty">
          {assessment.uncertainty}
        </p>
      )}
    </header>
  );
}

function Session({ rec, reduce, onStart }) {
  const steps = usePlansLine(rec);
  const story = useMemo(() => buildStory(rec, steps), [rec, steps]);
  // The model game plays the answer, so it waits while the answer is hidden.
  const modelGame = useModelGame(rec.board?.answer_hidden ? null : rec.practice?.watch_with_coach);
  const play = rec.practice?.play_with_coach;
  const opening = rec.opening;
  // The server sends one game only when it is talking about one game.
  const evidence = (rec.evidence || []).slice(0, 3);

  return (
    <section
      className="mt-8 grid items-start gap-x-12 gap-y-5 sm:mt-10 lg:grid-cols-[minmax(0,34.125rem)_minmax(0,1fr)] lg:grid-rows-[auto_1fr]"
      data-testid="opening-session"
      aria-label="Your next session"
    >
      <div className="lg:col-start-2 lg:pt-2">
        <p className="cg-eyebrow">Your next session</p>
        {rec.because && (
          <p className="mt-2 text-body text-muted-foreground" data-testid="opening-because">
            {rec.because}
          </p>
        )}
        <h2 className="mt-2 font-heading text-title font-semibold sm:text-display">
          {rec.objective.title}
        </h2>
        {opening && (
          <p className="mt-2 text-body font-semibold text-foreground/80">
            {opening.name}, playing {sideName(opening.player_color)}
          </p>
        )}
      </div>

      <div className="min-w-0 lg:col-start-1 lg:row-span-2 lg:row-start-1">
        <SessionBoard story={story} orientation={rec.board?.orientation} reduce={reduce} />
      </div>

      <div className="lg:col-start-2">
        <p className="max-w-[34rem] text-lead text-foreground/90">{rec.objective.why}</p>
        {rec.status_text && (
          <p className="mt-3 text-note font-semibold text-foreground/80" data-testid="opening-status">
            {rec.status_text}
          </p>
        )}

        <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:flex-wrap">
          {rec.cta?.href && (
            <Link
              to={rec.cta.href}
              className="cg-primary-action"
              onClick={onStart}
              data-testid="opening-session-start"
            >
              {rec.cta.label} <ArrowRight className="h-4 w-4" />
            </Link>
          )}
          {play?.available === true && play.href && (
            <Link to={play.href} className="cg-secondary-action" data-testid="opening-play">
              Practise it against your coach
            </Link>
          )}
          {modelGame && (
            <Link to={modelGame} className="cg-secondary-action" data-testid="opening-model-game">
              <Eye className="h-4 w-4" /> Watch a master play it
            </Link>
          )}
        </div>

        {evidence.length > 0 && (
          <div className="mt-8" data-testid="opening-evidence">
            <p className="text-note font-semibold text-muted-foreground">Where I saw it</p>
            <ul className="mt-1.5">
              {evidence.map((e) => (
                <li key={e.game_id}>
                  <Link to={e.href || `/game/${e.game_id}`} className="cg-link min-h-9 text-note">
                    Your game{e.date ? ` on ${shortDate(e.date)}` : ""}{" "}
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}

function NoSession() {
  return (
    <section className="cg-panel mt-8 max-w-[46rem] p-6" data-testid="opening-no-session">
      <h2 className="font-heading text-lead font-semibold">No session yet</h2>
      <p className="mt-2 text-body text-muted-foreground">
        I pick a session when one opening keeps coming up in your games and I have a lesson for it.
        Until then, play the way you like, or choose a lesson from the library below.
      </p>
      <Link to="/play-with-coach" className="cg-secondary-action mt-5">
        Play a game <ArrowRight className="h-4 w-4" />
      </Link>
    </section>
  );
}

function ContinueLesson({ lesson }) {
  return (
    <section className="mt-12 sm:mt-14" data-testid="opening-continue">
      <Link
        to={lesson.href}
        className="cg-panel group flex flex-col gap-3 p-5 transition-colors hover:border-primary/50 sm:flex-row sm:items-center sm:justify-between"
      >
        <span>
          <span className="block text-note text-muted-foreground">Pick up where you left off</span>
          <span className="mt-0.5 block font-heading text-lead font-semibold">{lesson.name}</span>
          <span className="mt-0.5 block text-note text-muted-foreground">
            You opened this lesson and have not practised it yet.
          </span>
        </span>
        <span className="inline-flex items-center gap-1.5 text-note font-semibold">
          Continue{" "}
          <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-1" />
        </span>
      </Link>
    </section>
  );
}

function Recent({ items }) {
  return (
    <section className="mt-12 sm:mt-14" data-testid="opening-recent">
      <Heading>From your newest games</Heading>
      <ul>
        {items.map((e) => (
          <li
            key={`${e.game_id}-${e.event}`}
            className="flex flex-col gap-1 border-t border-border/60 py-3.5 sm:flex-row sm:items-baseline sm:gap-6"
          >
            <span className="w-16 shrink-0 text-note tabular-nums text-muted-foreground">
              {shortDate(e.date)}
            </span>
            <span className="min-w-0 flex-1 text-body">{e.text}</span>
            <Link
              to={`/game/${e.game_id}${e.move_number ? `?move=${e.move_number}` : ""}`}
              className="cg-link shrink-0 text-note"
            >
              Open the game <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

/* The read takes a few seconds. The board is already there, in its place, so
   the page does not jump when the coach has something to say. */
function Reading() {
  return (
    <div data-testid="opening-reading">
      <p className="cg-eyebrow">Your openings</p>
      <h1 className="cg-title">Reading your openings.</h1>
      <p className="cg-lede">I am going through your games. This takes a few seconds.</p>
      <div className="mt-8 grid items-center gap-x-12 gap-y-5 sm:mt-10 lg:grid-cols-[minmax(0,34.125rem)_minmax(0,1fr)]">
        <div className="experience-board-stage opacity-40 [&_.board-stage-board]:!bg-transparent" aria-hidden="true">
          <LichessBoard
            fen={START_FEN}
            viewOnly
            interactive={false}
            showDests={false}
            showCoordinates={false}
          />
        </div>
        <div className="flex justify-center">
          <ChessLoader label="Looking for your next step" />
        </div>
      </div>
    </div>
  );
}

const PAGE = "experience-page experience-repertoire-page cg-page cg-page--wide";

export default function OpeningRepertoire({ user }) {
  const reduce = Boolean(useReducedMotion());
  const [params] = useSearchParams();
  const [state, setState] = useState({ data: null, failed: false });
  const [attempt, setAttempt] = useState(0);
  const shownRef = useRef(null);

  useEffect(() => {
    let live = true;
    setState({ data: null, failed: false });
    fetch(`${API}/openings/coach`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((data) => live && setState(data?.assessment ? { data, failed: false } : { data: null, failed: true }))
      .catch(() => live && setState({ data: null, failed: true }));
    return () => {
      live = false;
    };
  }, [user?.user_id, attempt]);

  const { data, failed } = state;
  const rec = data?.recommendation || null;

  const event = useMemo(
    () =>
      rec && {
        surface: "opening_repertoire",
        decision_id: rec.objective.key,
        decision_source: "player_games",
        recommendation_kind: rec.objective.kind,
        content_type: "opening",
        content_id: rec.opening?.lesson_key || rec.objective.key,
        tab: rec.opening?.player_color || rec.board?.orientation,
        is_recommended: true,
      },
    [rec]
  );
  useEffect(() => {
    if (!event || shownRef.current === event.decision_id) return;
    shownRef.current = event.decision_id;
    trackCurriculum(ANALYTICS_EVENTS.CURRICULUM_DECISION_SHOWN, event);
  }, [event]);
  const onStart = useCallback(
    () => trackCurriculum(ANALYTICS_EVENTS.CURRICULUM_PRIMARY_CLICKED, event),
    [event]
  );

  const openLibrary = params.get("view") === "library";

  const named = (families) => (families || []).filter((f) => isNamedOpening(f.name));
  const white = named(data?.repertoire?.white);
  const black = named(data?.repertoire?.black);
  const recent = (data?.recent_developments || []).filter((e) => readsCleanly(e.text));
  const noGames = Boolean(data) && !data.assessment?.games_read;

  let top;
  if (failed) {
    top = (
      <>
        <h1 className="cg-title">Your openings did not load.</h1>
        <p className="cg-lede">Nothing is lost. Try once more.</p>
        <button
          type="button"
          className="cg-primary-action mt-6"
          onClick={() => setAttempt((n) => n + 1)}
        >
          Try again
        </button>
      </>
    );
  } else if (!data) {
    top = <Reading />;
  } else if (noGames) {
    top = (
      <>
        <p className="cg-eyebrow">Your openings</p>
        <h1 className="cg-title">{data.assessment.headline}</h1>
        <div className="mt-6 max-w-[46rem]">
          <CoachFileEmpty
            what={(data.assessment.body || []).join(" ") || "Bring in the games you have played, and this page fills in."}
            more={null}
            testid="openings-empty"
          />
        </div>
      </>
    );
  } else {
    top = (
      <>
        <Assessment assessment={data.assessment} session={rec} />
        {rec ? <Session rec={rec} reduce={reduce} onStart={onStart} /> : <NoSession />}
      </>
    );
  }

  // The read can take a few seconds, so the folds at the bottom are one
  // unchanging element: opened while the coach reads, they stay open.
  return (
    <Layout user={user}>
      <main className={PAGE} data-testid="opening-repertoire-page" aria-busy={!data && !failed}>
        <motion.div
          key={failed ? "failed" : data ? "ready" : "reading"}
          initial={reduce ? false : { opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
        >
          {top}

          {data?.continue && <ContinueLesson lesson={data.continue} />}
          {recent.length > 0 && <Recent items={recent} />}

          {(white.length > 0 || black.length > 0) && (
            <section className="mt-12 sm:mt-16" data-testid="opening-families">
              <Heading note="Grouped by family. Open one to see how it starts.">
                Openings in your games
              </Heading>
              <OpeningFamilies white={white} black={black} reduce={reduce} />
            </section>
          )}
        </motion.div>

        <OpeningArchive hasGames={!failed && !noGames} openLibrary={openLibrary} />
      </main>
    </Layout>
  );
}
