/**
 * Progress as the coach talking to one person.
 *
 * Not a page of panels and not a report in sections: what I think about you
 * now, then how I got there, in the order a person would actually say it.
 * One board, for the moment that matters most. The other moments are words
 * in the sentence — "your game on Tuesday" — and open when you tap them.
 * It ends on a question with a box, because a coach asks and then waits.
 *
 * Deliberately absent, and not to be added back: scores, fractions, bars,
 * skill lists, section headings, "what we are working on" cards. Every
 * number that belongs on this page is already inside a sentence.
 */
import { useState } from "react";
import Replay from "./Replay";

/** A paragraph is pieces: plain text, and words that open a moment. */
function Words({ pieces, onOpen, here }) {
  return (pieces || []).map((piece, i) =>
    typeof piece === "string" ? (
      <span key={i}>{piece}</span>
    ) : piece.moment === here ? (
      // The board for this one is already open below the sentence.
      <span key={i} className="jy-st-here">{piece.words}</span>
    ) : (
      <button
        key={i}
        type="button"
        className="jy-st-open"
        data-testid={`journey-story-open-${piece.moment}`}
        onClick={() => onOpen(piece.moment)}
      >
        {piece.words}
      </button>
    ),
  );
}

function Sheet({ example, onClose }) {
  return (
    <div
      className="jy-st-sheet"
      role="dialog"
      aria-modal="true"
      data-testid="journey-story-sheet"
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div className="jy-st-sheet-in">
        <button type="button" className="jy-st-close" onClick={onClose}>Close</button>
        <Replay example={example} autoPlay />
      </div>
    </div>
  );
}

/** The one thing to do next. It waits until they have answered: at rest the
 *  question is the last thing on the page, which is where a coach stops. */
function Next({ todo }) {
  if (!todo?.text) return null;
  return (
    <p className="jy-st-next" data-testid="journey-story-next">
      {todo.text}
      {todo.href && (
        <>
          {" "}
          <a className="jy-st-go" href={todo.href}>{todo.label || "Let's go"} →</a>
        </>
      )}
    </p>
  );
}

function Ask({ ask, todo, onSend }) {
  const [said, setSaid] = useState("");
  const [state, setState] = useState("open");   // open | sending | sent | failed
  const [thanks, setThanks] = useState("");

  const send = async (e) => {
    e.preventDefault();
    if (!said.trim() || state === "sending") return;
    setState("sending");
    try {
      const back = await onSend(ask.id, said.trim());
      setThanks((back && back.thanks) || "Thank you — I have that now.");
      setState("sent");
    } catch {
      setState("failed");
    }
  };

  if (state === "sent") {
    return (
      <div className="jy-st-ask" data-testid="journey-story-ask">
        <p className="jy-st-q">{ask.question}</p>
        <p className="jy-st-said">“{said.trim()}”</p>
        <p className="jy-st-thanks">{thanks}</p>
        <Next todo={todo} />
      </div>
    );
  }

  return (
    <form className="jy-st-ask" onSubmit={send} data-testid="journey-story-ask">
      <p className="jy-st-q">{ask.question}</p>
      <textarea
        id="journey-story-answer"
        className="jy-st-box"
        rows={3}
        value={said}
        placeholder={ask.placeholder || "Whatever you remember thinking. A few words is plenty."}
        onChange={(e) => setSaid(e.target.value)}
      />
      <div className="jy-st-send-row">
        <button type="submit" className="jy-st-send" disabled={!said.trim() || state === "sending"}>
          {state === "sending" ? "Sending…" : "Tell me"}
        </button>
        {state === "failed" && <span className="jy-st-failed">That didn’t send. Try again in a moment.</span>}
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
  // The board goes under the paragraph that first points at it, so the
  // sentence and the position are read together.
  const under = said.findIndex((p) => p.some((x) => typeof x === "object" && x.moment === story.show));
  const at = under === -1 ? 0 : under;

  return (
    <div className="jy-wrap jy-story" data-testid="journey-story">
      {story.sample && (
        <p className="jy-sample" data-testid="journey-story-sample">
          Sample words, not this student’s. The boards are their real games.
        </p>
      )}

      {said.map((pieces, i) => (
        <div key={i}>
          <p className={i === 0 ? "jy-lead jy-lead-soft jy-st-p" : "jy-para jy-st-p"}>
            <Words pieces={pieces} onOpen={setOpen} here={story.show} />
          </p>
          {shown && i === at && (
            <div className="jy-st-board">
              <Replay example={shown} autoPlay />
            </div>
          )}
        </div>
      ))}

      {story.ask && onAnswer
        ? <Ask ask={story.ask} todo={story.next} onSend={onAnswer} />
        : <Next todo={story.next} />}

      {open && moments[open] && <Sheet example={moments[open]} onClose={() => setOpen(null)} />}
    </div>
  );
}
