/**
 * PROGRESS 2 — the coach's story of you, on a page of its own.
 *
 * Mohit, 10 Dec 2026: the rebuilt pages go on the live site as second pages,
 * for his account only, and nothing already there may change. So this is a
 * separate route and a separate file: /progress (UnifiedProgress.jsx) and
 * GET /api/player/progress/student are not touched by it, and the gate is the
 * server's — `GET /api/progress-2/story` answers 404 for anyone else, which
 * is what sends this page to its "nothing here" state.
 *
 * One read fills the page. When the student's own games do not yet give a
 * story, the server sends the practice example instead and says whose games
 * it is about; an empty page is never shown.
 */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import Layout from "@/components/Layout";
import Story from "@/progress2/Story";
import { API } from "@/App";
import "@/styles/coach-palette.css";

export default function ProgressTwo({ user }) {
  const [story, setStory] = useState(null);
  const [state, setState] = useState("loading");
  /* Bumped by "Try again": setting a value to what it already is does not
     re-run the effect (ad found that on Home 2). */
  const [tries, setTries] = useState(0);

  useEffect(() => {
    let live = true;
    setState("loading");
    setStory(null);
    fetch(`${API}/progress-2/story`, { credentials: "include" })
      .then((res) => {
        if (res.status === 404) throw new Error("not-for-you");
        if (!res.ok) throw new Error(String(res.status));
        return res.json();
      })
      .then((data) => {
        if (!live) return;
        setStory(data?.story || null);
        setState(data?.story ? "ready" : "empty");
      })
      .catch((err) => { if (live) setState(err.message === "not-for-you" ? "hidden" : "failed"); });
    return () => { live = false; };
  }, [user?.user_id, tries]);

  /* What the student typed, in their own words. It lands in the store the
     rest of the coach already reads. The move it is about goes with it, so
     the server reads his words on that board and answers them (14 Dec: it
     used to thank him and say the same thing to anything). */
  const onAnswer = useCallback(async (questionId, said) => {
    const res = await fetch(`${API}/progress-2/said`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question_id: questionId,
        question: story?.ask?.question || "",
        said,
        game_id: story?.ask?.game_id ?? null,
        ply: story?.ask?.ply ?? null,
      }),
    });
    if (!res.ok) throw new Error("not saved");
    return res.json();
  }, [story]);

  if (state === "hidden") {
    return (
      <Layout user={user}>
        <div className="cg-page mx-auto max-w-[34rem] py-16">
          <p className="text-body text-muted-foreground">
            There{"’"}s nothing here.{" "}
            <Link to="/progress" className="text-primary underline underline-offset-4">Go to Progress</Link>.
          </p>
        </div>
      </Layout>
    );
  }

  return (
    <Layout user={user}>
      <div className="cg-coach-surface experience-page cg-page" data-testid="progress-two">
        <div className="mx-auto max-w-[34rem]">
          <h1 className="cg-editorial text-title text-foreground">Your chess, as I see it</h1>

          {state === "loading" && (
            <p className="mt-6 text-body text-muted-foreground">Reading your games{"…"}</p>
          )}
          {state === "failed" && (
            <p className="mt-6 text-body text-muted-foreground">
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
            <p className="mt-6 text-body text-muted-foreground">
              I haven{"’"}t got enough of your games to tell you this yet. Play one and come back.
            </p>
          )}
        </div>

        {state === "ready" && story && <Story story={story} onAnswer={onAnswer} />}
      </div>
    </Layout>
  );
}
