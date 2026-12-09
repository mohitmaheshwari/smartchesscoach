import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Chess } from "chess.js";
import {
  BookOpen,
  ChevronDown,
  ChevronRight,
  Crown,
  Sparkles,
  Swords,
  Target,
  X,
} from "lucide-react";
import Layout from "@/components/Layout";
import ChessLoader from "@/components/ChessLoader";
import LichessBoard from "@/components/LichessBoard";
import { API } from "@/App";
import { ANALYTICS_EVENTS, trackCurriculum } from "@/lib/analytics";

/* Grouped by how well the player handles the OPENING itself, not the whole
   game. An opening played accurately and then lost later is not an opening
   problem, and putting it in the same list as one they cannot navigate hides
   that. The explanation lives on the band, once, instead of being repeated
   word for word on every card inside it. */
const KNOWLEDGE_BANDS = [
  {
    id: "learn",
    title: "You don’t know these yet",
    blurb: "You lose the most ground here in the first twelve moves. Best place to start.",
    openByDefault: true,
  },
  {
    id: "drill",
    title: "Drill these",
    blurb: "You half know them. A little work makes them reliable.",
    openByDefault: true,
  },
  {
    id: "know",
    title: "You know these",
    blurb:
      "You handle the opening well. If you still lose these games, the problem is after the opening — not in it.",
    openByDefault: false,
  },
  {
    id: "unknown",
    title: "Not enough games yet",
    blurb: "I need a few more games in these before I can tell you anything useful.",
    openByDefault: false,
  },
];

/* The library gives the opening's main line as SAN. Playing it out here is
   what lets every card show the position it is actually about, instead of a
   page of prose on a chess site. If the moves are missing or do not parse,
   the card simply renders without a board rather than guessing a position. */
function positionFromMoves(moves) {
  if (!Array.isArray(moves) || moves.length === 0) return null;
  try {
    const game = new Chess();
    for (const san of moves) {
      if (typeof san !== "string" || !san.trim()) return null;
      game.move(san);
    }
    const history = game.history({ verbose: true });
    if (!history.length) return null;
    const final = history[history.length - 1];
    return { fen: game.fen(), lastMove: [final.from, final.to] };
  } catch {
    return null;
  }
}

function OpeningBoard({ position, orientation, className = "" }) {
  if (!position) {
    /* Openings we have no line for still hold their slot: without it one
       card in a row starts at a different x than its neighbours. */
    return <div aria-hidden="true" className={`rounded-xl bg-muted/40 ${className}`} />;
  }
  return (
    <div className={`overflow-hidden rounded-xl border border-border/60 ${className}`}>
      <LichessBoard
        fen={position.fen}
        orientation={orientation === "black" ? "black" : "white"}
        lastMove={position.lastMove}
        viewOnly
        interactive={false}
        showDests={false}
        /* Coordinates render inside the squares at thumbnail sizes, which at
           96px is unreadable noise rather than a label. */
        showCoordinates={false}
      />
    </div>
  );
}

/* Real results, not a sentence that says the same thing on every card. */
function RecordBar({ wins = 0, draws = 0, losses = 0 }) {
  const total = wins + draws + losses;
  if (!total) return null;
  const pct = (n) => `${(n / total) * 100}%`;
  return (
    <div className="mt-3">
      <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-muted">
        {wins > 0 && <span className="bg-emerald-500/75" style={{ width: pct(wins) }} />}
        {draws > 0 && <span className="bg-foreground/25" style={{ width: pct(draws) }} />}
        {losses > 0 && <span className="bg-rose-500/55" style={{ width: pct(losses) }} />}
      </div>
      <p className="mt-1.5 text-[11px] font-medium tabular-nums text-muted-foreground">
        {total} game{total === 1 ? "" : "s"}
        <span className="mx-1.5 opacity-40">·</span>
        {wins}W {draws}D {losses}L
      </p>
    </div>
  );
}

function Pill({ children, tone = "neutral" }) {
  const tones = {
    neutral: "bg-muted text-muted-foreground",
    ready: "bg-emerald-500/15 text-emerald-800 dark:text-emerald-200",
    trap: "bg-rose-500/10 text-rose-700 dark:text-rose-300",
    solo: "bg-emerald-500/10 text-emerald-800 dark:text-emerald-200",
    helped: "bg-amber-500/15 text-amber-800 dark:text-amber-200",
  };
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

function OpeningCard({ opening, position, onClick, reduce }) {
  const traps = opening.traps_learned?.length || 0;
  const solo = Number(opening.independent_practice_completions || 0);
  const helped = Number(opening.assisted_practice_completions || 0);

  return (
    <motion.button
      type="button"
      data-card="opening"
      variants={{
        hidden: reduce ? { opacity: 1 } : { opacity: 0, y: 14 },
        shown: { opacity: 1, y: 0 },
      }}
      whileHover={reduce ? undefined : { y: -4 }}
      transition={{ duration: 0.34, ease: [0.22, 1, 0.36, 1] }}
      onClick={onClick}
      className="cg-panel group flex w-full gap-4 p-4 text-left"
    >
      <OpeningBoard
        position={position}
        orientation={opening.player_color}
        className="aspect-square w-[76px] shrink-0 self-start transition-transform duration-300 group-hover:scale-[1.04] sm:w-[92px]"
      />
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-start justify-between gap-2">
          <h4 className="font-heading text-sm font-semibold leading-snug text-foreground">
            {opening.name}
          </h4>
          <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-200 group-hover:translate-x-1" />
        </div>
        <RecordBar
          wins={Number(opening.wins || 0)}
          draws={Number(opening.draws || 0)}
          losses={Number(opening.losses || 0)}
        />
        {(opening.in_library || traps > 0 || solo > 0 || helped > 0) && (
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {opening.in_library && <Pill tone="ready">Lesson ready</Pill>}
            {traps > 0 && (
              <Pill tone="trap">
                <Target className="h-3 w-3" /> Trap met
              </Pill>
            )}
            {solo > 0 && <Pill tone="solo">Found alone {solo}×</Pill>}
            {helped > 0 && <Pill tone="helped">With help {helped}×</Pill>}
          </div>
        )}
      </div>
    </motion.button>
  );
}

/* The one thing to do next, given the room a full-width card deserves. The
   page used to give three recommendations equal weight in a three-up grid,
   which asks the player to choose before they have been taught anything. */
function NextLessonCard({ opening, position, stats, onClick, reduce }) {
  return (
    <motion.button
      type="button"
      data-testid="opening-next-lesson"
      initial={reduce ? false : { opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      whileHover={reduce ? undefined : { y: -3 }}
      transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}
      onClick={onClick}
      className="experience-focus-card group w-full rounded-3xl border p-5 text-left sm:p-6"
    >
      <div className="flex flex-col gap-5 md:flex-row md:items-start md:gap-7">
        <OpeningBoard
          position={position}
          orientation={opening.player_color}
          className="w-full shrink-0 transition-transform duration-500 group-hover:scale-[1.03] md:max-w-[200px]"
        />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-emerald-700 dark:text-emerald-300" />
            <p className="cg-eyebrow !mb-0">Start here</p>
          </div>
          {opening.focus_title && opening.focus_title !== opening.name && (
            <p className="mt-3 text-[11px] font-bold uppercase tracking-[0.18em] text-muted-foreground">
              {opening.name}
            </p>
          )}
          <h3 className="mt-2 font-heading text-xl font-semibold leading-tight sm:text-2xl">
            {opening.focus_title || opening.name}
          </h3>
          <p className="mt-2.5 max-w-[62ch] text-sm leading-relaxed text-muted-foreground">
            {opening.description}
          </p>
          {opening.reason && (
            <p className="mt-3 max-w-[62ch] border-l-2 border-emerald-600/40 pl-3 text-sm font-medium leading-relaxed text-emerald-800 dark:text-emerald-200">
              {opening.reason}
            </p>
          )}
          <span className="mt-5 inline-flex items-center gap-1.5 text-sm font-semibold text-foreground">
            Open this lesson
            <ChevronRight className="h-4 w-4 transition-transform duration-200 group-hover:translate-x-1" />
          </span>
        </div>
        {/* The recommendation already claims a record in prose. Showing it
            puts the evidence beside the claim, and gives the wide card a
            right-hand column instead of dead space. */}
        {stats && (
          <div className="shrink-0 border-t border-border/60 pt-4 lg:w-[180px] lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
            <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-muted-foreground">
              Your record here
            </p>
            <RecordBar
              wins={Number(stats.wins || 0)}
              draws={Number(stats.draws || 0)}
              losses={Number(stats.losses || 0)}
            />
          </div>
        )}
      </div>
    </motion.button>
  );
}

function AlsoCard({ opening, position, onClick, reduce }) {
  return (
    <motion.button
      type="button"
      variants={{
        hidden: reduce ? { opacity: 1 } : { opacity: 0, y: 12 },
        shown: { opacity: 1, y: 0 },
      }}
      whileHover={reduce ? undefined : { y: -3 }}
      transition={{ duration: 0.34, ease: [0.22, 1, 0.36, 1] }}
      onClick={onClick}
      className="cg-panel group flex w-full items-center gap-3.5 p-3.5 text-left"
    >
      <OpeningBoard
        position={position}
        orientation={opening.player_color}
        className="w-[64px] shrink-0 transition-transform duration-300 group-hover:scale-[1.05]"
      />
      <div className="min-w-0 flex-1">
        <h4 className="truncate font-heading text-sm font-semibold text-foreground">
          {opening.focus_title || opening.name}
        </h4>
        <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-muted-foreground">
          {opening.description}
        </p>
      </div>
      <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-200 group-hover:translate-x-1" />
    </motion.button>
  );
}

function Band({ band, openings, positionFor, onOpen, reduce }) {
  const [open, setOpen] = useState(band.openByDefault);
  if (openings.length === 0) return null;

  return (
    <section className="mt-8 first:mt-0">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="group flex w-full items-start justify-between gap-4 border-b border-border/70 pb-3 text-left"
      >
        <div className="min-w-0">
          <h3 className="flex items-center gap-2.5 font-heading text-lg font-semibold tracking-tight text-foreground">
            {band.title}
            <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-bold tabular-nums text-muted-foreground">
              {openings.length}
            </span>
          </h3>
          <p className="mt-1 max-w-[68ch] text-xs leading-relaxed text-muted-foreground">
            {band.blurb}
          </p>
        </div>
        <ChevronDown
          className={`mt-1 h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-300 ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>

      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            key="body"
            initial={reduce ? false : { height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={reduce ? { opacity: 0 } : { height: 0, opacity: 0 }}
            transition={{ duration: 0.34, ease: [0.22, 1, 0.36, 1] }}
            className="overflow-hidden"
          >
            <motion.div
              variants={{ shown: { transition: { staggerChildren: reduce ? 0 : 0.045 } } }}
              initial="hidden"
              animate="shown"
              className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3"
            >
              {openings.map((opening, index) => (
                <OpeningCard
                  key={opening.key || `${band.id}-${index}`}
                  opening={opening}
                  position={positionFor(opening)}
                  onClick={() => onOpen(opening)}
                  reduce={reduce}
                />
              ))}
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}

function SideTabs({ value, onChange, counts, reduce }) {
  const sides = [
    { id: "white", label: "As White", Icon: Crown },
    { id: "black", label: "As Black", Icon: Swords },
  ];
  return (
    <div role="tablist" aria-label="Which colour" className="inline-flex rounded-2xl bg-muted/60 p-1.5">
      {sides.map(({ id, label, Icon }) => {
        const active = value === id;
        return (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={active}
            onClick={() => onChange(id)}
            className="relative inline-flex items-center gap-2 rounded-xl px-5 py-2 text-sm font-semibold transition-colors duration-200"
          >
            {active && (
              <motion.span
                layoutId="opening-side-pill"
                /* The pill slides between the two sides instead of snapping,
                   which is the one place on this page where a movement
                   actually tells you something: where you just came from. */
                transition={
                  reduce ? { duration: 0 } : { type: "spring", stiffness: 420, damping: 36 }
                }
                className="absolute inset-0 rounded-xl bg-background shadow-sm"
              />
            )}
            <span className={`relative z-10 flex items-center gap-2 ${active ? "text-foreground" : "text-muted-foreground"}`}>
              <Icon className="h-4 w-4" />
              {label}
              {counts[id] > 0 && (
                <span className="tabular-nums opacity-55">{counts[id]}</span>
              )}
            </span>
          </button>
        );
      })}
    </div>
  );
}

export default function OpeningRepertoire({ user }) {
  const navigate = useNavigate();
  const reduce = useReducedMotion();
  const shownRecommendationRef = useRef(null);
  const [repertoire, setRepertoire] = useState(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState("white");
  const [showAllOpenings, setShowAllOpenings] = useState(false);
  const [allOpenings, setAllOpenings] = useState([]);

  useEffect(() => {
    const fetchRepertoire = async () => {
      try {
        const res = await fetch(`${API}/openings/repertoire`, { credentials: "include" });
        if (res.ok) setRepertoire(await res.json());

        const libraryResponse = await fetch(`${API}/openings/library`, { credentials: "include" });
        if (libraryResponse.ok) {
          const data = await libraryResponse.json();
          setAllOpenings(data.openings || []);
        }
      } catch (error) {
        console.error("Error fetching repertoire:", error);
      } finally {
        setLoading(false);
      }
    };
    fetchRepertoire();
  }, []);

  /* The library is already fetched for the "every lesson" browser. Joining it
     to the repertoire by library_key is what gives each card its position,
     with no extra request. */
  const positionsByKey = useMemo(() => {
    const map = new Map();
    for (const entry of allOpenings) {
      const position = positionFromMoves(entry.first_moves);
      if (position) map.set(entry.key, position);
    }
    return map;
  }, [allOpenings]);

  /* The same opening appears in both lists; joining them lets the
     recommendation show the record it is talking about. */
  const playedByKey = useMemo(() => {
    const map = new Map();
    for (const entry of [...(repertoire?.white_repertoire || []), ...(repertoire?.black_repertoire || [])]) {
      const key = entry.library_key || entry.key;
      if (key && !map.has(key)) map.set(key, entry);
    }
    return map;
  }, [repertoire]);

  const positionFor = (opening) =>
    positionsByKey.get(opening.library_key || opening.key) || null;

  const sections = useMemo(
    () => ({
      white: {
        recommendations: repertoire?.recommended_white || [],
        played: repertoire?.white_repertoire || [],
        empty:
          "Play naturally as White. I’ll build this part of your repertoire from the positions you reach.",
      },
      black: {
        recommendations: repertoire?.recommended_black || [],
        played: repertoire?.black_repertoire || [],
        empty:
          "Play naturally as Black. I’ll build this part of your repertoire from the positions you reach.",
      },
    }),
    [repertoire]
  );

  const current = sections[activeTab];

  /* Two recommendations that point at the same lesson and carry the same
     explanation are one recommendation shown twice. That is a bug in what the
     coach suggests, but the page should not repeat itself while it stands. */
  const recommendations = useMemo(() => {
    const seen = new Set();
    return (current.recommendations || []).filter((opening) => {
      const signature = `${opening.library_key || opening.key}::${opening.description || ""}`;
      if (seen.has(signature)) return false;
      seen.add(signature);
      return true;
    });
  }, [current.recommendations]);

  useEffect(() => {
    const recommendation = recommendations[0];
    if (!recommendation) return;
    const contentId = recommendation.library_key || recommendation.key;
    if (!contentId) return;
    const decisionId = `${activeTab}:${contentId}`;
    if (shownRecommendationRef.current === decisionId) return;
    shownRecommendationRef.current = decisionId;
    trackCurriculum(ANALYTICS_EVENTS.CURRICULUM_DECISION_SHOWN, {
      surface: "opening_repertoire",
      decision_id: decisionId,
      decision_source: recommendation.from_your_games ? "player_games" : "new_ground",
      recommendation_kind:
        recommendation.focus_title && recommendation.focus_title !== recommendation.name
          ? "recurring_decision"
          : "opening_family",
      content_type: "opening",
      content_id: contentId,
      tab: activeTab,
      is_recommended: true,
    });
  }, [activeTab, recommendations]);

  const openLesson = (opening, isRecommended = false) => {
    const key = opening.library_key || opening.key;
    const playerColor = opening.player_color || activeTab;
    if (key && isRecommended) {
      trackCurriculum(ANALYTICS_EVENTS.CURRICULUM_PRIMARY_CLICKED, {
        surface: "opening_repertoire",
        decision_id: `${playerColor}:${key}`,
        decision_source: opening.from_your_games ? "player_games" : "new_ground",
        recommendation_kind:
          opening.focus_title && opening.focus_title !== opening.name
            ? "recurring_decision"
            : "opening_family",
        content_type: "opening",
        content_id: key,
        tab: playerColor,
        is_recommended: true,
      });
    }
    if (key) navigate(`/openings/${key}?player_color=${playerColor}`);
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

  const counts = {
    white: sections.white.played.length,
    black: sections.black.played.length,
  };
  const needWork = current.played.filter((o) => o.knowledge_band === "learn").length;

  return (
    <Layout user={user}>
      <main
        className="experience-page experience-learning-page experience-repertoire-page cg-page"
        data-testid="opening-repertoire-page"
      >
        <header className="cg-hero">
          <div className="flex items-center gap-3">
            <div className="rounded-xl bg-emerald-500/15 p-2.5">
              <BookOpen className="h-5 w-5 text-emerald-800 dark:text-emerald-300" />
            </div>
            <p className="cg-eyebrow">Openings with your coach</p>
          </div>
          <h1 className="cg-title">Build openings you understand.</h1>
          <p className="cg-lede">
            We’ll learn the plans behind the positions you actually reach—not memorise a tree of
            moves you may never play.
          </p>
        </header>

        <div className="mt-8 flex flex-wrap items-center justify-between gap-4">
          <SideTabs value={activeTab} onChange={setActiveTab} counts={counts} reduce={reduce} />
          {current.played.length > 0 && (
            <p className="text-xs text-muted-foreground">
              <span className="font-semibold text-foreground tabular-nums">
                {current.played.length}
              </span>{" "}
              openings seen
              {needWork > 0 && (
                <>
                  <span className="mx-1.5 opacity-40">·</span>
                  <span className="font-semibold text-foreground tabular-nums">{needWork}</span>{" "}
                  to work on
                </>
              )}
            </p>
          )}
        </div>

        <AnimatePresence mode="wait">
          <motion.div
            key={activeTab}
            initial={reduce ? false : { opacity: 0, x: 12 }}
            animate={{ opacity: 1, x: 0 }}
            exit={reduce ? { opacity: 0 } : { opacity: 0, x: -12 }}
            transition={{ duration: 0.26, ease: [0.22, 1, 0.36, 1] }}
            className="mt-7"
          >
            {recommendations.length > 0 && (
              <section>
                <NextLessonCard
                  opening={recommendations[0]}
                  position={positionFor(recommendations[0])}
                  stats={playedByKey.get(recommendations[0].library_key || recommendations[0].key)}
                  onClick={() => openLesson(recommendations[0], true)}
                  reduce={reduce}
                />
                {recommendations.length > 1 && (
                  <>
                    <p className="cg-eyebrow mb-3 mt-7">Also worth a look</p>
                    <motion.div
                      variants={{
                        shown: { transition: { staggerChildren: reduce ? 0 : 0.05 } },
                      }}
                      initial="hidden"
                      animate="shown"
                      className={`grid grid-cols-1 gap-3 ${recommendations.length > 2 ? "md:grid-cols-2" : ""}`}
                    >
                      {recommendations.slice(1).map((opening, index) => (
                        <AlsoCard
                          key={opening.key || index}
                          opening={opening}
                          position={positionFor(opening)}
                          onClick={() => openLesson(opening, true)}
                          reduce={reduce}
                        />
                      ))}
                    </motion.div>
                  </>
                )}
              </section>
            )}

            <section className="mt-12">
              <h2 className="font-heading text-2xl font-semibold tracking-tight">
                Openings I’ve seen in your games
              </h2>
              <p className="mt-2 text-sm text-muted-foreground">
                Choose one and we’ll work on the idea that matters most.
              </p>

              {current.played.length > 0 ? (
                <div className="mt-6">
                  {KNOWLEDGE_BANDS.map((band) => (
                    <Band
                      key={band.id}
                      band={band}
                      openings={current.played.filter((opening) =>
                        band.id === "unknown"
                          ? !opening.knowledge_band
                          : opening.knowledge_band === band.id
                      )}
                      positionFor={positionFor}
                      onOpen={(opening) => openLesson(opening)}
                      reduce={reduce}
                    />
                  ))}
                </div>
              ) : (
                <div className="cg-coach-card mt-5 text-sm leading-relaxed text-muted-foreground">
                  {current.empty}
                </div>
              )}
            </section>
          </motion.div>
        </AnimatePresence>

        <button
          type="button"
          className="cg-secondary-action mt-10 w-full"
          onClick={() => setShowAllOpenings(true)}
        >
          <BookOpen className="h-4 w-4" /> Explore every opening lesson
        </button>

        <AnimatePresence>
          {showAllOpenings && (
            <motion.div
              initial={reduce ? false : { opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.2 }}
              className="fixed inset-0 z-50 grid place-items-center bg-background/80 p-4 backdrop-blur-sm"
              onClick={() => setShowAllOpenings(false)}
            >
              <motion.section
                initial={reduce ? false : { opacity: 0, y: 18, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={reduce ? { opacity: 0 } : { opacity: 0, y: 12, scale: 0.98 }}
                transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
                onClick={(event) => event.stopPropagation()}
                className="cg-panel max-h-[82vh] w-full max-w-3xl overflow-hidden"
              >
                <header className="flex items-center justify-between border-b border-border p-5">
                  <div>
                    <p className="cg-eyebrow mb-1">Explore</p>
                    <h2 className="font-heading text-xl font-semibold">Opening lessons</h2>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowAllOpenings(false)}
                    className="rounded-full p-2 transition-colors hover:bg-muted"
                    aria-label="Close opening lessons"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </header>
                <div className="max-h-[65vh] overflow-y-auto p-5">
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    {allOpenings.map((opening) => {
                      const position = positionsByKey.get(opening.key);
                      return (
                        <button
                          key={opening.key}
                          type="button"
                          className="group flex items-center gap-3 rounded-2xl border border-border bg-card/60 p-3 text-left transition-all duration-200 hover:-translate-y-0.5 hover:border-emerald-700/25"
                          onClick={() => {
                            navigate(`/openings/${opening.key}?player_color=${opening.color}`);
                            setShowAllOpenings(false);
                          }}
                        >
                          <OpeningBoard
                            position={position}
                            orientation={opening.color}
                            className="w-[56px] shrink-0"
                          />
                          <div className="min-w-0 flex-1">
                            <h3 className="truncate font-medium">{opening.name}</h3>
                            <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                              Learn the plan, the danger, and the positions to aim for.
                            </p>
                          </div>
                          <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-200 group-hover:translate-x-1" />
                        </button>
                      );
                    })}
                  </div>
                </div>
              </motion.section>
            </motion.div>
          )}
        </AnimatePresence>
      </main>
    </Layout>
  );
}
