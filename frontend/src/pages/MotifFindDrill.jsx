/**
 * SPOTTING a pin or skewer (docs/pin_skewer_drill_scope.md)
 *
 * THE OTHER HALF of pages/MotifDrill.jsx, and the difference is the whole
 * reason both exist. That page teaches AVOIDING these shapes: it replays
 * positions the player walked into, non-interactively, from
 * motif_profile_service.get_drills(). This page teaches FINDING them: positions
 * where the engine's best move was a pin or a skewer and the player did not
 * play it, from the opportunity gate. Two sides of one shape, which is what the
 * motif-profile backlog asked for.
 *
 * Routed at /training/find/:motif. Do not merge the two into one page with a
 * mode flag -- one is a replay and one is a question, and they share no state.
 *
 * Positions come from GET /api/training/motif-drill/:motif -- his own games
 * first, then other players' games, then Lichess. The answer is never in that
 * payload; POST /api/training/motif-drill/attempt grades the move and is the
 * only place the answer appears.
 *
 * The question names the shape on purpose. This drill is given to a player
 * already measured as missing these, so asking him to notice unaided would
 * reproduce the miss. Telling him where to look and making him execute is the
 * drill.
 *
 * NO NUMBERS anywhere the player can see -- not a score, not a count, not
 * "3 of 10". MotifFindDrill.test.jsx asserts it. (Until 2026-12-01 this
 * header claimed a test already did; there was no test file for this page at
 * all, which is exactly how an authored string drifts without erroring.)
 *
 * THE ANSWER IS DRAWN, NOT ONLY NAMED (2026-12-01). Mohit, on the live page:
 * "very very bad UX, completely rough". The worst of it was not the spacing.
 * Getting it wrong printed "The move was Be3." under a board still showing
 * the move he had just played, so he had to find the answer a second time,
 * unaided, in his head. Now a wrong answer puts the ORIGINAL position back
 * with two arrows on it -- red for what he played, green for the move -- and
 * the board is the explanation rather than a decoration above one.
 *
 * Two smaller faults fixed with it:
 *   - LichessBoard defaults showCoordinates to TRUE, which labels all 64
 *     squares. Its own comment calls that "clutter on a board you are actually
 *     playing on". This page never overrode it. Now: edge coordinates only.
 *   - The question and the verdict were the same amber card, so the eye could
 *     not tell the prompt from the answer.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Chess } from "chess.js";
import LichessBoard from "@/components/LichessBoard";
import { API } from "@/App";
import Layout from "@/components/Layout";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { ArrowLeft, ArrowRight, Check, X } from "lucide-react";

// Two sources, one page. `motif` serves pin and skewer from positions this
// player's own games produced; `theme` serves topics our own games cannot prove
// -- king_safety has 151 community puzzles and 341 coach positions and not one
// passes verification, because there is no king-safety prover. Those come from
// Lichess, where the proof already exists. docs/home_session_scope.md
const SOURCES = {
  motif: { list: "training/motif-drill", attempt: "training/motif-drill/attempt" },
  theme: { list: "training/theme", attempt: "training/theme/attempt" },
};

const TOPIC_TITLES = {
  king_safety: "Keeping your king safe",
  tactical_oversight: "Seeing one move deeper",
  missed_tactic: "Spotting tactics",
  piece_safety: "Keeping pieces safe",
};

const TITLES = {
  pin: "Pins",
  skewer: "Skewers",
};

/** "e2e4" -> ["e2", "e4"]. Anything else -> null, so a bad value draws nothing. */
const squaresOf = (uci) => {
  const s = String(uci || "");
  return /^[a-h][1-8][a-h][1-8]/.test(s) ? [s.slice(0, 2), s.slice(2, 4)] : null;
};

function Shell({ user, children, testid }) {
  return (
    <Layout user={user}>
      <div
        className="experience-page experience-learning-page mx-auto max-w-5xl px-5 py-8 lg:px-8"
        data-testid={testid}
      >
        {children}
      </div>
    </Layout>
  );
}

export default function MotifFindDrill({ user, source = "motif" }) {
  const api = SOURCES[source] || SOURCES.motif;
  const navigate = useNavigate();
  const { motif: rawMotif, topic: rawTopic } = useParams();
  const raw = source === "theme" ? rawTopic : rawMotif;
  const motif = String(raw || "").toLowerCase();
  // The daily plan (docs/daily_coach_plan_scope.md) opens "theme-<idea>"
  // topics with its own count, and sends him back to today when he is done.
  const [searchParams] = useSearchParams();
  const count = Math.max(1, Math.min(Number(searchParams.get("count")) || 10, 20));
  const fromToday = searchParams.get("from") === "today";
  const dailyIdea = source === "theme" && motif.startsWith("theme-");
  const [lesson, setLesson] = useState({ title: "", blurb: "" });

  const [loading, setLoading] = useState(true);
  const [state, setState] = useState("ready");
  const [positions, setPositions] = useState([]);
  const [idx, setIdx] = useState(0);
  const [phase, setPhase] = useState("solving");   // solving | reason | done
  const [verdict, setVerdict] = useState(null);
  const [moveUci, setMoveUci] = useState("");
  const [boardFen, setBoardFen] = useState("");
  const [error, setError] = useState("");

  const position = positions[idx] || null;
  const submitRef = useRef(null);

  useEffect(() => {
    let live = true;
    setLoading(true);
    fetch(`${API}/${api.list}/${motif}?count=${count}`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("unavailable"))))
      .then((data) => {
        if (!live) return;
        setPositions(data.positions || []);
        setState(data.state || "ready");
        setLesson({ title: data.title || "", blurb: data.blurb || "" });
      })
      .catch(() => live && setError("This drill could not be loaded."))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [motif, count]);

  const wrong = phase === "done" && verdict && !verdict.correct;

  /* The board shows the position until a move is made, then the move, so he
     sees what he played while he reads the verdict. EXCEPT when he was wrong:
     then it goes back to the position the question was asked about, because
     that is the only board the answer is a legal move on. */
  const shownFen = wrong ? position?.fen || "" : boardFen || position?.fen || "";

  /* Red for what he played, green for the move. Colour NAMES, never hex --
     LichessBoard maps names to chessground brushes and silently turns an
     unrecognised value blue (memory: one-chessboard, 2026-11-26). */
  const arrows = useMemo(() => {
    if (!wrong) return [];
    const out = [];
    const played = squaresOf(moveUci);
    const answer = squaresOf(verdict && verdict.answer_uci);
    if (played) out.push([played[0], played[1], "red"]);
    if (answer) out.push([answer[0], answer[1], "green"]);
    return out;
  }, [wrong, moveUci, verdict]);

  const orientation = useMemo(
    () => (position?.to_move === "black" ? "black" : "white"),
    [position]
  );

  const onDrop = useCallback(
    (from, to) => {
      if (!position || phase !== "solving") return false;
      const game = new Chess(position.fen);
      let played;
      try {
        played = game.move({ from, to, promotion: "q" });
      } catch {
        return false;
      }
      if (!played) return false;
      setBoardFen(game.fen());
      const uci = `${played.from}${played.to}${played.promotion || ""}`;
      setMoveUci(uci);
      // A daily idea asks no reason: grade the move straight away.
      if ((position.reason_options || []).length === 0) {
        submitRef.current(null, uci);
      } else {
        setPhase("reason");
      }
      return true;
    },
    [position, phase]
  );

  const submit = useCallback(
    async (reasonId, uciOverride) => {
      if (!position) return;
      setError("");
      try {
        const res = await fetch(`${API}/${api.attempt}`, {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            position_id: position.position_id,
            move_uci: uciOverride || moveUci,
            reason_id: reasonId || null,
            topic: source === "theme" ? motif : null,
          }),
        });
        if (!res.ok) throw new Error("rejected");
        setVerdict(await res.json());
        setPhase("done");
      } catch {
        setError("That answer could not be sent. Try again.");
      }
    },
    [position, moveUci, motif, source]
  );
  submitRef.current = submit;

  // Completion, not just opening (docs/coaching_intelligence_scope.md, 1a).
  const completed = useRef(false);
  useEffect(() => {
    if (completed.current || loading || !positions.length || idx < positions.length) return;
    completed.current = true;
    track(ANALYTICS_EVENTS.THEME_SET_COMPLETED, {
      content_kind: dailyIdea ? "daily_idea" : source, total_items: positions.length,
      surface: fromToday ? "day_card" : "direct",
    });
  }, [loading, positions.length, idx, dailyIdea, source, fromToday]);

  const next = useCallback(() => {
    setVerdict(null);
    setMoveUci("");
    setBoardFen("");
    setPhase("solving");
    setIdx((i) => i + 1);
  }, []);

  const title = source === "theme"
    ? TOPIC_TITLES[motif] || (dailyIdea ? lesson.title || "Today's idea" : undefined)
    : TITLES[motif];

  if (!title) {
    return (
      <Shell user={user}>
        <p className="text-body text-foreground">There is no drill for that.</p>
      </Shell>
    );
  }

  if (loading) {
    return (
      <Shell user={user}>
        {/* A board-shaped hole, so the page does not jump when it arrives. */}
        <div className="h-5 w-28 animate-pulse rounded bg-foreground/10" />
        <div className="mt-6 aspect-square w-full max-w-[520px] animate-pulse rounded-2xl bg-foreground/5" />
      </Shell>
    );
  }

  // "Nothing tagged yet" and "you have solved these" are different things and
  // are told apart, so a migration that has not run cannot look like a
  // finished drill.
  // Every puzzle of today's task answered: back to the day card, which ticks it.
  if (!position && fromToday && idx > 0) {
    return (
      <Shell user={user} testid="motif-find-drill-today-done">
        <p className="text-lead text-foreground">That is today&rsquo;s set done.</p>
        <button onClick={() => navigate("/home")} className="cg-primary-action mt-5">
          Back to today <ArrowRight className="h-4 w-4" strokeWidth={2} />
        </button>
      </Shell>
    );
  }

  if (!position) {
    const message =
      state === "exhausted"
        ? "You have worked through the ones we have. Play some games and we will find more."
        : state === "not_tagged"
        ? "This drill is not ready yet."
        : "There is nothing to practise here right now.";
    return (
      <Shell user={user} testid="motif-find-drill-empty">
        <p className="max-w-md text-lead text-foreground">{message}</p>
        <button onClick={() => navigate("/lab")} className="cg-primary-action mt-5">
          Back to the lab <ArrowRight className="h-4 w-4" strokeWidth={2} />
        </button>
      </Shell>
    );
  }

  const fromOwnGame = position.source === "own_game";

  return (
    <Shell user={user} testid="motif-find-drill">
      <button
        onClick={() => navigate(fromToday ? "/home" : "/training")}
        className="inline-flex items-center gap-1.5 text-meta uppercase tracking-wider text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeft className="h-3.5 w-3.5" strokeWidth={2.2} /> Back
      </button>

      <h1 className="mt-3 text-title font-semibold text-foreground">{title}</h1>

      {dailyIdea && lesson.blurb && (
        <p className="mt-2 max-w-2xl text-note text-muted-foreground" data-testid="motif-find-drill-idea">
          {lesson.blurb}
        </p>
      )}

      {/* The prompt, stated once, in the reading column. Deliberately NOT the
          amber of the verdict: the question and the answer were the same card
          before this, and the eye could not tell them apart. */}
      <p className="mt-4 max-w-2xl text-lead leading-snug text-foreground">
        {position.question}
      </p>

      <div className="mt-7 grid gap-7 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start lg:gap-9">
        <div>
          <div className="aspect-square w-full max-w-[520px] overflow-hidden rounded-xl ring-1 ring-border">
            <LichessBoard
              fen={shownFen}
              orientation={orientation}
              onMove={(m) => m && onDrop(m.from, m.to)}
              interactive={phase === "solving"}
              viewOnly={phase !== "solving"}
              showDests={phase === "solving"}
              arrows={arrows}
              // All 64 squares labelled is clutter on a board being played on;
              // the edge letters and numbers are what every chess site shows.
              showCoordinates={false}
              edgeCoordinates
            />
          </div>

          {/* Left-aligned, not justify-between: once the task line goes the
              chip was left floating alone against the right edge. */}
          <div className="mt-3 flex max-w-[520px] flex-wrap items-center gap-3">
            {phase === "solving" && (
              <p className="text-note text-muted-foreground">{position.task_line}</p>
            )}
            {fromOwnGame && (
              <span className="rounded-full border border-border px-2.5 py-1 text-meta uppercase tracking-wider text-muted-foreground">
                From your own game
              </span>
            )}
          </div>
        </div>

        <div className="lg:sticky lg:top-8">
          {phase === "solving" && (
            <div className="rounded-xl border border-dashed border-border p-5">
              <p className="text-note text-muted-foreground">
                Make the move on the board when you see it.
              </p>
            </div>
          )}

          {phase === "reason" && (
            <div className="rounded-xl border border-border bg-card p-5" data-testid="motif-find-drill-reason">
              <p className="text-note font-medium text-foreground">{position.reason_prompt}</p>
              <div className="mt-4 space-y-2">
                {(position.reason_options || []).map((option) => (
                  <button
                    key={option.id}
                    onClick={() => submit(option.id)}
                    className="min-h-[48px] w-full rounded-lg border border-border px-4 py-3 text-left text-note text-foreground transition-all hover:-translate-y-px hover:border-amber-500 hover:bg-amber-500/5"
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {phase === "done" && verdict && (
            <div
              className={`overflow-hidden rounded-xl border ${
                verdict.correct ? "border-emerald-500/40" : "border-amber-500/40"
              }`}
              data-testid="motif-find-drill-verdict"
            >
              <div
                className={`flex items-center gap-2.5 px-5 py-4 ${
                  verdict.correct ? "bg-emerald-500/10" : "bg-amber-500/10"
                }`}
              >
                <span
                  className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${
                    verdict.correct ? "bg-emerald-500/20" : "bg-amber-500/20"
                  }`}
                >
                  {verdict.correct ? (
                    <Check className="h-4 w-4 text-emerald-600" strokeWidth={2.6} />
                  ) : (
                    <X className="h-4 w-4 text-amber-600" strokeWidth={2.6} />
                  )}
                </span>
                <p className="text-lead font-semibold leading-tight text-foreground">
                  {verdict.correct
                    ? verdict.accepted_as === "also_works"
                      ? "That works too."
                      : "That is the move."
                    : "Not this one."}
                </p>
              </div>

              <div className="space-y-3 px-5 py-4">
                {verdict.correct && verdict.accepted_as === "also_works" && (
                  <p className="text-note text-foreground">It makes the same line.</p>
                )}

                {!verdict.correct && verdict.answer_san && (
                  // The arrows on the board carry this; the words name it.
                  <p className="text-note text-foreground">
                    The move was{" "}
                    <strong className="font-semibold">{verdict.answer_san}</strong>
                    {arrows.length > 1 ? (
                      <span className="text-muted-foreground"> — green on the board.</span>
                    ) : null}
                  </p>
                )}

                {verdict.belief_lead && (
                  <p className="text-note text-foreground">{verdict.belief_lead}</p>
                )}
                {verdict.correction && (
                  <p className="text-note text-foreground">{verdict.correction}</p>
                )}

                {verdict.teaching && (
                  <p className="border-t border-border pt-3 text-note text-muted-foreground">
                    {verdict.teaching}
                  </p>
                )}

                <button onClick={next} className="cg-primary-action mt-1 w-full justify-center">
                  Next one <ArrowRight className="h-4 w-4" strokeWidth={2} />
                </button>
              </div>
            </div>
          )}

          {error && (
            <p className="mt-4 text-note text-red-600 dark:text-red-400" role="alert">
              {error}
            </p>
          )}
        </div>
      </div>
    </Shell>
  );
}
