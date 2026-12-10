/**
 * The plain numbers, folded away at the foot of the page. Nothing is fetched
 * until the student opens it: the query runs over all of his moves.
 *
 * Every row is so many out of the times it came up, never a percentage, and a
 * row that did not come up lately simply has no recent line. "Punished" never
 * gets one: it is too rare for ten games to say anything.
 */
import { useEffect, useState } from "react";
import { ChevronDown } from "lucide-react";
import { API } from "@/App";
import Fraction from "./Fraction";

function Loaded({ habits }) {
  const [chances, setChances] = useState(undefined);
  useEffect(() => {
    let alive = true;
    fetch(`${API}/progress/chances`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null)
      .then((d) => alive && setChances(d));
    return () => { alive = false; };
  }, []);
  // Not shown on purpose: it tracks rating, and tells a student nothing to do.
  const axes = (chances?.has_evidence ? chances.axes || [] : []).filter((a) => a.key !== "critical" && a.chances > 0);
  return (
    <div className="jy-numbers" data-testid="progress-details-body">
      {chances === undefined && <p className="jy-quiet">One moment…</p>}
      {chances === null && <p className="jy-quiet" data-testid="progress-details-empty">These did not load this time.</p>}
      {chances && !axes.length && !habits?.length && (
        <p className="jy-quiet" data-testid="progress-details-empty">There is nothing more to show yet.</p>
      )}
      {axes.map((a) => (
        <div key={a.key} className="jy-chart" data-testid={`chance-row-${a.key}`}>
          <h4>{a.label}</h4>
          <div className="jy-fracs">
            <Fraction n={a.took} of={a.chances} label="All your games" tone="earlier" />
            {a.recent?.chances > 0 && (
              <Fraction n={a.recent.took} of={a.recent.chances} label={`Of those, your last ${chances.recent_games} games`} />
            )}
          </div>
        </div>
      ))}
      {habits?.map((h) => (
        <div key={h.label} className="jy-chart" data-testid="progress-habit"><h4>{h.label}</h4><p>{h.text}</p></div>
      ))}
    </div>
  );
}

export default function MoreNumbers({ habits }) {
  const [opened, setOpened] = useState(false);
  return (
    <section className="jy-wrap jy-more-numbers">
      <details data-testid="progress-details" onToggle={(e) => { if (e.currentTarget.open) setOpened(true); }}>
        <summary>More numbers from your games <ChevronDown aria-hidden="true" /></summary>
        {opened && <Loaded habits={habits} />}
      </details>
    </section>
  );
}
