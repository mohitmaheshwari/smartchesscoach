/**
 * PROGRESS — what the coach knows about you, and what is changing.
 *
 * Learn owns the lessons. This page answers: what are we working on, why, and
 * is it showing up in my own games?
 *
 * One read, GET /progress/student, fills the page. It used to be gated on the
 * phase-8 journey being on, and between that gate and its apology page nobody
 * saw any progress at all. There is no gate now: whatever the coach has is
 * shown, and "no games yet" is only said when the server says so AND it has
 * nothing else to show.
 */
import { useCallback, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";

import Layout from "@/components/Layout";
import ProgressDetails from "@/components/progress/ProgressDetails";
import {
  CouldNotLoad,
  NothingYet,
  Steps,
  Strengths,
  WhatChanged,
  WorkingOn,
} from "@/components/progress/StudentProgress";
import { API } from "@/App";
import { ANALYTICS_EVENTS, trackCurriculum } from "@/lib/analytics";

const NOTHING_YET = ["no_games", "reading", "waiting"];

export default function UnifiedProgress({ user }) {
  const [data, setData] = useState(null);
  const [state, setState] = useState("loading");
  const [tries, setTries] = useState(0);
  const retry = useCallback(() => setTries((n) => n + 1), []);

  useEffect(() => {
    trackCurriculum(ANALYTICS_EVENTS.PROGRESS_VIEWED, {
      surface: "progress",
      decision_source: "progress_student",
    });
  }, []);

  useEffect(() => {
    let alive = true;
    setState("loading");
    fetch(`${API}/progress/student`, { credentials: "include" })
      .then((r) => {
        if (!r.ok) throw new Error("Progress request failed");
        return r.json();
      })
      .then((body) => {
        if (!alive) return;
        if (!body?.stage) throw new Error("Invalid progress response");
        setData(body);
        setState("ready");
      })
      .catch(() => alive && setState("error"));
    return () => { alive = false; };
  }, [user?.user_id, tries]);

  if (state === "loading") {
    return (
      <Layout user={user}>
        <div className="grid h-[60vh] place-items-center" aria-label="Loading progress">
          <Loader2 className="h-6 w-6 animate-spin text-emerald-600" />
        </div>
      </Layout>
    );
  }

  const ready = state === "ready";
  const nothingYet = ready && NOTHING_YET.includes(data.stage);
  const failed = !ready || (data.stage === "unknown" && data.working_on?.status !== "ready");
  const readingMore = ready && data.stage === "read" ? data.games?.being_read || 0 : 0;

  return (
    <Layout user={user}>
      <div
        className="experience-page experience-progress-page cg-page space-y-5 md:space-y-6"
        data-testid="progress-page"
        data-stage={ready ? data.stage : "error"}
      >
        <header>
          <p className="cg-eyebrow">Progress</p>
          <h1 className="cg-title">
            {nothingYet || failed ? "Your progress" : "What we are working on, and what is changing"}
          </h1>
          {readingMore > 0 && (
            <p className="mt-2 text-note text-muted-foreground" data-testid="progress-reading-more">
              {readingMore === 1
                ? "Your coach is still reading one of your games."
                : `Your coach is still reading ${readingMore} of your games.`}
            </p>
          )}
        </header>

        {failed ? (
          <CouldNotLoad onRetry={retry} />
        ) : nothingYet ? (
          <NothingYet stage={data.stage} games={data.games} onRetry={retry} />
        ) : (
          <>
            <WorkingOn data={data.working_on} gamesRead={data.games?.read} onRetry={retry} />
            {data.change && (
              <div className="grid items-start gap-5 md:gap-6 lg:grid-cols-2">
                <WhatChanged data={data.change} since={data.working_on?.since} />
                <Steps steps={data.steps} />
              </div>
            )}
          </>
        )}

        {ready && <Strengths items={data.strengths} />}
        {ready && !nothingYet && <ProgressDetails habits={data.other_habits} />}
      </div>
    </Layout>
  );
}
