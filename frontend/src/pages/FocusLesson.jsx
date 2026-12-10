/**
 * FocusLesson: the idea first, puzzles later (Mohit, 2026-12-10).
 *
 *   1. The idea, in one sentence.
 *   2. The idea on a board: the student's own game when we have one that shows
 *      it, otherwise an example that says it is an example.
 *   3. Their turn, with help. A wrong move gets a nudge and another go.
 *   4. Now the puzzles.
 *
 * The words, the position and the marking all come from the server
 * (backend/services/focus_lesson.py). The right move is never sent here.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Chess } from "chess.js";
import { ArrowLeft, ArrowRight, Check } from "lucide-react";
import LichessBoard from "@/components/LichessBoard";
import Layout from "@/components/Layout";
import { API } from "@/App";

const PUZZLES = { href: "/training", label: "Practise this" };

const squares = (uci) =>
  /^[a-h][1-8][a-h][1-8]/.test(String(uci || "")) ? [uci.slice(0, 2), uci.slice(2, 4)] : null;

function after(fen, uci) {
  try {
    const game = new Chess(fen);
    game.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] || "q" });
    return game.fen();
  } catch {
    return null;
  }
}

export default function FocusLesson({ user }) {
  const navigate = useNavigate();
  const [lesson, setLesson] = useState(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [step, setStep] = useState("idea"); // idea | see | try | done
  const [playedFen, setPlayedFen] = useState(null);
  const [tries, setTries] = useState(0);
  const [sent, setSent] = useState(false);
  const [reply, setReply] = useState(null); // { accepted, coaching }

  useEffect(() => {
    let live = true;
    fetch(`${API}/training/focus-lesson`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("unavailable"))))
      .then((data) => live && setLesson(data))
      .catch(() => live && setFailed(true))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, []);

  const position = lesson?.position || null;
  const next = lesson?.next || null;

  // Met, or chosen to skip: either way the puzzles come next.
  const leave = useCallback(async () => {
    try {
      await fetch(`${API}/training/focus-lesson/done`, { method: "POST", credentials: "include" });
    } catch {
      // The lesson will simply be offered again.
    }
    navigate(next?.href || "/play-with-coach");
  }, [navigate, next]);

  const finishLabel = next ? "Now some puzzles" : "Try it in a game";

  const tryMove = useCallback(
    async (move) => {
      if (!position || !move || sent) return;
      const uci = `${move.from}${move.to}${move.promotion || ""}`;
      const fen = after(position.fen, uci);
      if (!fen) return;
      const attempt = tries + 1;
      setPlayedFen(fen);
      setSent(true);
      setReply(null);
      try {
        const res = await fetch(`${API}/training/focus-lesson/attempt`, {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ position_id: position.position_id, move: uci, tries: attempt }),
        });
        if (!res.ok) throw new Error("rejected");
        const out = await res.json();
        setTries(attempt);
        setReply(out);
        if (!out.accepted) setPlayedFen(null);
      } catch {
        setPlayedFen(null);
        setReply({ accepted: false, coaching: "That move could not be sent. Try again." });
      } finally {
        setSent(false);
      }
    },
    [position, sent, tries]
  );

  const solved = Boolean(reply?.accepted);

  // Red is the move that goes wrong, blue is what they can do about it.
  const arrows = useMemo(() => {
    if (step !== "see" || !position) return [];
    const out = [];
    const shown = squares(position.shown_uci);
    const answer = squares(position.reply_uci);
    if (shown) out.push([...shown, "red"]);
    if (answer) out.push([...answer, "blue"]);
    return out;
  }, [step, position]);

  if (loading) {
    return (
      <Shell user={user}>
        <div className="h-5 w-28 animate-pulse rounded bg-foreground/10" />
        <div className="mt-6 aspect-square w-full max-w-[520px] animate-pulse rounded-2xl bg-foreground/5" />
      </Shell>
    );
  }

  if (failed || !lesson?.available) {
    return (
      <Shell user={user}>
        <p className="max-w-md text-lead text-foreground" data-testid="focus-lesson-empty">
          {failed ? "This could not be loaded just now." : "There is no new idea waiting. You can go straight to practice."}
        </p>
        <button onClick={() => navigate(PUZZLES.href)} className="cg-primary-action mt-5">
          {PUZZLES.label} <ArrowRight className="h-4 w-4" strokeWidth={2} />
        </button>
      </Shell>
    );
  }

  const where = position?.from_your_game ? "From your own game" : "An example";
  const board = step === "try" && playedFen ? playedFen : position?.fen;

  return (
    <Shell user={user}>
      <button
        onClick={() => navigate("/home")}
        className="inline-flex min-h-[44px] items-center gap-1.5 text-note text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeft className="h-3.5 w-3.5" strokeWidth={2.2} /> Later
      </button>

      <div
        className={
          position
            ? "mt-3 grid gap-6 lg:grid-cols-[minmax(0,520px)_minmax(0,1fr)] lg:items-start lg:gap-10"
            : "mt-3 max-w-xl"
        }
      >
        {/* On a phone the words come first, then the board they are about. */}
        <div className={position ? "lg:order-2 lg:pt-2" : ""} aria-live="polite">
          {step === "idea" && (
            <section data-testid="focus-lesson-idea">
              <p className="text-note text-muted-foreground">{lesson.intro}</p>
              <h1 className="mt-2 text-title font-semibold leading-snug text-foreground">{lesson.principle}</h1>
              {lesson.not_when && (
                <p className="mt-4 text-note text-muted-foreground">
                  <span className="font-medium text-foreground">But: </span>
                  {lesson.not_when}
                </p>
              )}
              {lesson.no_position && <p className="mt-4 text-note text-foreground">{lesson.no_position}</p>}
              {position ? (
                <button onClick={() => setStep("see")} className="cg-primary-action mt-6">
                  Show me <ArrowRight className="h-4 w-4" strokeWidth={2} />
                </button>
              ) : (
                <button onClick={leave} className="cg-primary-action mt-6">
                  {finishLabel} <ArrowRight className="h-4 w-4" strokeWidth={2} />
                </button>
              )}
            </section>
          )}

          {step === "see" && (
            <section data-testid="focus-lesson-see">
              <p className="text-note text-muted-foreground">{where}</p>
              <p className="mt-2 text-lead leading-snug text-foreground">{position.line}</p>
              <Remember text={lesson.principle} />
              <button onClick={() => setStep("try")} className="cg-primary-action mt-6">
                Let me try <ArrowRight className="h-4 w-4" strokeWidth={2} />
              </button>
            </section>
          )}

          {step === "try" && !solved && (
            <section data-testid="focus-lesson-try">
              <p className="text-note text-muted-foreground">Your turn. You have the {position.to_move} pieces.</p>
              <p className="mt-2 text-lead leading-snug text-foreground">{position.question}</p>
              {reply && (
                <p
                  className="mt-4 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-note text-foreground"
                  data-testid="focus-lesson-nudge"
                >
                  {reply.coaching || "Not that one. Have another look."}
                </p>
              )}
            </section>
          )}

          {step === "try" && solved && (
            <section data-testid="focus-lesson-solved">
              <p className="flex items-center gap-2 text-lead font-semibold text-foreground">
                <Check className="h-5 w-5 shrink-0 text-emerald-600 dark:text-emerald-400" strokeWidth={2.4} />
                Good.
              </p>
              {reply.coaching && <p className="mt-2 text-note text-foreground">{reply.coaching}</p>}
              <button onClick={() => setStep("done")} className="cg-primary-action mt-6">
                Next <ArrowRight className="h-4 w-4" strokeWidth={2} />
              </button>
            </section>
          )}

          {step === "done" && (
            <section data-testid="focus-lesson-done">
              <p className="text-note text-muted-foreground">Take this into your next game</p>
              <p className="mt-2 text-title font-semibold leading-snug text-foreground">{lesson.principle}</p>
              <button onClick={leave} className="cg-primary-action mt-6">
                {finishLabel} <ArrowRight className="h-4 w-4" strokeWidth={2} />
              </button>
            </section>
          )}

          {step === "idea" && position && (
            <div>
              <button
                onClick={leave}
                className="mt-3 inline-flex min-h-[44px] items-center text-note text-muted-foreground hover:text-foreground"
              >
                I know this. {next ? "Take me to the puzzles" : "Let me play"}
              </button>
            </div>
          )}
        </div>

        {position && (
          <div className="lg:order-1">
            <div
              className="aspect-square w-full max-w-[520px] overflow-hidden rounded-xl ring-1 ring-border"
              // The board draws whole squares, so a width that is not a
              // multiple of eight leaves a dark strip down one edge.
              style={{ width: "round(down, 100%, 8px)" }}
              data-testid="focus-lesson-board"
            >
              <LichessBoard
                key={step === "try" ? `try-${tries}` : step}
                fen={board}
                orientation={position.to_move === "black" ? "black" : "white"}
                arrows={arrows}
                interactive={step === "try" && !solved && !sent}
                viewOnly={step !== "try" || solved}
                showDests={step === "try" && !solved}
                onMove={tryMove}
                showCoordinates={false}
                edgeCoordinates
              />
            </div>
            {step === "try" && !solved && tries >= 2 && (
              <button
                onClick={() => setStep("done")}
                className="mt-3 inline-flex min-h-[44px] items-center text-note text-muted-foreground underline underline-offset-4 hover:text-foreground"
              >
                Leave this one
              </button>
            )}
            {arrows.length > 0 && (
              <p className="mt-3 text-note text-muted-foreground">
                Red is {position.from_your_game ? "the move you played" : "the move to avoid"}.
                {arrows.length > 1 && " Blue is what they can do."}
              </p>
            )}
          </div>
        )}
      </div>
    </Shell>
  );
}

function Remember({ text }) {
  return (
    <p className="mt-4 hidden border-l-2 border-border pl-3 text-note text-muted-foreground lg:block">{text}</p>
  );
}

function Shell({ user, children }) {
  return (
    <Layout user={user}>
      <div
        className="experience-page experience-learning-page mx-auto max-w-5xl px-5 py-6 lg:px-8"
        data-testid="focus-lesson"
      >
        {children}
      </div>
    </Layout>
  );
}
