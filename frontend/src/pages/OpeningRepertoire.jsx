/**
 * /openings — the personal opening coach (T1 §2 and §10).
 *
 * The page is read top to bottom as one coaching conversation, in the order
 * the brief sets out:
 *
 *   1. what the coach has read in the student's games
 *   2. the ONE session to do next, on a large board
 *   3. the lesson they opened and have not finished, when there is one
 *   4. what the newest games changed
 *   5. their own repertoire, grouped into families
 *   6. the whole library, last and closed
 *
 * Every sentence on it is the backend's own (GET /api/openings/coach --
 * services/opening_coach.py). This file chooses layout, order and motion; it
 * does not write chess and it does not compute a verdict. Where the API has
 * nothing to say, the section is absent rather than filled with a guess.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import {
  ArrowRight,
  BookOpen,
  Crown,
  Eye,
  Info,
  PlayCircle,
  Swords,
} from "lucide-react";

import Layout from "@/components/Layout";
import ChessLoader from "@/components/ChessLoader";
import OpeningStoryBoard from "@/components/openings/OpeningStoryBoard";
import OpeningLibrary from "@/components/openings/OpeningLibrary";
import { API } from "@/App";
import { ANALYTICS_EVENTS, trackCurriculum } from "@/lib/analytics";

const EASE = [0.22, 1, 0.36, 1];

/* The API reports how often an opening appears and whether an early choice
   keeps costing them. Both are facts about their games; these are the plain
   English for them, kept here so the coach's own sentences stay untouched. */
const FAMILIARITY_TEXT = {
  regular: "One of your main openings",
  occasional: "You play this sometimes",
  rare: "You have played this once or twice",
};
const EARLY_TEXT = {
  one_repeated_problem: "One early choice here keeps costing you",
  repeated_problems: "More than one early choice here keeps costing you",
  no_repeated_problem: "No early choice here keeps costing you",
  too_few_games: "Too few games here to say anything yet",
};

function Section({ eyebrow, title, children, className = "", ...rest }) {
  const reduce = useReducedMotion();
  return (
    <motion.section
      initial={reduce ? false : { opacity: 0, y: 18 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.15 }}
      transition={{ duration: 0.5, ease: EASE }}
      className={`mt-16 ${className}`}
      {...rest}
    >
      {eyebrow && <p className="cg-eyebrow">{eyebrow}</p>}
      {title && (
        <h2 className="mt-2 font-heading text-2xl font-semibold tracking-tight text-foreground">
          {title}
        </h2>
      )}
      {children}
    </motion.section>
  );
}

/* ── 1. the read ────────────────────────────────────────────────────────── */

function AssessmentBand({ assessment }) {
  const reduce = useReducedMotion();
  if (!assessment) return null;
  const lines = (assessment.body || []).filter(Boolean);
  return (
    <header className="cg-hero" data-testid="opening-assessment">
      <div className="flex items-center gap-3">
        <span className="grid h-10 w-10 place-items-center rounded-control bg-muted">
          <BookOpen className="h-4 w-4 text-muted-foreground" aria-hidden />
        </span>
        <p className="cg-eyebrow">Your openings, read by your coach</p>
      </div>

      {/* Line by line, so the read lands as speech rather than a paragraph. */}
      <motion.h1
        initial={reduce ? false : { opacity: 0, y: 14 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.55, ease: EASE }}
        className="cg-title"
      >
        {assessment.headline}
      </motion.h1>

      <div className="mt-4 max-w-[62ch] space-y-2.5">
        {lines.map((line, i) => (
          <motion.p
            key={line}
            initial={reduce ? false : { opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: reduce ? 0 : 0.18 + i * 0.09, ease: EASE }}
            className="text-lead leading-relaxed text-muted-foreground"
          >
            {line}
          </motion.p>
        ))}
      </div>

      <p className="mt-5 flex flex-wrap items-center gap-x-2 gap-y-1 text-meta uppercase text-muted-foreground">
        <span className="tabular-nums">Read from {assessment.games_read} of your games</span>
        {assessment.uncertainty && (
          <>
            <span aria-hidden className="opacity-40">·</span>
            <span className="normal-case tracking-normal">{assessment.uncertainty}</span>
          </>
        )}
      </p>
    </header>
  );
}

/* ── 2. the one session ─────────────────────────────────────────────────── */

function SessionCard({ recommendation, onStart, onWatch, watchHref }) {
  const reduce = useReducedMotion();
  const rec = recommendation;
  const board = rec.board || {};
  const evidence = rec.evidence || [];
  const navigate = useNavigate();
  /* Kept so the card can react later; the board owns the arrow legend. */
  const [, setExploring] = useState(false);

  return (
    <motion.section
      data-testid="opening-session"
      initial={reduce ? false : { opacity: 0, y: 22 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.55, delay: reduce ? 0 : 0.1, ease: EASE }}
      className="mt-12 overflow-hidden rounded-panel border border-border bg-card shadow-e2"
    >
      <div className="grid grid-cols-1 gap-8 p-6 lg:grid-cols-[minmax(0,480px)_minmax(0,1fr)] lg:gap-10 lg:p-8">
        <div>
          <OpeningStoryBoard
            size="lg"
            fen={board.fen}
            orientation={board.orientation}
            lineSan={board.line_san || []}
            arrows={board.arrows || []}
            explorable
            onExploreChange={setExploring}
            legend={[
              { kind: "played", label: "The move you played" },
              { kind: "better", label: "The stronger move" },
            ]}
            legendNote={
              board.answer_hidden ? "The move is not drawn — you find it in the session." : null
            }
          />
        </div>

        <div className="flex min-w-0 flex-col lg:justify-center">
          <p className="cg-eyebrow">Your next session</p>
          <h2 className="mt-2 font-heading text-2xl font-semibold leading-snug tracking-tight text-foreground sm:text-3xl">
            {rec.objective?.title}
          </h2>
          {rec.opening?.name && (
            <p className="mt-1.5 text-note text-muted-foreground">
              In the {rec.opening.name}, as {rec.opening.player_color === "black" ? "Black" : "White"}
            </p>
          )}

          <p className="mt-5 text-base leading-relaxed text-foreground/90">{rec.objective?.why}</p>

          {(rec.status_text || rec.because) && (
            <div className="mt-5 space-y-2 border-l-2 border-border pl-4">
              {rec.status_text && (
                <p className="text-note leading-relaxed text-muted-foreground">{rec.status_text}</p>
              )}
              {rec.because && (
                <p className="text-note leading-relaxed text-muted-foreground">{rec.because}</p>
              )}
            </div>
          )}

          {evidence.length > 0 && (
            <div className="mt-6">
              <p className="cg-eyebrow mb-2">Where I saw it</p>
              <ul className="flex flex-wrap gap-2">
                {evidence.map((e) => (
                  <li key={`${e.game_id}-${e.move_number}`}>
                    <button
                      type="button"
                      onClick={() => navigate(e.href)}
                      className="inline-flex items-center gap-1.5 rounded-control border border-border px-2.5 py-1 text-meta text-muted-foreground transition-colors hover:text-foreground"
                    >
                      <Eye className="h-3 w-3" aria-hidden />
                      <span className="tabular-nums">{e.date || "your game"}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="mt-8 flex flex-wrap items-center gap-3">
            <motion.button
              type="button"
              onClick={onStart}
              whileHover={reduce ? undefined : { y: -2 }}
              whileTap={reduce ? undefined : { scale: 0.985 }}
              transition={{ duration: 0.2, ease: EASE }}
              className="inline-flex items-center gap-2 rounded-control bg-primary px-5 py-3 text-base font-semibold text-primary-foreground shadow-e1"
            >
              <PlayCircle className="h-4 w-4" aria-hidden />
              {rec.cta?.label || "Start the session"}
              <ArrowRight className="h-4 w-4" aria-hidden />
            </motion.button>
            {watchHref && (
              <button
                type="button"
                onClick={onWatch}
                className="inline-flex items-center gap-2 rounded-control border border-border px-4 py-3 text-note font-medium text-muted-foreground transition-colors hover:text-foreground"
              >
                <Eye className="h-4 w-4" aria-hidden />
                See a master in this position
              </button>
            )}
          </div>
        </div>
      </div>
    </motion.section>
  );
}

/* ── 3. the lesson left open ────────────────────────────────────────────── */

function ContinueStrip({ item, onOpen }) {
  const reduce = useReducedMotion();
  if (!item) return null;
  return (
    <Section data-testid="opening-continue">
      <motion.button
        type="button"
        onClick={onOpen}
        whileHover={reduce ? undefined : { y: -2 }}
        transition={{ duration: 0.22, ease: EASE }}
        className="flex w-full items-center gap-5 rounded-card border border-border bg-card/60 p-5 text-left transition-colors hover:bg-card"
      >
        <span className="min-w-0 flex-1">
          <span className="cg-eyebrow block">Where you left off</span>
          <span className="mt-1.5 block font-heading text-lg font-semibold text-foreground">
            {item.name}
          </span>
          <span className="mt-1 block text-note text-muted-foreground">
            You opened this lesson as {item.player_color === "black" ? "Black" : "White"} and have
            not practised it yet.
          </span>
        </span>
        <ArrowRight className="h-5 w-5 shrink-0 text-muted-foreground" aria-hidden />
      </motion.button>
    </Section>
  );
}

/* ── 4. what the new games changed ──────────────────────────────────────── */

function Developments({ items, onOpenGame }) {
  const reduce = useReducedMotion();
  if (!items?.length) return null;
  /* Only indent for a board column when there IS one somewhere in the list;
     a single boardless note should not sit in an empty gutter. */
  const anyBoard = items.some((i) => i.fen);
  return (
    <Section eyebrow="From your newest games" title="What changed since last time" data-testid="opening-developments">
      <ol className="mt-6 space-y-0">
        {items.map((item, i) => (
          <motion.li
            key={`${item.game_id}-${item.event}-${i}`}
            initial={reduce ? false : { opacity: 0, x: -12 }}
            whileInView={{ opacity: 1, x: 0 }}
            viewport={{ once: true, amount: 0.4 }}
            transition={{ duration: 0.45, delay: reduce ? 0 : i * 0.08, ease: EASE }}
            className="relative flex items-start gap-4 pb-7 pl-6 last:pb-0"
          >
            {/* The rail: one line down the page, a dot per game. */}
            <span
              aria-hidden
              className={`absolute left-0 top-2 h-full w-px bg-border ${i === items.length - 1 ? "hidden" : ""}`}
            />
            <span
              aria-hidden
              className={`absolute -left-[3px] top-1.5 h-[7px] w-[7px] rounded-full ${
                item.event === "chose_better" ? "bg-emerald-600" : "bg-muted-foreground/60"
              }`}
            />
            {item.fen ? (
              <OpeningStoryBoard
                size="sm"
                fen={item.fen}
                orientation={item.player_color}
                className="hidden shrink-0 sm:block"
                moveLabel={false}
              />
            ) : anyBoard ? (
              /* No position for this one -- a game that was simply new. The
                 spacer keeps every sentence on the same left edge. */
              <span aria-hidden className="hidden w-[168px] shrink-0 sm:block" />
            ) : null}
            <div className="min-w-0 flex-1">
              <p className="text-meta uppercase tabular-nums text-muted-foreground">{item.date}</p>
              <p className="mt-1.5 max-w-[56ch] text-base leading-relaxed text-foreground">{item.text}</p>
              <button
                type="button"
                onClick={() => onOpenGame(item)}
                className="mt-2 inline-flex items-center gap-1.5 text-note font-medium text-muted-foreground transition-colors hover:text-foreground"
              >
                Open that game
                <ArrowRight className="h-3.5 w-3.5" aria-hidden />
              </button>
            </div>
          </motion.li>
        ))}
      </ol>
    </Section>
  );
}

/* ── 5. their own repertoire ────────────────────────────────────────────── */

function SideTabs({ value, onChange, counts }) {
  const reduce = useReducedMotion();
  const sides = [
    { id: "white", label: "As White", Icon: Crown },
    { id: "black", label: "As Black", Icon: Swords },
  ];
  return (
    <div role="tablist" aria-label="Which colour" className="inline-flex rounded-card bg-muted/60 p-1.5">
      {sides.map(({ id, label, Icon }) => {
        const active = value === id;
        return (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={active}
            onClick={() => onChange(id)}
            className="relative inline-flex items-center gap-2 rounded-control px-5 py-2 text-note font-semibold transition-colors duration-200"
          >
            {active && (
              <motion.span
                layoutId="opening-side-pill"
                /* The pill slides between the two sides instead of snapping:
                   the one movement here that tells you where you came from. */
                transition={reduce ? { duration: 0 } : { type: "spring", stiffness: 420, damping: 36 }}
                className="absolute inset-0 rounded-control bg-background shadow-e1"
              />
            )}
            <span className={`relative z-10 flex items-center gap-2 ${active ? "text-foreground" : "text-muted-foreground"}`}>
              <Icon className="h-4 w-4" aria-hidden />
              {label}
              {counts[id] > 0 && <span className="tabular-nums opacity-55">{counts[id]}</span>}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function FamilyRow({ family, index, onOpen }) {
  const reduce = useReducedMotion();
  const studied = family.studied || {};
  const practised = Number(studied.assisted || 0) + Number(studied.independent || 0);
  const seen = Number(studied.lesson_views || 0);

  return (
    <motion.li
      initial={reduce ? false : { opacity: 0, y: 16 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.25 }}
      transition={{ duration: 0.45, delay: reduce ? 0 : index * 0.07, ease: EASE }}
      data-card="opening-family"
    >
      <div className="flex flex-col gap-6 border-t border-border py-8 sm:flex-row sm:items-start sm:gap-8">
        {/* The family's own line, played out. Small, but it is a board. */}
        <OpeningStoryBoard
          size="md"
          fen={family.preview_fen}
          orientation={family.player_color}
          lineSan={family.preview_line_san || []}
          showPawns
          className="shrink-0 sm:w-[260px] lg:w-[300px]"
        />

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <h3 className="font-heading text-xl font-semibold tracking-tight text-foreground">
              {family.name}
            </h3>
            {family.lesson_key && (
              <button
                type="button"
                onClick={() => onOpen(family)}
                className="inline-flex shrink-0 items-center gap-2 rounded-control border border-border px-4 py-2 text-note font-semibold text-foreground transition-colors hover:bg-muted"
              >
                {practised > 0 ? "Practise it again" : seen > 0 ? "Finish this lesson" : "Open this lesson"}
                <ArrowRight className="h-4 w-4" aria-hidden />
              </button>
            )}
          </div>
          <p className="mt-1.5 text-note text-muted-foreground">
            {FAMILIARITY_TEXT[family.familiarity] || "In your games"}
            <span aria-hidden className="mx-1.5 opacity-40">·</span>
            <span className="tabular-nums">
              {family.games} game{family.games === 1 ? "" : "s"}
            </span>
          </p>

          <p className="mt-4 max-w-[52ch] text-base leading-relaxed text-foreground/90">
            {EARLY_TEXT[family.early_decisions]}
          </p>

          {(family.variations || []).length > 0 && (
            <ul className="mt-4 flex flex-wrap gap-2">
              {family.variations.map((v) => (
                <li
                  key={v.name}
                  className="rounded-control bg-muted px-2.5 py-1 text-meta text-muted-foreground"
                >
                  {v.name}
                </li>
              ))}
            </ul>
          )}

          <p className="mt-4 text-note text-muted-foreground">
            {practised > 0
              ? "You have practised this lesson."
              : seen > 0
                ? "You have opened this lesson but not practised it."
                : "You have not opened this lesson yet."}
          </p>
        </div>
      </div>
    </motion.li>
  );
}

/* ── the page ───────────────────────────────────────────────────────────── */

export default function OpeningRepertoire({ user }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const reduce = useReducedMotion();

  const [coach, setCoach] = useState(null);
  const [library, setLibrary] = useState([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [side, setSide] = useState("white");
  const [watchHref, setWatchHref] = useState(null);
  const shownRef = useRef(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [coachRes, libRes] = await Promise.all([
          fetch(`${API}/openings/coach`, { credentials: "include" }),
          fetch(`${API}/openings/library`, { credentials: "include" }),
        ]);
        if (!alive) return;
        if (coachRes.ok) setCoach(await coachRes.json());
        else setFailed(true);
        if (libRes.ok) {
          const data = await libRes.json();
          setLibrary(data.openings || []);
        }
      } catch (error) {
        if (alive) setFailed(true);
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => { alive = false; };
  }, []);

  /* The side the student has most games on opens first: the colour they
     play more is the one they came to look at. */
  useEffect(() => {
    if (!coach) return;
    const w = (coach.repertoire?.white || []).reduce((n, f) => n + (f.games || 0), 0);
    const b = (coach.repertoire?.black || []).reduce((n, f) => n + (f.games || 0), 0);
    if (b > w) setSide("black");
  }, [coach]);

  /* Watch With Coach builds the master game on the first ask, so the button
     appears only once the backend says there is one. */
  useEffect(() => {
    const watch = coach?.recommendation?.practice?.watch_with_coach;
    if (!watch?.availability_url) return undefined;
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`${API}${watch.availability_url.replace(/^\/api/, "")}`, {
          credentials: "include",
        });
        if (!alive || !res.ok) return;
        const data = await res.json();
        if (data?.available) setWatchHref(watch.href);
      } catch {
        /* no master game offered; the section simply does not appear */
      }
    })();
    return () => { alive = false; };
  }, [coach]);

  const rec = coach?.recommendation || null;

  useEffect(() => {
    if (!rec?.objective?.key) return;
    if (shownRef.current === rec.objective.key) return;
    shownRef.current = rec.objective.key;
    trackCurriculum(ANALYTICS_EVENTS.CURRICULUM_DECISION_SHOWN, {
      surface: "opening_coach",
      decision_id: rec.objective.key,
      decision_source: "player_games",
      recommendation_kind: rec.objective.kind,
      content_type: "opening",
      content_id: rec.opening?.lesson_key || rec.objective.key,
      tab: rec.opening?.player_color || "white",
      is_recommended: true,
    });
  }, [rec]);

  const startSession = () => {
    if (!rec?.cta?.href) return;
    trackCurriculum(ANALYTICS_EVENTS.CURRICULUM_PRIMARY_CLICKED, {
      surface: "opening_coach",
      decision_id: rec.objective?.key,
      decision_source: "player_games",
      recommendation_kind: rec.objective?.kind,
      content_type: "opening",
      content_id: rec.opening?.lesson_key || rec.objective?.key,
      tab: rec.opening?.player_color || "white",
      is_recommended: true,
    });
    navigate(rec.cta.href);
  };

  const families = useMemo(() => coach?.repertoire?.[side] || [], [coach, side]);
  const counts = {
    white: (coach?.repertoire?.white || []).length,
    black: (coach?.repertoire?.black || []).length,
  };

  if (loading) {
    return (
      <Layout user={user}>
        <div className="grid min-h-[60vh] place-items-center">
          <ChessLoader />
        </div>
      </Layout>
    );
  }

  if (failed || !coach) {
    return (
      <Layout user={user}>
        <main className="experience-page cg-page" data-testid="opening-repertoire-page">
          <header className="cg-hero">
            <h1 className="cg-title">Your openings</h1>
            <p className="cg-lede">
              I could not read your openings just now. Reload in a moment and I will try again.
            </p>
          </header>
        </main>
      </Layout>
    );
  }

  return (
    <Layout user={user}>
      <main
        className="experience-page experience-learning-page experience-repertoire-page cg-page"
        data-testid="opening-repertoire-page"
      >
        <AssessmentBand assessment={coach.assessment} />

        {rec ? (
          <SessionCard
            recommendation={rec}
            onStart={startSession}
            onWatch={() => watchHref && navigate(watchHref)}
            watchHref={watchHref}
          />
        ) : (
          <Section>
            <p className="cg-coach-card text-base leading-relaxed text-muted-foreground">
              There is no session to give you yet. Play a few games and I will read them.
            </p>
          </Section>
        )}

        <ContinueStrip
          item={coach.continue}
          onOpen={() => coach.continue?.href && navigate(coach.continue.href)}
        />

        <Developments
          items={coach.recent_developments}
          onOpenGame={(item) =>
            navigate(item.move_number ? `/game/${item.game_id}?move=${item.move_number}` : `/game/${item.game_id}`)
          }
        />

        {(families.length > 0 || counts.white + counts.black > 0) && (
          <Section eyebrow="Your repertoire" title="The openings you actually play" data-testid="opening-repertoire">
            <div className="mt-5">
              <SideTabs value={side} onChange={setSide} counts={counts} />
            </div>
            <AnimatePresence mode="wait">
              <motion.ul
                key={side}
                initial={reduce ? false : { opacity: 0, x: 10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={reduce ? { opacity: 0 } : { opacity: 0, x: -10 }}
                transition={{ duration: 0.26, ease: EASE }}
                className="mt-2"
              >
                {families.length === 0 ? (
                  <li className="border-t border-border py-8 text-base text-muted-foreground">
                    I have not seen enough of your games on this side yet. Play naturally and I will
                    build this part from the positions you reach.
                  </li>
                ) : (
                  families.map((family, i) => (
                    <FamilyRow
                      key={family.family_key}
                      family={family}
                      index={i}
                      onOpen={(f) =>
                        navigate(`/openings/${f.lesson_key}?player_color=${f.player_color}`)
                      }
                    />
                  ))
                )}
              </motion.ul>
            </AnimatePresence>
          </Section>
        )}

        <OpeningLibrary
          openings={library}
          count={coach.library?.count}
          defaultOpen={params.get("view") === "library"}
          onOpen={(opening) => navigate(`/openings/${opening.key}?player_color=${opening.color}`)}
        />

        {(coach.unsupported || []).length > 0 && (
          <footer className="mt-12 flex items-start gap-3 rounded-card border border-border/70 bg-muted/30 p-5">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
            <div className="space-y-1.5">
              {coach.unsupported.map((line) => (
                <p key={line} className="text-note leading-relaxed text-muted-foreground">
                  {line}
                </p>
              ))}
            </div>
          </footer>
        )}
      </main>
    </Layout>
  );
}
