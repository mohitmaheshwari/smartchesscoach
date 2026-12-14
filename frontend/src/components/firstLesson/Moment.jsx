import { useEffect, useRef } from "react";
import LichessBoard from "@/components/LichessBoard";

const opposite = (side) => (side === "black" ? "white" : "black");
const pair = (uci) => [uci.slice(0, 2), uci.slice(2, 4)];
const sideName = (side) => (side === "black" ? "Black" : "White");

const FORK_NOTE = "A fork is one piece attacking two things at once. You win material when you come out ahead in pieces.";

export const MOMENT_TITLE = {
  notice: "What do you notice?",
  move: "What would you play?",
  reply: "What will they play back?",
};

// The student sits at the bottom. In a "reply" the opponent is to move.
const studentSide = (item) =>
  (item.moment === "reply" ? opposite(item.side_to_move) : item.side_to_move);

export function MomentBoard({ moment }) {
  const { item, result, myMove, round, sending, answer } = moment;
  const isMove = item.moment !== "notice";
  const asked = item.context_move ? [[...pair(item.context_move), "blue"]] : [];

  // After the answer: theirs in grey if it was different, then the one to see.
  const explained = [];
  if (result) {
    const right = result.answer_move;
    const mine = myMove && `${myMove.from}${myMove.to}`;
    if (mine && mine !== right?.slice(0, 4)) explained.push([myMove.from, myMove.to, "palegrey"]);
    if (right) explained.push([...pair(right), "green"]);
  }
  const arrows = result ? explained : asked;
  const open = isMove && !result && !sending;

  return (
    <div className="fl-board">
      <LichessBoard
        key={`${item.item_id}-${result ? "after" : "before"}-${round}`}
        fen={item.fen}
        orientation={studentSide(item)}
        onMove={isMove ? (m) => answer({ answer: m.san }, m) : undefined}
        interactive={open}
        viewOnly={!open}
        arrows={arrows}
        vividArrows
        disableArrows={arrows.length === 0}
        lastMove={!result && asked.length ? [asked[0][0], asked[0][1]] : null}
        showCoordinates={false}
        edgeCoordinates
      />
    </div>
  );
}

export function momentQuestion(item) {
  const you = `You’re playing ${sideName(studentSide(item))}.`;
  return {
    notice: `${you} ${item.prompt}`,
    move: `${you} Make your move on the board.`,
    reply: `${item.prompt} Make their move on the board.`,
  }[item.moment];
}

export function MomentAnswer({ moment }) {
  const { item, result, error, sending, answer } = moment;

  // The buttons that were just pressed are gone, so move to what replaced
  // them. On a phone this also brings the reply on screen.
  const said = useRef(null);
  useEffect(() => { if (result) said.current?.focus(); }, [result]);

  return (
    <div>
      {!result && (
        <>
          {item.moment === "notice" && (
            <>
              {/* What this question is about, from the server: a fork, a
                  checkmate or a free piece. Older responses carry none. */}
              <p className="fl-note" data-testid="moment-note">{item.note || FORK_NOTE}</p>
              <div className="fl-row">
                <button type="button" className="fl-choice fl-choice-mid" disabled={sending} data-testid="moment-yes" onClick={() => answer({ answer: "yes" })}>Yes</button>
                <button type="button" className="fl-choice fl-choice-mid" disabled={sending} data-testid="moment-no" onClick={() => answer({ answer: "no" })}>No</button>
              </div>
            </>
          )}
          <button type="button" className="fl-quiet" disabled={sending} data-testid="moment-unsure" onClick={() => answer({ unsure: true })}>
            I’m not sure
          </button>
        </>
      )}

      <div aria-live="polite">
        {error && <p className="fl-problem" role="alert">{error}</p>}
        {result && (
          <div className="fl-said" data-testid="moment-result" ref={said} tabIndex={-1}>
            <p className="fl-said-head">
              {result.verdict === "correct" ? "That’s it."
                : result.verdict === "skipped" ? "That’s fine. Here’s what I see."
                  : "Not quite. Here’s what I see."}
            </p>
            {result.explanation && <p>{result.explanation}</p>}
          </div>
        )}
      </div>
    </div>
  );
}
