/**
 * ProbeSession — the Active Diagnostic surface.
 *
 * One question at a time, answerable in two or three taps. That sizing is
 * not a style choice: measured on prod diagnostic_sessions on 2026-12-02,
 * 22 of 49 sessions answered ZERO questions and the median answered was
 * ONE. A 20-item run collects one answer, so each item here has to be
 * worth something on its own.
 *
 * Taps:
 *   move question         piece → square → how sure        (3)
 *   yes/no question       Yes or No → how sure             (2)
 *   "I'm not sure"        one tap, and it is not a wrong answer
 *
 * Confidence is asked BEFORE the verdict is shown, every time, and is sent
 * in the same request as the answer. The server is what records that it
 * came first — there is no endpoint that takes a confidence on its own.
 *
 * NO HINTS, with ONE exception that is not one. We draw no coaching shape:
 * a probe that arrows the answer is answering its own question, and the
 * prompt is flat ("Your move.") because saying "you are under attack"
 * measures whether he can defend when told, which is a different thing
 * from whether he noticed.
 *
 * The exception is the move the QUESTION IS ABOUT. An opponent_reply item
 * asks "You played Rgxf4. What is the opponent's strongest reply?" and
 * until 2026-12-02 the board showed the position after Rgxf4 with no sign
 * of which move that was -- so reading the question meant hunting a rook
 * on f4 from SAN. The server sends that move as `context_move` for this
 * one task and "" for every other, so the arrow carries nothing the
 * prompt had not already said in words. board_move gets no arrow: the
 * only move to draw there is the opponent's setup move, which on a
 * Lichess puzzle is usually the one that creates the threat.
 *
 * Mohit, 2026-12-02: "the board is very bad, and no arrow for the move
 * that is under question" -- hence the shared board with coordinates
 * instead of a bare one, and the arrow above.
 */

import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Check, HelpCircle, Loader2, SkipForward, X } from "lucide-react";
import { API } from "@/App";
import LichessBoard from "@/components/LichessBoard";
import { Button } from "@/components/ui/button";

async function api(path, options = {}) {
  const response = await fetch(`${API}${path}`, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    throw new Error(
      typeof detail === "string" ? detail : detail?.error || "Not available"
    );
  }
  return data;
}

// Three choices, not a slider. A slider invites a default and a default is
// not a judgment. The numbers are what the Brier score reads.
const CONFIDENCE = [
  { label: "Not sure", value: 0.35 },
  { label: "Fairly sure", value: 0.7 },
  { label: "Certain", value: 0.95 },
];

const MOVE_TASKS = new Set(["board_move", "opponent_reply", "move_and_reason"]);

export default function ProbeSession() {
  const [item, setItem] = useState(null);
  const [remaining, setRemaining] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(null); // the answer, awaiting confidence
  const [result, setResult] = useState(null);
  const [startedAt, setStartedAt] = useState(null);
  const [exhausted, setExhausted] = useState(false);

  const loadNext = useCallback(async () => {
    setLoading(true);
    setError("");
    setPending(null);
    setResult(null);
    try {
      // The day card's Develop row opens /probe?row=<row> so every question
      // is the kind its title promises; the server filters by row_id.
      const row = new URLSearchParams(window.location.search).get("row");
      const data = await api("/diagnostic/probe/next" + (row ? `?row_id=${encodeURIComponent(row)}` : ""));
      if (!data.item) {
        setExhausted(true);
        setItem(null);
      } else {
        setItem(data.item);
        setRemaining(data.remaining || 0);
        setStartedAt(Date.now());
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadNext();
  }, [loadNext]);

  // Send the answer. `confidence` may be null for skip / unsure, which are
  // not judgments and so carry no probability.
  const submit = useCallback(
    async (payload, confidence) => {
      if (!item) return;
      setLoading(true);
      try {
        const data = await api("/diagnostic/probe/answer", {
          method: "POST",
          body: JSON.stringify({
            item_id: item.item_id,
            elapsed_s: startedAt ? (Date.now() - startedAt) / 1000 : null,
            ...(confidence === null ? {} : { confidence }),
            ...payload,
          }),
        });
        setResult(data);
        setPending(null);
      } catch (err) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    },
    [item, startedAt]
  );

  const onMove = useCallback(
    (move) => {
      if (!item || result) return;
      // Hold it until he says how sure he is. The move is not sent yet, so
      // nothing can show him whether it was right.
      setPending({ payload: { answer: move.san }, label: move.san });
    },
    [item, result]
  );

  const onChoice = useCallback(
    (token) => {
      if (!item || result) return;
      setPending({ payload: { answer: token }, label: token === "yes" ? "Yes" : "No" });
    },
    [item, result]
  );

  if (error) {
    return (
      <Shell>
        <p className="text-sm text-red-500">{error}</p>
        <Button className="mt-4" onClick={loadNext}>
          Try again
        </Button>
      </Shell>
    );
  }

  if (exhausted) {
    return (
      <Shell>
        <h1 className="text-2xl font-semibold">Nothing left to ask</h1>
        <p className="mt-2 text-muted-foreground">
          You have answered everything in the bank. Thank you — that is the
          part no game record can tell us.
        </p>
      </Shell>
    );
  }

  if (!item) {
    return (
      <Shell>
        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
      </Shell>
    );
  }

  const isMove = MOVE_TASKS.has(item.task);

  // The move the question names, as a [from, to] pair. The server decides
  // whether there is one; the page never derives it from the answer.
  //
  // The colour token is "blue", not the brush name "lineMover", because
  // LichessBoard maps a token to a brush and only honours the engine-line
  // palette when vividArrows is set -- a brush name passed as a colour
  // falls through chessgroundBrushFor to plain blue. "blue" + vividArrows
  // is the navy #06205c arrow at 11px, the one picked for contrast
  // against both square colours.
  const ctx = item.context_move || "";
  const contextArrows =
    ctx.length >= 4
      ? [[ctx.slice(0, 2), ctx.slice(2, 4), "blue"]]
      : [];

  return (
    <Shell>
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-semibold">{item.prompt}</h1>
        <span className="text-xs text-muted-foreground">
          {remaining} left
        </span>
      </div>
      <p className="mt-1 text-sm text-muted-foreground">
        {item.side_to_move === "white" ? "White" : "Black"} to move
      </p>

      <div className="mt-4 max-w-md">
        <LichessBoard
          fen={item.fen}
          orientation={item.side_to_move === "black" ? "black" : "white"}
          onMove={isMove ? onMove : undefined}
          interactive={isMove && !result && !pending}
          viewOnly={!isMove || Boolean(result) || Boolean(pending)}
          /* Only the question's own move, never a coaching shape. With
             no context move this is [] and disableArrows is on, so the
             board draws nothing of ours -- he can still draw his own
             arrows to think with, which chessground allows regardless. */
          arrows={contextArrows}
          vividArrows
          disableArrows={contextArrows.length === 0}
          lastMove={contextArrows.length > 0
            ? [contextArrows[0][0], contextArrows[0][1]]
            : null}
          /* Edge coordinates (a-h, 1-8) as every chess site shows them,
             not LichessBoard's default all-64-square overlay, whose own
             comment calls that "clutter on a board you are actually
             playing on". MotifFindDrill -- same shape of page, board
             plus question plus taps -- settled on exactly this. */
          showCoordinates={false}
          edgeCoordinates
        />
      </div>

      {/* step 1 — the answer */}
      {!pending && !result && !isMove && (
        <div className="mt-5 flex gap-3">
          <Button onClick={() => onChoice("yes")}>Yes</Button>
          <Button variant="outline" onClick={() => onChoice("no")}>
            No
          </Button>
        </div>
      )}

      {/* A move question whose true answer may be "no reply" (the
          opponent_reply controls: his move was mate). Offered on every such
          item, so offering it is not a clue. */}
      {!pending && !result && isMove && item.may_answer_none && (
        <div className="mt-5">
          <Button
            variant="outline"
            onClick={() => setPending({ payload: { answered_none: true }, label: "No reply" })}
          >
            There is no reply
          </Button>
        </div>
      )}

      {/* step 2 — how sure, asked before anything is revealed */}
      {pending && !result && (
        <div className="mt-5">
          <p className="text-sm font-medium">
            You said <span className="font-mono">{pending.label}</span>. How
            sure are you?
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {CONFIDENCE.map((c) => (
              <Button
                key={c.label}
                variant="outline"
                disabled={loading}
                onClick={() => submit(pending.payload, c.value)}
              >
                {c.label}
              </Button>
            ))}
          </div>
          <button
            className="mt-3 text-xs text-muted-foreground underline"
            onClick={() => setPending(null)}
          >
            change my answer
          </button>
        </div>
      )}

      {/* always available, and never conditional on the item: offering
          "not sure" only on hard questions would itself be a hint */}
      {!result && (
        <div className="mt-6 flex gap-4 text-sm">
          <button
            className="inline-flex items-center gap-1 text-muted-foreground hover:underline"
            disabled={loading}
            onClick={() => submit({ unsure: true }, null)}
          >
            <HelpCircle className="h-4 w-4" />
            I'm not sure
          </button>
          <button
            className="inline-flex items-center gap-1 text-muted-foreground hover:underline"
            disabled={loading}
            onClick={() => submit({ skipped: true }, null)}
          >
            <SkipForward className="h-4 w-4" />
            Skip this one
          </button>
        </div>
      )}

      {/* the verdict, and only now the truth */}
      {result && (
        <div className="mt-5 rounded-lg border p-4">
          <p className="flex items-center gap-2 font-medium">
            {result.verdict === "correct" ? (
              <>
                <Check className="h-4 w-4 text-emerald-500" />
                That works.
              </>
            ) : result.verdict === "skipped" ? (
              <>Fine — that one is not counted either way.</>
            ) : (
              <>
                <X className="h-4 w-4 text-red-500" />
                Not this time.
              </>
            )}
          </p>
          {result.answer_was_none && result.verdict !== "skipped" && (
            <p className="mt-2 text-sm text-muted-foreground">
              There was no reply to find.
            </p>
          )}
          {result.accepted_answers?.length > 0 &&
            result.verdict !== "skipped" && (
              <p className="mt-2 text-sm text-muted-foreground">
                Accepted:{" "}
                <span className="font-mono">
                  {result.accepted_answers.join(", ")}
                </span>
              </p>
            )}
          {result.counted === false && result.why_not_counted && (
            <p className="mt-2 text-xs text-muted-foreground">
              Not counted: {result.why_not_counted}
            </p>
          )}
          <Button className="mt-4" onClick={loadNext} disabled={loading}>
            Next
          </Button>
        </div>
      )}
    </Shell>
  );
}

function Shell({ children }) {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <main className="mx-auto max-w-3xl px-5 py-8">
        <Link
          to="/home"
          className="mb-6 inline-flex items-center gap-1 text-sm text-muted-foreground hover:underline"
        >
          <ArrowLeft className="h-4 w-4" />
          Home
        </Link>
        {children}
      </main>
    </div>
  );
}
