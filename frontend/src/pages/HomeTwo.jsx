/**
 * HOME 2 — the coach talking, on a page of its own.
 *
 * Mohit, 10 Dec 2026: the new Home goes on the live site as a second page,
 * for his account only, and nothing already there may change. So this is a
 * separate route and a separate file: /home and HomePageNew.jsx are not
 * touched by it, and the gate is the server's (`GET /api/page-two`), not a
 * hidden menu item.
 *
 * `GET /api/home-2/talk` is the student's own talk when his games give one:
 * a moment out of his newest game, one question, one reply that teaches,
 * then a game (ad, 10 Dec). When they do not, the same endpoint falls back to
 * one of the two written talks about a stranger's public games
 * (smartchesscoach-93) -- and then the label above the talk says so, because
 * without it those read as if they were about your own games. The two
 * practice talks stay reachable from the link under a student's own talk.
 *
 * Two things this page deliberately does NOT do, both found by Game Review
 * playing the talk on the test copy:
 *   - it never reloads itself. A talk that starts over because a tab was
 *     left for half a minute is worse than no talk.
 *   - it answers the last button. When the coach has nothing more to send,
 *     the page says the talk is done rather than going quiet.
 */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import Layout from "@/components/Layout";
import HomeConversation from "@/components/Home/conversation/HomeConversation";
import { useTalkMemory } from "@/components/Home/conversation/coachMemory";
import { API } from "@/App";
import "@/styles/coach-palette.css";

const WHICH = [
  { id: "a", label: "Player A" },
  { id: "b", label: "Player B" },
];

export default function HomeTwo({ user }) {
  /* "" means whatever the coach has for this student; "a"/"b" ask for a
     practice talk by name. */
  const [which, setWhich] = useState("");
  const [talk, setTalk] = useState(null);
  const [state, setState] = useState("loading");
  /* Bumped by "Try again". Setting `which` to the value it already has does
     not re-run the effect, so the button did nothing (ad, 10 Dec). */
  const [tries, setTries] = useState(0);
  const [done, setDone] = useState(false);
  const [viewAs, setViewAs] = useState(false);

  useEffect(() => {
    let live = true;
    setState("loading");
    setDone(false);
    setTalk(null);
    // The student's own day, so the coach's "today" is the day card's today.
    let tz = "";
    try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { tz = ""; }
    const query = which ? `?which=${which}` : `?tz=${encodeURIComponent(tz)}`;
    fetch(`${API}/home-2/talk${query}`, { credentials: "include" })
      .then((res) => {
        if (res.status === 404) throw new Error("not-for-you");
        if (!res.ok) throw new Error(String(res.status));
        return res.json();
      })
      .then((data) => {
        if (!live) return;
        setTalk(data?.conversation || null);
        setViewAs(Boolean(data?.view_as));
        setState(data?.conversation ? "ready" : "empty");
      })
      .catch((err) => { if (live) setState(err.message === "not-for-you" ? "hidden" : "failed"); });
    return () => { live = false; };
  }, [which, tries]);

  const onDone = useCallback(() => setDone(true), []);
  /* Coach memory hears that a talk from his own games was on screen. This page
     has no day steps beside such a talk, so nothing here is a skip. */
  const [seenRef, onFirstTouch] = useTalkMemory(talk, viewAs, "home_2");
  /* His own games, or a stranger's. Everything the page says about whose
     games these are hangs on this one answer from the server. */
  const mine = !!talk?.mine;
  /* A day with no move to talk about: the coach names today's step. It is
     about this student, so it is not labelled a practice talk. */
  const ownDay = !!talk?.day;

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

  return (
    <Layout user={user}>
      <div className="cg-coach-surface experience-page cg-page" data-testid="home-two">
        <div className="mx-auto max-w-[34rem]">
          {/* Whose games these are. Said plainly, above everything, because
              the talk itself is written in the second person. */}
          {!mine && !ownDay && (
            <>
              <p className="text-meta uppercase tracking-[0.2em] text-muted-foreground">
                {talk?.label || "A practice talk, not about your games"}
              </p>

              <div className="mt-3 flex gap-2">
                {WHICH.map((w) => (
                  <button
                    key={w.id}
                    type="button"
                    onClick={() => setWhich(w.id)}
                    data-testid="home-two-which"
                    className={`rounded-control border px-3 py-1.5 text-meta font-medium transition-colors ${
                      (which || "a") === w.id
                        ? "border-primary text-primary"
                        : "border-border text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {w.label}
                  </button>
                ))}
              </div>
            </>
          )}

          <div className="mt-8">
            {state === "loading" && (
              <p className="text-body text-muted-foreground">Getting your coach{"…"}</p>
            )}
            {state === "failed" && (
              <p className="text-body text-muted-foreground">
                Your coach isn{"’"}t answering just now.{" "}
                <button
                  type="button"
                  onClick={() => setTries((n) => n + 1)}
                  className="font-semibold text-primary underline underline-offset-4"
                >
                  Try again
                </button>
              </p>
            )}
            {state === "empty" && (
              <p className="text-body text-muted-foreground">No talk ready for this player yet.</p>
            )}
          </div>
        </div>

        {state === "ready" && talk && (
          <div ref={seenRef}>
            <HomeConversation
              talk={talk}
              answerPath="/home-2/talk/answer"
              onFirstTouch={onFirstTouch}
              onDone={onDone}
            />
          </div>
        )}

        {state === "ready" && mine && (
          /* The practice talks stay one tap away, under his own, so nobody
             has to remember a URL to see them. */
          <div className="mx-auto mt-10 max-w-[34rem]">
            <button
              type="button"
              onClick={() => setWhich("a")}
              data-testid="home-two-practice"
              className="text-meta text-muted-foreground underline underline-offset-4 transition-colors hover:text-foreground"
            >
              See a practice talk instead
            </button>
          </div>
        )}

        {done && (
          <div className="mx-auto mt-8 max-w-[34rem]">
            <p className="cg-editorial text-lead leading-relaxed text-foreground">
              That{"’"}s us for today.
            </p>
            <div className="mt-4 flex flex-wrap gap-2.5">
              {/* Play with Coach 2, not Play with Coach: the second pages
                  are meant to be walked through in one go. The same gate
                  opens both, so this can't land anyone on a 404. */}
              <Link
                to="/play-with-coach-2"
                className="rounded-control border border-border px-4 py-2.5 text-note font-medium text-foreground transition-colors hover:border-primary hover:text-primary"
              >
                Play a game
              </Link>
              <Link
                to="/home"
                className="rounded-control border border-border px-4 py-2.5 text-note font-medium text-foreground transition-colors hover:border-primary hover:text-primary"
              >
                Back to Home
              </Link>
            </div>
          </div>
        )}
      </div>
    </Layout>
  );
}
