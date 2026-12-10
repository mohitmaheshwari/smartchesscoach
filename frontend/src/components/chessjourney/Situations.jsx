/** How this player's games go when the situation changes. Observed, never explained as fact. */
import { useState } from "react";
import { ChevronDown } from "lucide-react";
import Fraction from "./Fraction";
import Replay from "./Replay";

const both = (a, b) => Number.isFinite(a) && Number.isFinite(b);

function Situation({ item }) {
  const [shown, setShown] = useState(false);
  return (
    <li className="jy-sit" data-testid={`journey-situation-${item.key}`}>
      <h3>{item.title}</h3>
      <div className="jy-sit-words">
        <p>{item.what_i_see}</p>
        {item.what_it_may_mean && <p className="jy-other">{item.what_it_may_mean}</p>}
        {item.example && (
          <button type="button" className="jy-more" aria-expanded={shown} onClick={() => setShown(!shown)}>
            {shown ? "Hide the game" : "Show me one"} <ChevronDown aria-hidden="true" className={shown ? "jy-up" : ""} />
          </button>
        )}
      </div>
      {both(item.part, item.whole) && (
        <div className="jy-fracs">
          <Fraction
            n={item.part}
            of={item.whole}
            label={item.part_label}
            tone={item.tone === "good" ? "good" : item.tone === "watch" ? "care" : undefined}
          />
          {both(item.usual_part, item.usual_whole) && (
            <Fraction n={item.usual_part} of={item.usual_whole} label={item.usual_label} tone="earlier" />
          )}
        </div>
      )}
      {shown && item.example && <div className="jy-sit-board"><Replay example={item.example} autoPlay /></div>}
    </li>
  );
}

// Eight or nine of these in a row read as a list of numbers, not as a coach
// talking (photographed 2026-12-10). The server already orders them by how
// much they are worth saying, so the first few are shown and the rest wait.
const AT_FIRST = 3;

export default function Situations({ items }) {
  const [all, setAll] = useState(false);
  if (!items?.length) return null;
  const shown = all ? items : items.slice(0, AT_FIRST);
  const rest = items.length - shown.length;
  return (
    <section className="jy-section" data-testid="journey-situations" aria-labelledby="jy-sit-title">
      <div className="jy-wrap">
        <h2 id="jy-sit-title">When the game changes</h2>
        <ul className="jy-sits">{shown.map((s) => <Situation key={s.key} item={s} />)}</ul>
        {(rest > 0 || all) && (
          <button
            type="button"
            className="jy-more jy-sits-more"
            aria-expanded={all}
            data-testid="journey-situations-more"
            onClick={() => setAll(!all)}
          >
            {all ? "Show fewer" : `Show the other ${rest}`}
            <ChevronDown aria-hidden="true" className={all ? "jy-up" : ""} />
          </button>
        )}
      </div>
    </section>
  );
}
