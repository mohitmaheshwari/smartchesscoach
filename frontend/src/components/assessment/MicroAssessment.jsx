import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, Eye, Loader2, SkipForward, Lightbulb } from "lucide-react";
import { API } from "@/App";
import LichessBoard from "@/components/LichessBoard";

/**
 * MicroAssessment — one to three graded questions, never twenty.
 *
 * WHY THE BOARD NEVER MOVES. This is CG-15-12 mode A: the starting
 * position stays visible, the moves are given in notation, and the
 * board is NOT animated. The player holds the delta in his head, which
 * is what he does over the board when he calculates. So `fen` is bound
 * once to the item's starting position and nothing here ever advances
 * it — no onMove, no replay, viewOnly.
 *
 * WHY /rendered EXISTS AND IS CALLED HERE. The server knows it served a
 * response; it cannot know the tab was open or the paint succeeded. On
 * 2026-12-03 prod had 14 `home_diagnostic_shown` rows while
 * `home_diagnostic_started` and `home_diagnostic_completed` — both in
 * the frontend registry — had never been recorded once, because nothing
 * ever called them. Until this component acknowledges a paint, exposure
 * is honestly UNKNOWN rather than silently zero. The acknowledgement
 * carries a stable id per painted item so a re-mount in React strict
 * mode cannot inflate the count; the server dedupes on it as well.
 *
 * WHY FEEDBACK ONLY ARRIVES WITH THE RESPONSE. Correctness, the
 * explanation and the solution are not in the payload that serves an
 * item — the server builds them from the committed write. There is
 * nothing here to leak early because the client never holds the answer.
 */

const stableId = (prefix) =>
  globalThis.crypto?.randomUUID?.() ||
  `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`;

async function call(path, body) {
  const response = await fetch(`${API}/assessment${path}`, {
    method: body === undefined ? "GET" : "POST",
    credentials: "include",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const error = new Error(payload?.detail || "Your coach could not open this.");
    error.status = response.status;
    error.payload = payload;
    throw error;
  }
  return payload;
}

/** The answer options for one item. Never the answer itself. */
function optionsFor(item) {
  const prompt = (item?.prompt || "").toLowerCase();
  if (prompt.includes("how many")) {
    return Array.from({ length: 17 }, (_, n) => String(n));
  }
  if (prompt.includes("in check") || prompt.includes("guarded by")) {
    return ["yes", "no"];
  }
  const pieces = ["pawn", "knight", "bishop", "rook", "queen", "king"];
  return [
    "empty",
    ...pieces.map((p) => `white ${p}`),
    ...pieces.map((p) => `black ${p}`),
  ];
}

export default function MicroAssessment({ entryPoint = "training", onDone }) {
  const [state, setState] = useState("checking");
  const [session, setSession] = useState(null);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const [hint, setHint] = useState("");
  const [solution, setSolution] = useState(null);
  const [error, setError] = useState("");
  const [choice, setChoice] = useState("");
  const startedAt = useRef(null);
  const renderAcked = useRef(new Set());

  const item = session?.item || null;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const available = await call("/availability");
        if (cancelled) return;
        // `reason` is the point: not_enrolled is a delivery result,
        // no_items_available is a content result. Neither is a player
        // who was not interested, and the component stays silent
        // rather than showing an empty card.
        setState(available?.available ? "ready" : "unavailable");
      } catch {
        if (!cancelled) setState("unavailable");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  /** Acknowledge that this item was actually painted. */
  const acknowledgeRender = useCallback(async (sessionId, itemId) => {
    const key = `${sessionId}:${itemId}`;
    if (renderAcked.current.has(key)) return;
    renderAcked.current.add(key);
    try {
      await call("/rendered", {
        session_id: sessionId,
        item_id: itemId,
        interaction_id: `paint-${key}`,
      });
    } catch {
      // A lost acknowledgement must never break the exercise. It
      // leaves exposure unknown for this paint, which is the honest
      // outcome and better than a guessed one.
    }
  }, []);

  useEffect(() => {
    if (!session?.session_id || !item?.item_id) return;
    startedAt.current = Date.now();
    acknowledgeRender(session.session_id, item.item_id);
  }, [session?.session_id, item?.item_id, acknowledgeRender]);

  const begin = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const payload = await call("/start", { entry_point: entryPoint, limit: 3 });
      setSession(payload);
      setState("active");
    } catch (e) {
      setError(e.message);
      setState(e.status === 409 ? "unavailable" : "ready");
    } finally {
      setBusy(false);
    }
  };

  const refresh = async (sessionId) => {
    const next = await call(`/session/${sessionId}`);
    setSession(next);
    setChoice("");
    setHint("");
    setSolution(null);
    if (next?.status === "completed" || next?.status === "skipped_out") {
      setState("done");
      onDone?.(next);
    }
    return next;
  };

  const submit = async () => {
    if (busy || !choice || !item) return;
    setBusy(true);
    setError("");
    try {
      const out = await call("/answer", {
        session_id: session.session_id,
        item_id: item.item_id,
        interaction_id: stableId("answer"),
        response: {
          choice,
          // Active time, so CG-23-03 and CG-23-06 have something to
          // read. Measured from the paint, not from the session start.
          active_ms: startedAt.current ? Date.now() - startedAt.current : null,
        },
      });
      // Feedback arrives WITH the graded response and not before it.
      setFeedback({ correct: out.correct, text: out.feedback });
      if (out.complete) {
        // Hold the feedback before the done screen replaces it. Setting
        // "done" here directly swallowed the last question's result --
        // the player answered and was told only "Done", never whether
        // he was right, which is the one thing he came for.
        onDone?.(out);
        setTimeout(() => setState("done"), 1600);
      } else if (out.advance) {
        setTimeout(() => refresh(session.session_id).catch(() => {}), 1200);
      }
    } catch (e) {
      // 409 means the write did not land, so there is no correctness to
      // show. Reload and let him try again.
      setError(
        e.status === 409
          ? "That didn't save. Reloading the question."
          : e.message
      );
      if (e.status === 409) refresh(session.session_id).catch(() => {});
    } finally {
      setBusy(false);
    }
  };

  const askHint = async () => {
    if (busy || !item) return;
    setBusy(true);
    try {
      const out = await call("/hint", {
        session_id: session.session_id,
        item_id: item.item_id,
        interaction_id: stableId("hint"),
      });
      setHint(out.hint || "");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const showSolution = async () => {
    if (busy || !item) return;
    setBusy(true);
    try {
      const out = await call("/reveal", {
        session_id: session.session_id,
        item_id: item.item_id,
        interaction_id: stableId("reveal"),
      });
      setSolution(out.solution || []);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const skip = async () => {
    if (busy || !item) return;
    setBusy(true);
    try {
      await call("/skip", {
        session_id: session.session_id,
        item_id: item.item_id,
        interaction_id: stableId("skip"),
        reason: "player skipped",
      });
      await refresh(session.session_id);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  // Nothing to offer: show nothing at all rather than an empty shell.
  if (state === "checking" || state === "unavailable") return null;

  if (state === "ready") {
    return (
      <button
        type="button"
        onClick={begin}
        disabled={busy}
        data-testid="micro-assessment-entry"
        className="w-full text-left mb-8 rounded-xl border border-sky-500/25 bg-sky-500/[0.05] px-5 py-4 hover:bg-sky-500/[0.09] transition-colors disabled:opacity-60"
      >
        <p className="text-[10px] uppercase tracking-[0.22em] text-sky-700 dark:text-sky-300 font-semibold mb-1.5">
          Quick check
        </p>
        <p className="font-serif text-xl">Can you see it without moving the pieces?</p>
        <p className="text-sm text-muted-foreground mt-1">
          Two or three questions from your own games. Takes a minute.
        </p>
        {error ? <p className="text-sm text-red-600 mt-2">{error}</p> : null}
      </button>
    );
  }

  if (state === "done") {
    return (
      <div
        data-testid="micro-assessment-done"
        className="mb-8 rounded-xl border border-emerald-500/25 bg-emerald-500/[0.05] px-5 py-4"
      >
        <p className="font-serif text-lg flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-600" />
          Done — thanks.
        </p>
        <p className="text-sm text-muted-foreground mt-1">
          Your coach has this now. Nothing about your level changes from one
          check.
        </p>
      </div>
    );
  }

  return (
    <div
      data-testid="micro-assessment"
      className="mb-8 rounded-xl border border-border bg-card px-5 py-4"
    >
      <div className="flex items-baseline justify-between gap-4 mb-3">
        <p className="text-[10px] uppercase tracking-[0.22em] text-muted-foreground font-semibold">
          Quick check
        </p>
        <p className="text-xs text-muted-foreground tabular-nums">
          {(session?.current_index ?? 0) + 1} of {session?.item_count ?? 1}
        </p>
      </div>

      {item ? (
        <>
          <p className="text-[15px] mb-3">{item.prompt}</p>

          {/* Mode A: bound to the STARTING position and never advanced. */}
          <div className="max-w-[340px] mb-4">
            <LichessBoard
              key={item.item_id}
              fen={item.fen}
              viewOnly
              interactive={false}
              disableArrows
            />
          </div>

          <div className="flex flex-wrap gap-2 mb-3">
            {optionsFor(item).map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => setChoice(option)}
                disabled={busy || !!feedback}
                aria-pressed={choice === option}
                className={`text-sm rounded-full border px-3 py-1.5 transition-colors disabled:opacity-50 ${
                  choice === option
                    ? "border-foreground text-foreground"
                    : "border-border text-muted-foreground hover:text-foreground"
                }`}
              >
                {option}
              </button>
            ))}
          </div>

          {hint ? (
            <p className="text-sm text-amber-700 dark:text-amber-300 mb-2">{hint}</p>
          ) : null}
          {solution ? (
            <p className="text-sm text-muted-foreground mb-2">
              The answer was {solution.join(" or ")}.
            </p>
          ) : null}
          {feedback ? (
            <p
              data-testid="micro-assessment-feedback"
              className={`text-sm mb-2 ${
                feedback.correct ? "text-emerald-700 dark:text-emerald-300" : "text-foreground"
              }`}
            >
              {feedback.text}
            </p>
          ) : null}
          {error ? <p className="text-sm text-red-600 mb-2">{error}</p> : null}

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={submit}
              disabled={busy || !choice || !!feedback}
              data-testid="micro-assessment-submit"
              className="text-sm rounded-md bg-foreground text-background px-4 py-2 min-h-[40px] disabled:opacity-50"
            >
              {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : "Answer"}
            </button>
            {item.hint_count > 0 && !hint ? (
              <button
                type="button"
                onClick={askHint}
                disabled={busy || !!feedback}
                className="text-sm text-muted-foreground hover:text-foreground inline-flex items-center gap-1.5 min-h-[40px] px-2 disabled:opacity-50"
              >
                <Lightbulb className="w-3.5 h-3.5" />
                Hint
              </button>
            ) : null}
            {!solution && !feedback ? (
              <button
                type="button"
                onClick={showSolution}
                disabled={busy}
                className="text-sm text-muted-foreground hover:text-foreground inline-flex items-center gap-1.5 min-h-[40px] px-2 disabled:opacity-50"
              >
                <Eye className="w-3.5 h-3.5" />
                Show me
              </button>
            ) : null}
            <button
              type="button"
              onClick={skip}
              disabled={busy}
              className="text-sm text-muted-foreground hover:text-foreground inline-flex items-center gap-1.5 min-h-[40px] px-2 ml-auto disabled:opacity-50"
            >
              <SkipForward className="w-3.5 h-3.5" />
              Skip
            </button>
          </div>

          <p className="text-[11px] text-muted-foreground mt-3">
            A hint or the answer is fine — it just means this one does not count
            as a check.
          </p>
        </>
      ) : (
        <p className="text-sm text-muted-foreground">Loading the next question…</p>
      )}
    </div>
  );
}
