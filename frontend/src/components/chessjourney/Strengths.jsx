/** What this player does well: one shown properly on a board, the rest in words. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import Replay from "./Replay";

function Words({ item }) {
  // `headline` is the short line; `text` is what actually happened -- the move
  // and the piece for a good decision seen once, the count for a recurring
  // one. Drawing `headline || text` meant the specific half never showed: a
  // good move he made once was praised without saying which move it was.
  const said = item.headline && item.text && item.text !== item.headline ? item.text : null;
  return (
    <>
      {item.kind_text && <p className="jy-kind" data-kind={item.kind}>{item.kind_text}</p>}
      <h3>{item.headline || item.text}</h3>
      {said && <p className="jy-well-said">{said}</p>}
      {item.why_it_was_good && <p>{item.why_it_was_good}</p>}
      {item.how_we_use_it && <p className="jy-use">{item.how_we_use_it}</p>}
    </>
  );
}

export default function Strengths({ items }) {
  const [which, setWhich] = useState(0);
  if (!items?.length) return null;
  const lead = items.find((s) => s.examples?.length) || null;
  const others = items.filter((s) => s !== lead);
  const examples = lead?.examples || [];
  const example = examples[Math.min(which, examples.length - 1)];

  return (
    <section className="jy-section jy-well" data-testid="progress-strengths" aria-labelledby="jy-well-title">
      <div className="jy-wrap">
        <h2 id="jy-well-title">What you do well</h2>
        {lead && (
          <div className="jy-well-lead">
            <div className="jy-well-words">
              <Words item={lead} />
              {examples.length > 1 && (
                <div className="jy-chips">
                  {examples.map((e, i) => (
                    <button key={e.href || i} type="button" className="jy-chip" aria-pressed={i === which} onClick={() => setWhich(i)}>
                      {e.when || `Game ${i + 1}`}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <div className="jy-well-board"><Replay key={which} example={example} /></div>
          </div>
        )}
        {others.length > 0 && (
          <ul className="jy-well-rest">
            {others.map((s) => (
              <li key={s.id || s.text}>
                <Words item={s} />
                {s.href && <Link to={s.href} className="jy-more">See the move <ArrowRight aria-hidden="true" /></Link>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
