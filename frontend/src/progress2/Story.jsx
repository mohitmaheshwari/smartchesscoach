/**
 * PROGRESS 2 — the coach's story of one student, instead of a report.
 *
 * What the coach thinks, in the order a person would say it; one board, for
 * the moment that matters most; the other moments are words in the sentence
 * ("your game on 3 December") and open when you tap them. Then one question
 * with a box, because a coach asks and then waits — and only after the
 * student has answered, the one thing to do next.
 *
 * Deliberately absent, and not to be added back: scores, bars, skill lists,
 * section headings, cards. Every number here is already inside a sentence.
 *
 * The shape of a story is `services/progress_two.py`: said[] (paragraphs made
 * of plain text and {words, moment}), show, moments{}, ask, next.
 *
 * The paragraph-and-tap idea, and much of this file's shape, is
 * playwithcoach's `components/chessjourney/Story.jsx` on branch journey-brain
 * (57e9f2cfe). It lives here under its own name so that today's /progress and
 * the files that page owns are not touched by the second page.
 */
import { useState } from "react";
import { Link } from "react-router-dom";

import MomentBoard from "./MomentBoard";

/** A paragraph is pieces: plain text, and words that open a moment. */
function Words({ pieces, onOpen, here }) {
  return (pieces || []).map((piece, i) =>
    typeof piece === "string" ? (
      <span key={i}>{piece}</span>
    ) : piece.moment === here ? (
      /* The board for this one is already open below the sentence. */
      <span key={i} className="font-semibold text-foreground">{piece.words}</span>
    ) : (
      <button
        key={i}
        type="button"
        onClick={() => onOpen(piece.moment)}
        data-testid={`progress-two-open-${piece.moment}`}
        className="font-semibold text-primary underline decoration-primary/40 underline-offset-4 hover:decoration-primary"
      >
        {piece.words}
      </button>
    ),
  );
}

function Sheet({ moment, onClose }) {
  return (
    <div
      role="dialog"
      aria-modal="true"
      data-testid="progress-two-sheet"
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/55 p-0 sm:items-center sm:p-6"
    >
      <div className="max-h-[92vh] w-full max-w-[36rem] overflow-y-auto rounded-t-[1.25rem] bg-background p-5 shadow-2xl sm:rounded-[1.25rem]">
        <button
          type="button"
          onClick={onClose}
          className="text-meta font-medium text-muted-foreground hover:text-foreground"
        >
          Close
        </button>
        <MomentBoard moment={moment} />
      </div>
    </div>
  );
}

/** The one thing to do next. It waits until they have answered: at rest the
 *  question is the last thing on the page, which is where a coach stops. */
function Next({ todo }) {
  if (!todo?.text) return null;
  return (
    <p className="mt-8 text-body leading-relaxed text-foreground" data-testid="progress-two-next">
      {todo.text}
      {todo.href && (
        <>
          {" "}
          <Link to={todo.href} className="font-semibold text-primary underline underline-offset-4">
            {todo.label || "Let’s go"} →
          </Link>
        </>
      )}
    </p>
  );
}

function Ask({ ask, todo, onSend }) {
  /* What he already typed here, with the coach's reply, comes back with the
     story (progress_two.keep_answer), so a reload does not forget it. */
  const kept = ask.answered && ask.answered.said ? ask.answered : null;
  const [said, setSaid] = useState(kept ? kept.said : "");
  const [state, setState] = useState(kept ? "sent" : "open");   // open | sending | sent | failed
  const [reply, setReply] = useState(kept ? (kept.reply || []).filter(Boolean) : []);

  const send = async (e) => {
    e.preventDefault();
    if (!said.trim() || state === "sending") return;
    setState("sending");
    try {
      const back = await onSend(ask.id, said.trim());
      /* What the coach says back to what he typed, read on the board by the
         server (progress_two.words_back). The words that came with the
         question are the fallback for an older server, and a receipt after
         that (ad, 10 Dec; Qd4 bug, 14 Dec). */
      const read = ((back && back.reply) || []).filter(Boolean);
      const lines = read.length ? read : (ask.reply || []).filter(Boolean);
      setReply(lines.length ? lines
        : [(back && back.thanks) || "Thank you — I have that now."]);
      setState("sent");
    } catch {
      setState("failed");
    }
  };

  if (state === "sent") {
    return (
      <div className="mt-10" data-testid="progress-two-ask">
        <p className="cg-editorial text-lead leading-relaxed text-foreground">{ask.question}</p>
        <p className="mt-3 text-body italic text-muted-foreground">“{said.trim()}”</p>
        <div className="mt-3 space-y-3" data-testid="progress-two-reply">
          {reply.map((line) => (
            <p key={line} className="text-body leading-relaxed text-foreground">{line}</p>
          ))}
        </div>
        <Next todo={todo} />
      </div>
    );
  }

  return (
    <form className="mt-10" onSubmit={send} data-testid="progress-two-ask">
      <p className="cg-editorial text-lead leading-relaxed text-foreground">{ask.question}</p>
      <textarea
        id="progress-two-answer"
        rows={3}
        value={said}
        placeholder={ask.placeholder || "Whatever you remember thinking. A few words is plenty."}
        onChange={(e) => setSaid(e.target.value)}
        className="mt-3 w-full rounded-control border border-border bg-background p-3 text-body text-foreground outline-none focus:border-primary"
      />
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          type="submit"
          disabled={!said.trim() || state === "sending"}
          data-testid="progress-two-send"
          className="cg-primary-action rounded-control px-4 py-2.5 text-note font-semibold disabled:opacity-45"
        >
          {state === "sending" ? "Sending…" : "Tell me"}
        </button>
        {state === "failed" && (
          <span className="text-meta text-muted-foreground">That didn’t send. Try again in a moment.</span>
        )}
      </div>
    </form>
  );
}

export default function Story({ story, onAnswer }) {
  const [open, setOpen] = useState(null);
  const said = (story?.said || []).filter((p) => (p || []).length);
  if (!said.length) return null;

  const moments = story.moments || {};
  const shown = moments[story.show];
  /* The board goes under the paragraph that first points at it, so the
     sentence and the position are read together. */
  const under = said.findIndex(
    (p) => p.some((x) => x && typeof x === "object" && x.moment === story.show),
  );
  const at = under === -1 ? 0 : under;
  /* What that paragraph says, so the board does not caption itself with a
     sentence the reader has just read. */
  const saidAbove = (said[at] || [])
    .map((piece) => (typeof piece === "string" ? piece : piece?.words || ""))
    .join("");

  return (
    <div className="mx-auto max-w-[34rem]" data-testid="progress-two-story">
      {story.sample && (
        <p className="mt-3 text-meta uppercase tracking-[0.2em] text-muted-foreground" data-testid="progress-two-sample">
          {story.label || "An example. These are a stranger’s games, not yours."}
        </p>
      )}

      {said.map((pieces, i) => (
        <div key={i}>
          <p
            className={
              i === 0
                ? "cg-editorial mt-6 text-lead leading-relaxed text-foreground"
                : "mt-5 text-body leading-relaxed text-foreground"
            }
          >
            <Words pieces={pieces} onOpen={setOpen} here={story.show} />
          </p>
          {shown && i === at && <MomentBoard moment={shown} saidAbove={saidAbove} />}
        </div>
      ))}

      {story.ask && onAnswer
        ? <Ask ask={story.ask} todo={story.next} onSend={onAnswer} />
        : <Next todo={story.next} />}

      {open && moments[open] && <Sheet moment={moments[open]} onClose={() => setOpen(null)} />}
    </div>
  );
}
