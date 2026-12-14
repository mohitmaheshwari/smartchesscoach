/**
 * Learn: homework and files (docs/coach_pages_scope.md, "Learn").
 *
 * His opening file built from his own games (habits that cost him, traps
 * against him and traps he can set), the habit he is training with the
 * moments it happened and a rule, positions to play from, and the library.
 * Everything comes from the player file; an empty block says so honestly or
 * is left out, and nothing links to an empty page.
 */
import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import { BookOpen, Crown, GraduationCap, Swords, Target } from "lucide-react";

import { useEffect } from "react";

import Layout from "@/components/Layout";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { useCoachFile } from "@/lib/coachFile";
import CoachFileEmpty from "@/components/coach/CoachFileEmpty";
import {
  HabitMoments,
  OpeningHabit,
  PlayPositions,
  TrapCard,
  WatchFor,
  allTraps,
} from "@/components/coachfile/CoachFileBlocks";

const LIBRARY = [
  // The First Steps classes: how each piece moves, for anyone new to chess.
  { label: "How the pieces move", href: "/learn-the-moves", icon: GraduationCap },
  { label: "Trap school", href: "/learn/traps", icon: Target },
  { label: "Openings", href: "/openings", icon: BookOpen },
  { label: "Tactics and traps", href: "/training", icon: Swords },
  { label: "Endgames", href: "/openings-overview?tab=endgames", icon: Crown },
  { label: "Pattern training", href: "/training/prescribed", icon: Target },
];

function Section({ eyebrow, title, children, testid }) {
  return (
    <section className="cg-panel rounded-panel p-6 md:p-8" data-testid={testid}>
      {eyebrow && <p className="cg-eyebrow">{eyebrow}</p>}
      <h2 className="mt-2 font-heading text-title text-foreground">
        {title}
      </h2>
      <div className="mt-6">{children}</div>
    </section>
  );
}

export default function CoachLearn({ user }) {
  const file = useCoachFile();
  // Exposure (docs/coaching_intelligence_scope.md, 1a).
  useEffect(() => { track(ANALYTICS_EVENTS.LEARN_VIEWED, { surface: "coach_learn" }); }, []);
  const ready = file?.enabled && file.state === "ready";
  const notation = file?.notation !== false;
  const openings = ready ? file.openings || [] : [];
  const myTraps = ready ? allTraps(file) : [];
  const habit = ready ? file.habit : null;
  // The coach has not read anything about this student yet. The server says so
  // in one field rather than every page inferring it from empty lists.
  const noGames = ready && file.no_games;
  // ONE objective across the surfaces: the one Home names, served beside the
  // file. The habit is the fallback for a student with no objective.
  const objective = ready ? file.objective : null;
  const title = objective?.title || objective?.what_to_do || habit?.label || null;
  // The server says whether the file's examples are examples OF this
  // objective, and where it can really be practised. Never guessed here: the
  // habit and the objective use different words for the same thing.
  const showExamples = Boolean(habit && (!objective || objective.examples_match));
  const moments = showExamples ? habit.moments || [] : [];
  const practice = objective
    ? objective.practice
    : habit?.practice_key && { href: `/training/pattern/${habit.practice_key}`, label: "Practise this" };
  // Only positions not already on this page: an opening or a moment shown
  // above has its own Play button, and a moment of some other habit would
  // name a second thing to work on.
  const shown = new Set([...openings, ...(habit?.moments || [])].map((p) => p.fen || p.fen_before));
  const playable = (ready ? file.play_positions || [] : []).filter((p) => !shown.has(p.fen));
  // One instruction, not two: the objective's own sentence replaces the habit's rule.
  const watch = showExamples ? { ...habit, rule: objective?.what_to_do ? null : habit.rule } : null;

  return (
    <Layout user={user}>
      <div className="experience-page cg-page" data-testid="coach-learn-page">
        <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="space-y-8">
          <header>
            <p className="cg-eyebrow">Learn</p>
            <h1 className="mt-2 font-heading text-display text-foreground">
              Your homework and your files
            </h1>
            <p className="mt-2 max-w-[620px] text-body text-muted-foreground">
              Built from your own games, and updated after every game you play.
            </p>
          </header>

          {file?.state === "building" && (
            <div className="cg-panel rounded-panel p-6 text-body text-muted-foreground" data-testid="coach-learn-building">
              Your coach is reading your games. This takes a moment the first time.
            </div>
          )}

          {!file && (
            <div className="cg-panel h-48 animate-pulse rounded-panel" data-testid="coach-learn-loading" aria-hidden="true" />
          )}

          {noGames && (
            <CoachFileEmpty
              what="Your coach has not read any of your games yet."
              waiting={Boolean(file.games_waiting)}
              testid="coach-learn-empty"
            />
          )}

          {ready && !noGames && (
            <>
              <Section eyebrow="What you're working on" title={title || "Nothing to train yet"} testid="coach-learn-habit">
                {title ? (
                  <div className="space-y-6">
                    {objective?.what_to_do && objective.what_to_do !== title && (
                      <p className="max-w-[620px] text-lead text-foreground" data-testid="coach-learn-instruction">
                        {objective.what_to_do}
                      </p>
                    )}
                    {!showExamples && !practice && (
                      <p className="text-body text-muted-foreground" data-testid="coach-learn-no-examples">
                        Your coach set this from your recent games.
                      </p>
                    )}
                    {practice ? (
                      <Link
                        to={practice.href}
                        className="cg-primary-action !px-5 !py-2.5 text-note"
                        data-testid="coach-learn-practise"
                      >
                        <Target className="h-4 w-4" /> {practice.label || "Practise this"}
                      </Link>
                    ) : (
                      <Link
                        to="/play-with-coach"
                        className="cg-primary-action !px-5 !py-2.5 text-note"
                        data-testid="coach-learn-play-game"
                      >
                        <Swords className="h-4 w-4" /> Try it in a game
                      </Link>
                    )}
                    {watch && <WatchFor habit={watch} linkToLearn={false} />}
                    {moments.length > 0 && (
                      <div>
                        <p className="text-body font-semibold text-foreground">Where it happened in your games</p>
                        <div className="mt-4">
                          <HabitMoments habit={habit} notation={notation} />
                        </div>
                      </div>
                    )}
                  </div>
                ) : (
                  <>
                    <p className="text-body text-muted-foreground">
                      None of the problems your coach can check showed up in your recent games.
                    </p>
                    <Link
                      to="/play-with-coach"
                      className="cg-primary-action mt-6 !px-5 !py-2.5 text-note"
                      data-testid="coach-learn-play-game"
                    >
                      <Swords className="h-4 w-4" /> Play a game
                    </Link>
                  </>
                )}
              </Section>

              {/* No opening file, no section. 54 of 83 students have no
                  opening habit (2026-12-09), some with hundreds of games
                  read, and they used to meet "No opening habit stands out in
                  your games yet" under a heading promising one — a sentence
                  that teaches nothing and quietly blames the games (Mohit,
                  10 Dec). The sections above and below are built from the
                  same games and do have something to say. */}
              {(openings.length > 0 || myTraps.length > 0) && (
                <Section eyebrow="Built from your games" title="Your opening file" testid="coach-learn-openings">
                  <div className="space-y-10">
                    {openings.map((h) => (
                      <OpeningHabit key={`${h.side}-${h.line}-${h.idea}`} habit={h} notation={notation} />
                    ))}
                    {myTraps.map((t) => (
                      <TrapCard key={`${t.key}-${t.headline}`} trap={t} notation={notation} />
                    ))}
                  </div>
                </Section>
              )}

              {playable.length > 0 && (
                <Section eyebrow="Play" title="Play from your own games" testid="coach-learn-play">
                  <PlayPositions positions={playable} />
                </Section>
              )}
            </>
          )}

          <Section eyebrow="Library" title="Everything else" testid="coach-learn-library">
            <div className="grid gap-3 sm:grid-cols-2">
              {LIBRARY.map(({ label, href, icon: Icon }) => (
                <Link
                  key={href}
                  to={href}
                  data-testid={`coach-learn-library-${href.replace(/[^a-z]+/g, "-").replace(/^-|-$/g, "")}`}
                  className="flex items-center gap-3 rounded-card border border-border/70 p-4 text-body font-medium text-foreground hover:bg-muted/40"
                >
                  <Icon className="h-4 w-4 text-muted-foreground" /> {label}
                </Link>
              ))}
            </div>
          </Section>
        </motion.div>
      </div>
    </Layout>
  );
}
