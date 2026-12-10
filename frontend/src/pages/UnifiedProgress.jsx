/**
 * PROGRESS, which the student knows as Your Chess Journey.
 *
 * Home answers "what should I do now?". This page answers "what has my coach
 * learned about me, and how am I developing?". Both read the same objective.
 *
 * One read, GET /progress/student, fills the page. Every section stands
 * alone: one with nothing behind it is left out, never drawn empty, and "no
 * games yet" is only said when the server says so.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import Layout from "@/components/Layout";
import CoachNote, { nowWorkingOn } from "@/components/chessjourney/CoachNote";
import Development from "@/components/chessjourney/Development";
import MoreNumbers from "@/components/chessjourney/MoreNumbers";
import PlayerBehind from "@/components/chessjourney/PlayerBehind";
import Situations from "@/components/chessjourney/Situations";
import Story from "@/components/chessjourney/Story";
import Strengths from "@/components/chessjourney/Strengths";
import { CouldNotLoad, NoObjective, NothingYet } from "@/components/chessjourney/states";
import { letterBoard } from "@/components/chessjourney/letterBoard";
import { API } from "@/App";
import { ANALYTICS_EVENTS, trackCurriculum } from "@/lib/analytics";
import "@/styles/chess-journey.css";

const NOTHING_YET = ["no_games", "reading", "waiting"];
const ASK_AGAIN_MS = 20000;
const FONTS = "/fonts/fonts.css";

const read = () =>
  fetch(`${API}/progress/student`, { credentials: "include" })
    .then((r) => {
      if (!r.ok) throw new Error("Progress request failed");
      return r.json();
    })
    .then((body) => {
      if (!body?.stage) throw new Error("Invalid progress response");
      return body;
    });

/** What the student typed at the end of their story, in their own words. */
const say = (story) => async (questionId, said) => {
  const r = await fetch(`${API}/progress/student/say`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question_id: questionId, question: story?.ask?.question || "", said }),
  });
  if (!r.ok) throw new Error("not saved");
  return r.json();
};

export default function UnifiedProgress({ user }) {
  const [data, setData] = useState(null);
  const [state, setState] = useState("loading");
  const [tries, setTries] = useState(0);
  const asked = useRef(false);
  const retry = useCallback(() => setTries((n) => n + 1), []);

  useEffect(() => {
    trackCurriculum(ANALYTICS_EVENTS.PROGRESS_VIEWED, {
      surface: "progress",
      decision_source: "progress_student",
    });
    if (!document.querySelector(`link[href="${FONTS}"]`)) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = FONTS;
      document.head.appendChild(link);
    }
  }, []);

  useEffect(() => {
    let alive = true;
    asked.current = false;
    setState("loading");
    read()
      .then((body) => {
        if (!alive) return;
        setData(body);
        setState("ready");
      })
      .catch(() => alive && setState("error"));
    return () => { alive = false; };
  }, [user?.user_id, tries]);

  // The coach is rewriting the letter. Look once more; only the letter changes.
  const ready = state === "ready";
  const updating = ready && Boolean(data.note?.updating);
  useEffect(() => {
    if (!updating || asked.current) return undefined;
    let alive = true;
    const t = setTimeout(() => {
      asked.current = true;
      read()
        .then((body) => {
          if (alive && body.note) setData((old) => ({ ...old, note: body.note }));
        })
        .catch(() => {});
    }, ASK_AGAIN_MS);
    return () => { alive = false; clearTimeout(t); };
  }, [updating]);

  const nothingYet = ready && NOTHING_YET.includes(data.stage);
  const failed = state === "error"
    || (ready && data.stage === "unknown" && !data.note && data.working_on?.status !== "ready");
  const whole = ready && !failed && !nothingYet;
  const { example, startWith } = ready ? letterBoard(data) : {};

  return (
    <Layout user={user} fullBleed>
      <div className="jy" data-testid="progress-page" data-stage={ready ? data.stage : state}>
        {state === "loading" ? (
          <div className="jy-wrap jy-top" aria-label="Loading your journey" role="status">
            <div className="jy-mast"><h1>Your Chess Journey</h1></div>
            <div className="jy-wait" aria-hidden="true"><i /><i /><i /></div>
          </div>
        ) : data?.story ? (
          // `data` is null when the read failed outright, and the error
          // state below is what that case renders.
          // The coach's story of this person replaces the page, it does not
          // sit on top of it: a story followed by eight score cards is still
          // a dashboard. Nothing else renders while there is one.
          <>
            <header className="jy-wrap jy-top"><div className="jy-mast"><h1>Your Chess Journey</h1></div></header>
            <Story story={data.story} onAnswer={say(data.story)} />
          </>
        ) : (
          <>
            <CoachNote
              note={ready ? data.note : null}
              games={ready && data.stage === "read" ? data.games : null}
              now={whole ? nowWorkingOn(data) : null}
              example={example}
            />
            {(failed || (whole && !data.note && !data.development && data.working_on?.status === "unavailable")) && <CouldNotLoad onRetry={retry} />}
            {nothingYet && <NothingYet stage={data.stage} games={data.games} onRetry={retry} />}
            {ready && <PlayerBehind player={data.player} startWith={startWith} />}
            {ready && <Situations items={data.situations} />}
            {ready && <Strengths items={data.strengths} />}
            {whole && <Development data={data} />}
            {whole && data.working_on?.status === "none" && !data.development?.objectives?.length && (
              <NoObjective message={data.working_on.message} gamesRead={data.games?.read} />
            )}
            {whole && <MoreNumbers habits={data.other_habits} />}
          </>
        )}
      </div>
    </Layout>
  );
}
