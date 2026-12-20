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

import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Check, HelpCircle, Loader2, SkipForward, X } from "lucide-react";
import { Chess } from "chess.js";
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

// What each verdict from services/probe_judgement.py is called to his face.
//
// "you" is the student and "they" the side he is answering for, the same
// way the question and the server's own why texts are written.
//
// Two rules these lines are written to, and neither is a style choice:
//   No numbers, no scores, no percentages (Mohit's standing rule for
//   anything a student reads).
//   Nothing that the table has not proved. The server grades by the change
//   in winning chances, and part A measured that the side answering is
//   already losing in all 40 items -- so "that loses" would be false of a
//   position that was lost before he touched it. "makes it worse" is what
//   the grade actually says.
const JUDGEMENT_WORDS = {
  best: { ok: true, text: "Yes. That is their best move." },
  also_good: { ok: true, text: "Good. That works too." },
  playable: { ok: false, text: "They could play that, but there is better." },
  blunder: { ok: false, text: "That one makes it worse. There is better." },
};

/** The position after `plies` moves of `line` from `fen`, and the last move
 *  played, or null if the line does not fit the board (never throws: a bad
 *  row in the table must not cost him his answer). */
function alongLine(fen, line, plies) {
  if (!fen || !plies) return null;
  try {
    const board = new Chess(fen);
    let last = null;
    for (const uci of line.slice(0, plies)) {
      const made = board.move({
        from: uci.slice(0, 2),
        to: uci.slice(2, 4),
        promotion: uci.slice(4, 5) || "q",
      });
      if (!made) return null;
      last = [uci.slice(0, 2), uci.slice(2, 4)];
    }
    return { fen: board.fen(), lastMove: last };
  } catch {
    return null;
  }
}

export default function ProbeSession() {
  const [item, setItem] = useState(null);
  const [rowTitle, setRowTitle] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(null); // the answer, awaiting confidence
  const [result, setResult] = useState(null);
  // WHICH BUTTON HE PRESSED, which the verdict cannot tell us.
  //
  // The server answers "skipped" for a skip AND for "I'm not sure" alike --
  // they differ only in why_not_counted, a sentence meant for us, not a
  // field to branch on. But they are opposite moments to a student: a skip
  // may be asked again, so telling him the answer would spoil it, while
  // "I'm not sure" is exactly when he has earned being told. The page is
  // the only thing that knows, because the page sent it.
  const [answerKind, setAnswerKind] = useState("move");
  // How far along the answer's line the board has been walked. 0 is the
  // question's own position, which is where it always starts and where
  // "Back to the question" returns it.
  const [linePly, setLinePly] = useState(0);
  const [startedAt, setStartedAt] = useState(null);
  const [exhausted, setExhausted] = useState(false);

  const loadNext = useCallback(async () => {
    setLoading(true);
    setError("");
    setPending(null);
    setResult(null);
    setLinePly(0);
    setAnswerKind("move");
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
        // `data.remaining` is deliberately not kept: the page used to show
        // "54 left". The day card promises "a few positions", and student
        // text carries no numbers.
        // row_title is "" when he opened /probe bare, or on an older
        // server that does not send it: then the title does not render.
        setRowTitle(data.row_title || "");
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
      setAnswerKind(payload.skipped ? "skip" : payload.unsure ? "unsure" : "move");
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
        setLinePly(0);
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
    <Board
      item={item}
      rowTitle={rowTitle}
      answerKind={answerKind}
      isMove={isMove}
      contextArrows={contextArrows}
      pending={pending}
      result={result}
      loading={loading}
      linePly={linePly}
      setLinePly={setLinePly}
      setPending={setPending}
      onMove={onMove}
      onChoice={onChoice}
      submit={submit}
      loadNext={loadNext}
    />
  );
}

function Board({
  item, rowTitle, isMove, contextArrows, pending, result, loading, answerKind,
  linePly, setLinePly, setPending, onMove, onChoice, submit, loadNext,
}) {
  // The two moves the result talks about, drawn in the palette LichessBoard
  // measured for contrast against both square colours: his own move in the
  // mover's navy, the best one in the payoff green, which is also the
  // thickest line. One arrow, not two, when they are the same move.
  //
  // played_uci is "" whenever he named no move ("I'm not sure", a skip, the
  // checkmate button), and best_uci is "" on a real checkmate -- so each
  // arrow is drawn only when the server actually named that move.
  const resultArrows = useMemo(() => {
    if (!result) return null;
    // A SKIP MUST NOT DRAW THE ANSWER. The server sends best_uci whatever
    // he did, a skip included, so without this the green arrow pointed at
    // the best move on the very board the text was careful not to name it
    // on -- and a skipped question may be asked again. Found in review,
    // 20 Dec; the text was right and the board gave it away.
    //
    // null, not [], so the board falls back to the question's own arrow
    // below: after a skip it must look exactly as it did while he was
    // being asked, because that is what he will be asked again.
    if (answerKind === "skip") return null;
    const played = result.played_uci || "";
    const best = result.best_uci || "";
    const out = [];
    if (played.length >= 4 && played !== best) {
      out.push([played.slice(0, 2), played.slice(2, 4), "blue"]);
    }
    if (best.length >= 4) {
      out.push([best.slice(0, 2), best.slice(2, 4), "green"]);
    }
    return out;
  }, [result, answerKind]);

  const line = (result && result.line_uci) || [];
  const walked = alongLine(item.fen, line, linePly);
  // While he is walking the line the board is somewhere else, so the two
  // result arrows would point at the wrong squares: only the move just
  // played is marked.
  const boardFen = walked ? walked.fen : item.fen;
  const boardArrows = walked ? [] : (resultArrows || contextArrows);
  // The question's own move stays marked whenever its arrow is the one on
  // the board -- before the answer, and after a skip, which must leave the
  // board exactly as the question left it.
  const boardLastMove = walked
    ? walked.lastMove
    : boardArrows === contextArrows && contextArrows.length > 0
      ? [contextArrows[0][0], contextArrows[0][1]]
      : null;

  return (
    <Shell>
      {/* The row's own title, so the page he lands on says the same thing
          the day card's Develop row promised him. Only when he arrived
          through a row; opened bare, there is no promise to repeat. */}
      {rowTitle && (
        <p className="cg-eyebrow mb-2">{rowTitle}</p>
      )}
      <h1 className="text-lg font-semibold">{item.prompt}</h1>
      {/* No counter. The day card promises "a few positions", not a number,
          and student text carries no numbers at all. `remaining` is still
          read from the server -- it just is not shown to him. */}

      {/* How to answer, in the words of the side he has to think for.
          Mohit, 20 Dec: he read the "no reply" button as the app's
          statement and could not see that the board itself takes his
          answer. So this sits right above the board, in body size, not
          as a grey aside. */}
      {isMove ? (
        <p className="mt-2 text-body font-medium">
          {item.task === "opponent_reply"
            ? "Your turn to think like them. Move a "
            : "Move a "}
          {item.side_to_move === "white" ? "white" : "black"} piece on the
          board.
        </p>
      ) : (
        <p className="mt-1 text-sm text-muted-foreground">
          {item.side_to_move === "white" ? "White" : "Black"} to move
        </p>
      )}

      <div className="mt-4 max-w-md">
        <LichessBoard
          fen={boardFen}
          orientation={item.side_to_move === "black" ? "black" : "white"}
          onMove={isMove ? onMove : undefined}
          interactive={isMove && !result && !pending}
          viewOnly={!isMove || Boolean(result) || Boolean(pending)}
          /* Before the answer: only the question's own move, never a
             coaching shape. With no context move this is [] and
             disableArrows is on, so the board draws nothing of ours -- he
             can still draw his own arrows to think with, which chessground
             allows regardless.
             After the answer: his move and the best one. */
          arrows={boardArrows}
          vividArrows
          disableArrows={boardArrows.length === 0}
          lastMove={boardLastMove}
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

      {/* The second way to answer, and it must READ as second: the board is
          the answer, this is the exception.
          Mohit, 20 Dec, on the old wording ("There is no reply"): he read it
          as the app telling him there was no reply, not as an answer he could
          pick -- so it sat where the only visible control was, and the board
          looked dead.
          The wording is safe because it is always true when it is right:
          all 20 answer_is_none opponent_reply items in data/probe_items.json
          are checkmate on the board, and no other opponent_reply item is
          game-over (checked with python-chess, 20 Dec). Still offered on
          EVERY such item, so offering it remains no clue. */}
      {!pending && !result && isMove && item.may_answer_none && (
        <div className="mt-5 border-t pt-4">
          <p className="text-sm text-muted-foreground">
            Or, if they can't move:
          </p>
          <Button
            className="mt-2"
            variant="outline"
            size="sm"
            onClick={() =>
              setPending({
                payload: { answered_none: true },
                label: "they have no move",
                mono: false,
              })
            }
          >
            They have no move. It's checkmate.
          </Button>
        </div>
      )}

      {/* step 2 — how sure, asked before anything is revealed */}
      {pending && !result && (
        <div className="mt-5">
          {/* Monospace suits a move ("h3"); it makes a sentence
              ("they have no move") look like code. */}
          <p className="text-sm font-medium">
            You said{" "}
            <span className={pending.mono === false ? "" : "font-mono"}>
              {pending.label}
            </span>
            . How sure are you?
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
        <Verdict
          result={result}
          isMove={isMove}
          answerKind={answerKind}
          line={line}
          linePly={linePly}
          setLinePly={setLinePly}
          loading={loading}
          loadNext={loadNext}
        />
      )}
    </Shell>
  );
}

/**
 * What he is told after he answers.
 *
 * Mohit, 20 Dec, on the old panel: it said "Not this time. Accepted: f1b5,
 * Bb5+" for a move that was perfectly playable. Three things were wrong and
 * all three are the reason this component exists:
 *   it judged his move only against one stored answer, so a fair move was
 *     called wrong;
 *   "f1b5" is computer notation, which no student reads;
 *   it said nothing about WHY, and the board showed neither his move nor
 *     the better one.
 *
 * So: the four-way result in words, then the why, then both moves on the
 * board. Only ever what the server actually sent -- `judgement`, `why_played`
 * and `why_best` can each be absent, and an empty box is worse than no box,
 * so each part is drawn only when its text is really there. Nothing here
 * invents a reason.
 */
function Verdict({ result, isMove, answerKind, line, linePly, setLinePly, loading, loadNext }) {
  const judged = JUDGEMENT_WORDS[result.judgement];
  // Only a real skip is told nothing. "I'm not sure" comes back from the
  // server as verdict "skipped" too -- the two differ there only in
  // why_not_counted -- and it must NOT be silenced: not knowing, and saying
  // so, is the moment to be told.
  const skipped = answerKind === "skip";
  const unsure = answerKind === "unsure";
  // Best and also_good are both right, so both get the green tick: the
  // server counts them the same way and the page must not disagree with it.
  const ok = judged ? judged.ok : result.verdict === "correct";
  // He played the best move himself, so there is nothing to show him
  // instead of it -- and saying "their best move is X" after "that IS their
  // best move" would read as a correction.
  const bestIsHis =
    Boolean(result.best_uci) && result.best_uci === result.played_uci;

  return (
    <div className="mt-5 rounded-lg border p-4">
      <p className="flex items-center gap-2 font-medium">
        {skipped ? (
          <>Fine — that one is not counted either way.</>
        ) : unsure ? (
          /* Saying so is not a wrong answer, and the server does not count
             it as one, so it gets no red cross. */
          <>Fair enough. Here is what they would have played.</>
        ) : (
          <>
            {ok ? (
              <Check className="h-4 w-4 text-emerald-500" />
            ) : (
              <X className="h-4 w-4 text-red-500" />
            )}
            {judged ? judged.text : ok ? "That works." : "Not this time."}
          </>
        )}
      </p>

      {/* The truth was "nothing here": there is no better move to show. */}
      {result.answer_was_none && !skipped && (
        <p className="mt-2 text-sm text-muted-foreground">
          There was no reply to find.
        </p>
      )}

      {/* Why his own move is what it is. Often empty (the table has no
          checked reason for every playable move), and then this says
          nothing rather than something unchecked -- the board still shows
          the move, and the line below can be walked. */}
      {!skipped && result.why_played && (
        <p className="mt-2 text-sm text-muted-foreground">
          {result.why_played}
        </p>
      )}

      {/* The better move, in normal notation, never "f1b5". Shown after a
          skip is withheld on purpose: a skipped question is not answered,
          and may be asked again. "I'm not sure" DOES get it -- being
          honest about not knowing is the moment to be told. */}
      {!skipped && !bestIsHis && result.best_san && (
        <p className="mt-2 text-sm">
          Their best move is{" "}
          <span className="font-medium">{result.best_san}</span>.
        </p>
      )}
      {!skipped && result.why_best && (
        <p className="mt-1 text-sm text-muted-foreground">{result.why_best}</p>
      )}

      {/* Only opponent_reply items are judged, so a board_move item has no
          best_san to name. It still has to say what the move was -- that is
          the whole point of being told -- so the accepted moves stand in.
          The server sends them in normal notation, best first.
          Move tasks only: on a yes/no item these are "yes"/"no", which is
          not a move and must never be announced as one. Not after a skip,
          and not when there was no reply to find. */}
      {!skipped && isMove && !result.best_san && !result.answer_was_none &&
        result.accepted_answers?.length > 0 && (
          <p className="mt-2 text-sm">
            {result.accepted_answers.length === 1 ? "The move to find was " : "Moves that work: "}
            <span className="font-medium">
              {result.accepted_answers.join(", ")}
            </span>
            {result.accepted_answers.length === 1 ? "." : ""}
          </p>
        )}

      {/* A yes/no item has a truth too, and he should still be told it --
          it is just not a move, so it is never announced as one. */}
      {!skipped && !isMove && result.accepted_answers?.length > 0 && (
        <p className="mt-2 text-sm">
          The answer was{" "}
          <span className="font-medium">
            {result.accepted_answers
              .map((a) => (a === "yes" ? "Yes" : a === "no" ? "No" : a))
              .join(", ")}
          </span>
          .
        </p>
      )}

      {/* The line, a move at a time. He is never dropped somewhere he did
          not ask to be: the board starts at the question and comes back
          to it. */}
      {!skipped && line.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          {linePly < line.length && (
            <Button variant="outline" size="sm" onClick={() => setLinePly(linePly + 1)}>
              {linePly === 0 ? "Play it out" : "Next move"}
            </Button>
          )}
          {linePly > 0 && (
            <button
              className="text-xs text-muted-foreground underline"
              onClick={() => setLinePly(0)}
            >
              Back to the question
            </button>
          )}
        </div>
      )}

      {/* why_not_counted is NOT shown. It is a note we write to ourselves
          about our own scoring -- "he said unsure, which is not a wrong
          answer", "he skipped it", "retry 1", "hint shown"
          (services/detector_probe.py) -- and printing it told the student
          how the measurement works in our words, not his. The headline
          already says what he needs for a skip and for "I'm not sure".
          Removed in review, 20 Dec. */}
      {/* "Next question", not "Next": the line's own "Next move" button sits
          right above it, and the two read alike. */}
      <Button className="mt-4" onClick={loadNext} disabled={loading}>
        Next question
      </Button>
    </div>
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
