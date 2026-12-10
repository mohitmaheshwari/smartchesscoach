/**
 * The Player Behind the Moves: the centre of the page.
 *
 * One list, one open insight. The same markup is an accordion on a phone and
 * a list beside a large board on a desktop; only the CSS differs. An insight
 * the coach is unsure of carries a question, and the student's answer goes
 * back to the coach.
 */
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, ChevronDown } from "lucide-react";
import { API } from "@/App";
import Fraction from "./Fraction";
import Replay from "./Replay";

const INTRO = "What your moves tell me about you. Open one and I’ll show you where I saw it.";
const THANKS = "Thank you. I’ll remember that.";

// Beside the list there is always one open; only the accordion closes.
const beside = () => Boolean(window.matchMedia?.("(min-width: 1100px)")?.matches);

function Ask({ insight }) {
  const navigate = useNavigate();
  const { ask } = insight;
  const [thanks, setThanks] = useState(ask.answered ? ask.thanks || THANKS : null);
  const [state, setState] = useState("idle");

  const answer = (key) => {
    setState("sending");
    fetch(`${API}/progress/student/answer`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ insight_id: insight.id, answer: key }),
    })
      .then((r) => {
        if (!r.ok) throw new Error("not saved");
        return r.json();
      })
      .then((body) => {
        if (body.href) navigate(body.href);
        else setThanks(body.thanks || THANKS);
      })
      .catch(() => setState("failed"));
  };

  if (thanks) return <p className="jy-thanks" role="status" data-testid="journey-thanks">{thanks}</p>;
  return (
    <div className="jy-ask" data-testid="journey-ask">
      <p className="jy-ask-q">{ask.question}</p>
      <div className="jy-chips">
        {(ask.answers || []).map((a) => (
          <button
            key={a.key}
            type="button"
            className="jy-chip"
            disabled={state === "sending"}
            onClick={() => answer(a.key)}
          >
            {a.label}
          </button>
        ))}
      </div>
      {state === "failed" && <p className="jy-quiet" role="status">That didn’t save. Please try again.</p>}
    </div>
  );
}

function Insight({ insight }) {
  const examples = insight.examples || [];
  const [which, setWhich] = useState(0);
  const example = examples[which];
  return (
    <div className={`jy-insight ${example ? "has-board" : ""}`}>
      <div className="jy-insight-lead">
        <p className="jy-see">{insight.what_i_see}</p>
        {insight.sure_text && <p className="jy-sure" data-sure={insight.sure}>{insight.sure_text}</p>}
      </div>
      {example && (
        <div className="jy-insight-board">
          {examples.length > 1 && (
            <div className="jy-chips jy-which">
              {examples.map((e, i) => (
                <button key={e.href || i} type="button" className="jy-chip" aria-pressed={i === which} onClick={() => setWhich(i)}>
                  {e.when || `Game ${i + 1}`}
                </button>
              ))}
            </div>
          )}
          <Replay key={`${insight.id}-${which}`} example={example} autoPlay />
        </div>
      )}
      <div className="jy-insight-words">
        {insight.counts?.length > 0 && (
          <div className="jy-fracs">
            {insight.counts.map((c) => (
              <Fraction key={c.label} n={c.part} of={c.whole} label={c.label} tone={c.good ? "good" : "care"} />
            ))}
          </div>
        )}
        {insight.what_it_may_mean && <p>{insight.what_it_may_mean}</p>}
        {insight.other_reading && <p className="jy-other">{insight.other_reading}</p>}
        {insight.ask && <Ask insight={insight} />}
        {insight.next?.text && (
          <div className="jy-next">
            <p>{insight.next.text}</p>
            {insight.next.href && insight.next.label && (
              <Link to={insight.next.href} className="jy-btn">{insight.next.label} <ArrowRight aria-hidden="true" /></Link>
            )}
          </div>
        )}
        {insight.how_counted && (
          <details className="jy-how">
            <summary>Where this comes from</summary>
            <p>{insight.how_counted}</p>
          </details>
        )}
      </div>
    </div>
  );
}

export default function PlayerBehind({ player, startWith }) {
  const rows = useMemo(
    () => (player?.dimensions || []).flatMap((dim) =>
      (dim.insights || []).map((insight, i) => ({ insight, dim, first: i === 0 }))),
    [player]
  );
  const [chosen, setChosen] = useState(undefined);
  if (!rows.length) return null;
  const opening = rows.some((r) => r.insight.id === startWith) ? startWith : rows[0].insight.id;
  const open = chosen === undefined ? opening : chosen;

  return (
    <section className="jy-stage jy-section" data-testid="journey-player" aria-labelledby="jy-player-title">
      <div className="jy-wrap">
        <h2 id="jy-player-title">{player.title || "The player behind the moves"}</h2>
        <p className="jy-sub">{INTRO}</p>
        <div className="jy-reads" style={{ gridTemplateRows: `repeat(${rows.length}, auto) 1fr` }}>
          {rows.map(({ insight, dim, first }) => {
            const isOpen = insight.id === open;
            return (
              <div className="jy-read" key={insight.id} data-open={isOpen} data-first={first}>
                <h3>
                  {first && <span className="jy-dim">{dim.title}</span>}
                  <button
                    type="button"
                    aria-expanded={isOpen}
                    data-testid={`journey-insight-${insight.id}`}
                    onClick={() => setChosen(isOpen && !beside() ? null : insight.id)}
                  >
                    <span>{insight.headline}</span>
                    <ChevronDown aria-hidden="true" />
                  </button>
                </h3>
                {isOpen && (
                  <div className="jy-read-panel" role="region" aria-label={insight.headline}>
                    <p className="jy-panel-head" aria-hidden="true">{insight.headline}</p>
                    <Insight insight={insight} />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
