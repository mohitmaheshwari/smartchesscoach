/**
 * The top of /progress: what the coach is working on with this student, what
 * has changed since, and what he does well.
 *
 * docs/north_star_coach_scope.md, Milestone E. Every sentence comes from the
 * server (backend/services/progress_student.py); nothing here decides what is
 * true about a student. Each section renders from its own field and is left
 * out, or says why it is empty, without touching the others.
 */
import { Link } from "react-router-dom";
import {
  ArrowRight,
  Check,
  Circle,
  Clock3,
  Download,
  RotateCcw,
  ShieldCheck,
  Star,
  Swords,
} from "lucide-react";

import CoachFileEmpty from "@/components/coach/CoachFileEmpty";

const PANEL = "cg-panel rounded-panel p-5 md:p-8";
const PRIMARY = "cg-primary-action !min-h-11 !px-5 !py-2.5 text-note";
const SECONDARY = "cg-secondary-action !min-h-11 !px-5 !py-2.5 text-note";

/** Where a student with nothing read yet stands. One honest panel each. */
export function NothingYet({ stage, games, onRetry }) {
  if (stage === "no_games") {
    return (
      <CoachFileEmpty
        what="Your coach has not read any of your games yet."
        testid="progress-empty"
      />
    );
  }
  if (stage === "reading") {
    const n = games?.being_read || 0;
    return (
      <section className={PANEL} data-testid="progress-reading" role="status">
        <h2 className="font-heading text-lead text-foreground">
          Your coach is reading {n === 1 ? "your game" : `${n} of your games`} now.
        </h2>
        <p className="mt-2 max-w-[600px] text-body text-muted-foreground">
          When the first one is done, this page shows what your coach saw in it.
        </p>
        <div className="mt-5 flex flex-wrap gap-3">
          <button type="button" className={PRIMARY} onClick={onRetry}>
            <RotateCcw className="h-4 w-4" aria-hidden="true" /> Check again
          </button>
          <Link to="/play-with-coach" className={SECONDARY}>
            <Swords className="h-4 w-4" aria-hidden="true" /> Play a game
          </Link>
        </div>
      </section>
    );
  }
  if (stage === "waiting") {
    return (
      <section className={PANEL} data-testid="progress-waiting">
        <h2 className="font-heading text-lead text-foreground">
          Your games are in. Your coach has not read them yet.
        </h2>
        <p className="mt-2 max-w-[600px] text-body text-muted-foreground">
          Open one of them, or play a game with your coach.
        </p>
        <div className="mt-5 flex flex-wrap gap-3">
          <Link to="/games" className={PRIMARY}>See my games</Link>
          <Link to="/play-with-coach" className={SECONDARY}>
            <Swords className="h-4 w-4" aria-hidden="true" /> Play a game
          </Link>
        </div>
      </section>
    );
  }
  return null;
}

/** Nothing loaded. Says what failed, never that the student has nothing. */
export function CouldNotLoad({ onRetry }) {
  return (
    <section className={PANEL} data-testid="progress-load-error" role="status">
      <h2 className="font-heading text-lead text-foreground">Your progress did not load.</h2>
      <p className="mt-2 text-body text-muted-foreground">
        Your games and your work are safe. Please try again.
      </p>
      <button type="button" className={`${PRIMARY} mt-5`} onClick={onRetry}>
        <RotateCcw className="h-4 w-4" aria-hidden="true" /> Try again
      </button>
    </section>
  );
}

export function WorkingOn({ data, gamesRead, onRetry }) {
  if (!data) return null;
  if (data.status === "unavailable") return <CouldNotLoad onRetry={onRetry} />;
  if (data.status === "none") {
    const few = typeof gamesRead === "number" && gamesRead < 5;
    return (
      <section className={PANEL} data-testid="progress-no-objective">
        <p className="cg-eyebrow">What we are working on</p>
        <p className="mt-3 max-w-[640px] text-lead text-foreground">{data.message}</p>
        <Link to={few ? "/import" : "/games"} className={`${PRIMARY} mt-5`}>
          {few ? (
            <><Download className="h-4 w-4" aria-hidden="true" /> Bring in my games</>
          ) : (
            "Look at my games"
          )}
        </Link>
      </section>
    );
  }
  return (
    <section
      className={`${PANEL} border-emerald-600/30 dark:border-emerald-400/25`}
      data-testid="progress-working-on"
    >
      <p className="cg-eyebrow">What we are working on</p>
      <h2 className="mt-3 font-heading text-title text-foreground">{data.title}</h2>
      {data.what_to_do && (
        <p className="mt-3 max-w-[720px] text-lead text-foreground/90" data-testid="progress-what-to-do">
          {data.what_to_do}
        </p>
      )}
      <div className="mt-5 border-t border-border/60 pt-4">
        <p className="text-body text-muted-foreground" data-testid="progress-why">
          <span className="font-semibold text-foreground">Why this: </span>
          {data.why}
        </p>
      </div>
      <Link to="/learn" className={`${PRIMARY} mt-5`} data-testid="progress-to-learn">
        Work on it <ArrowRight className="h-4 w-4" aria-hidden="true" />
      </Link>
    </section>
  );
}

export function WhatChanged({ data, since }) {
  if (!data) return null;
  return (
    <section className={PANEL} data-testid="progress-change" data-status={data.status}>
      <p className="cg-eyebrow">{since ? `Since ${since}` : "What has changed"}</p>
      <h2 className="mt-3 font-heading text-title text-foreground">{data.headline}</h2>
      {data.fact && (
        <p className="mt-3 text-body text-foreground" data-testid="progress-fact">{data.fact}</p>
      )}
      <p className="mt-2 text-body text-muted-foreground">{data.detail}</p>
      {data.game?.href && (
        <Link to={data.game.href} className={`${SECONDARY} mt-5`} data-testid="progress-change-game">
          {data.game.label} <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </Link>
      )}
    </section>
  );
}

const STEP_LOOK = {
  done: { Icon: Check, cls: "border-emerald-600/40 text-emerald-700 dark:text-emerald-400", say: "done" },
  shown: { Icon: ShieldCheck, cls: "border-emerald-600/40 text-emerald-700 dark:text-emerald-400", say: "seen in your games" },
  not_yet: { Icon: Circle, cls: "border-border text-muted-foreground", say: "not yet" },
  unknown: { Icon: Clock3, cls: "border-border text-muted-foreground", say: "not known yet" },
};

/** Four separate things. None of them fills in for another. */
export function Steps({ steps }) {
  if (!steps?.length) return null;
  return (
    <section className={PANEL} data-testid="progress-steps">
      <p className="cg-eyebrow">How far you have got with it</p>
      <ol className="mt-4 divide-y divide-border/60">
        {steps.map((step) => {
          const { Icon, cls, say } = STEP_LOOK[step.state] || STEP_LOOK.unknown;
          return (
            <li
              key={step.key}
              className="flex items-start gap-3 py-3.5 first:pt-0 last:pb-0"
              data-testid={`progress-step-${step.key}`}
              data-state={step.state}
            >
              <span className={`mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full border ${cls}`}>
                <Icon className="h-3.5 w-3.5" aria-label={say} role="img" />
              </span>
              <span className="min-w-0">
                <span className="block text-body font-semibold text-foreground">{step.label}</span>
                <span className="block text-note text-muted-foreground">{step.text}</span>
              </span>
            </li>
          );
        })}
      </ol>
      <p className="mt-4 border-t border-border/60 pt-4 text-note text-muted-foreground">
        Only the last one counts as getting better. Practice helps you get there.
      </p>
    </section>
  );
}

export function Strengths({ items }) {
  if (!items?.length) return null;
  return (
    <section className={PANEL} data-testid="progress-strengths">
      <p className="cg-eyebrow">What you do well</p>
      <ul className="mt-4 divide-y divide-border/60">
        {items.map((item) => (
          <li
            key={item.text}
            className="flex flex-wrap items-start justify-between gap-x-5 gap-y-1 py-3.5 first:pt-0 last:pb-0"
          >
            <span className="flex min-w-0 flex-1 basis-[230px] items-start gap-3">
              <Star className="mt-1 h-4 w-4 shrink-0 text-emerald-700 dark:text-emerald-400" aria-hidden="true" />
              <span className="text-body text-foreground">{item.text}</span>
            </span>
            {item.href && (
              <Link
                to={item.href}
                className="cg-link min-h-11 items-center pl-7 text-note sm:min-h-0 sm:pl-0 sm:pt-1"
              >
                See the move <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
