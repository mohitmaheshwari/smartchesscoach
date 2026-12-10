/**
 * How they are developing: each thing the coach and the student work on, with
 * the different kinds of evidence side by side. None of them is a step towards
 * another, and none is called the only one that matters.
 */
import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import Fraction from "./Fraction";
import Replay from "./Replay";

const KINDS = [
  ["explored", "What you’ve explored"],
  ["understood", "What you understand"],
  ["with_help", "With help"],
  ["alone", "On your own"],
  ["in_games", "In your games"],
];
const STATE = { current: "We’re on this now", resting: "Resting for now", earlier: "Worked on before" };

/** The same thing said twice on the same day is one line. */
const once = (lines) => (lines || []).filter((l, i, all) =>
  l?.text && all.findIndex((x) => x?.text === l.text && x?.when === l.when) === i);

/**
 * The kinds of evidence that exist for one objective. The server sends them
 * either as `evidence` (a list with its own titles) or as one list per kind.
 * A kind with nothing in it yet is left out, not shown as a failure.
 */
export function evidenceOf(objective) {
  if (Array.isArray(objective.evidence)) {
    const past = objective.state !== "current";
    return objective.evidence
      .filter((k) => k.state !== "nothing_yet" && !(past && k.state === "unknown"))
      .map((k) => ({ key: k.key, title: k.title, text: k.text, lines: once(k.steps) }))
      .filter((k) => k.text || k.lines.length);
  }
  return KINDS.map(([key, title]) => ({ key, title, lines: once(objective[key]) })).filter((k) => k.lines.length);
}

function Evidence({ objective }) {
  const kinds = evidenceOf(objective);
  if (!kinds.length) return null;
  return (
    <div className="jy-kinds">
      {kinds.map(({ key, title, text, lines }) => (
        <div key={key} data-testid={`journey-kind-${key}`}>
          <h4>{title}</h4>
          {text && <p>{text}</p>}
          <ul>
            {lines.map((l) => (
              <li key={`${l.when}-${l.text}`}>
                {l.href ? <Link to={l.href}>{l.text}</Link> : l.text}
                {l.when && <span className="jy-quiet">{l.when}</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

export function Chart({ chart }) {
  return (
    <div className="jy-chart" data-testid={`journey-chart-${chart.key}`}>
      <h4>{chart.title}</h4>
      {chart.what_it_says && <p>{chart.what_it_says}</p>}
      <div className="jy-fracs">
        {(chart.bars || []).map((b) => (
          <Fraction
            key={b.key}
            n={b.part}
            of={b.whole}
            label={b.label}
            unit={chart.good_label}
            tone={chart.too_few || b.key !== "recent" ? "earlier" : undefined}
          />
        ))}
      </div>
      {chart.details && (
        <details className="jy-how"><summary>How to read this</summary><p>{chart.details}</p></details>
      )}
    </div>
  );
}

function BeforeAfter({ data }) {
  if (!data?.before || !data?.after) return null;
  return (
    <div className="jy-then" data-testid="journey-before-after">
      {data.text && <p className="jy-then-text">{data.text}</p>}
      <div className="jy-then-boards">
        <Replay example={data.before} label="Then" />
        <Replay example={data.after} label="Now" />
      </div>
    </div>
  );
}

function Objective({ objective, charts = [], titled = true }) {
  const next = objective.coach_next;
  return (
    <article className="jy-obj" data-testid={`journey-objective-${objective.key}`}>
      <div className={`jy-obj-head ${charts.length ? "has-chart" : ""}`}>
        <div>
          {titled && (
            <>
              <p className="jy-quiet">
                {objective.since_text
                  || [STATE[objective.state], objective.since && `since ${objective.since}`].filter(Boolean).join(", ")}
              </p>
              <h3>{objective.title}</h3>
            </>
          )}
          {!titled && objective.since_text && <p className="jy-why">{objective.since_text}</p>}
          {objective.why_chosen && <p className="jy-why" data-testid="progress-why">{objective.why_chosen}</p>}
          {objective.revisited && <p className="jy-why">{objective.revisited}</p>}
        </div>
        {charts.length > 0 && <div>{charts.map((c) => <Chart key={c.key} chart={c} />)}</div>}
      </div>
      <Evidence objective={objective} />
      {(objective.still_to_do || next?.text) && (
        <div className="jy-obj-next">
          {objective.still_to_do && <div><h4>What still needs care</h4><p>{objective.still_to_do}</p></div>}
          {next?.text && (
            <div>
              <h4>What I’d like to do next</h4>
              <p>{next.text}</p>
              {next.href && <Link to={next.href} className="jy-more">{next.label || "Start"} <ArrowRight aria-hidden="true" /></Link>}
            </div>
          )}
        </div>
      )}
      <BeforeAfter data={objective.before_after} />
    </article>
  );
}

const ROAD = 5;

/** Where the two of them have actually worked. Places not used yet stay out. */
function Together({ items }) {
  return (
    <div className="jy-together" data-testid="journey-together">
      <h3>What we have done together</h3>
      <ul>
        {items.map((s) => (
          <li key={s.key}>
            {s.href ? <Link to={s.href}>{s.title}</Link> : <p className="jy-strong">{s.title}</p>}
            <p>{s.text}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Timeline({ items }) {
  const [all, setAll] = useState(false);
  return (
    <div className="jy-time" data-testid="journey-timeline">
      <h3>The road so far</h3>
      <ol>
        {(all ? items : items.slice(0, ROAD)).map((t, i) => (
          <li key={`${t.when}-${t.text}-${i}`}>
            <span className="jy-quiet">{t.when}</span>
            {t.href ? <Link to={t.href}>{t.text}</Link> : <p>{t.text}</p>}
          </li>
        ))}
      </ol>
      {!all && items.length > ROAD && (
        <button type="button" className="jy-more" onClick={() => setAll(true)}>Show the whole road</button>
      )}
    </div>
  );
}

/** Until the server sends `development`, the fields it already had say the same. */
const V1_KIND = { studied: "explored", with_help: "with_help", alone: "alone", in_games: "in_games" };
export function fromV1(data) {
  const w = data?.working_on;
  if (w?.status !== "ready") return null;
  const objective = {
    key: w.topic_key || "now", title: w.title, state: "current", since: w.since, why_chosen: w.why,
  };
  const add = (kind, line) => { objective[kind] = [...(objective[kind] || []), line]; };
  (data.steps || []).forEach((s) => {
    if (V1_KIND[s.key] && (s.state === "done" || s.state === "shown")) add(V1_KIND[s.key], { text: s.text });
  });
  if (data.change?.fact) add("in_games", { text: data.change.fact, href: data.change.game?.href });
  return { objectives: [objective], timeline: [] };
}

export default function Development({ data }) {
  const sent = data.development;
  const dev = sent?.objectives?.length || sent?.timeline?.length ? sent : fromV1(data);
  const charts = data.charts || [];
  const objectives = dev?.objectives || [];
  const timeline = once(dev?.timeline);
  const together = (dev?.surfaces || []).filter((s) => s.state === "used" && s.text);
  if (!objectives.length && !charts.length && !timeline.length) return null;

  const now = objectives.filter((o) => o.state === "current");
  const past = objectives.filter((o) => o.state !== "current");
  // A chart sits beside its own objective. The others get their own row, so
  // none is read as being about the wrong thing.
  const loose = charts.filter((c) => !now.some((o) => o.key === c.key));

  return (
    <section className="jy-section jy-band" data-testid="journey-development" aria-labelledby="jy-dev-title">
      <div className="jy-wrap">
        <h2 id="jy-dev-title">How you are developing</h2>
        {now.map((o) => <Objective key={o.key} objective={o} charts={charts.filter((c) => c.key === o.key)} />)}
        {loose.length > 0 && (
          <div className="jy-lately">
            <h3>{now.length ? "Also in your games" : "In your games"}</h3>
            <div className="jy-loose">{loose.map((c) => <Chart key={c.key} chart={c} />)}</div>
          </div>
        )}
        {(past.length > 0 || timeline.length > 0 || together.length > 0) && (
          <div className={`jy-dev-foot ${(past.length || together.length) && timeline.length ? "two" : ""}`}>
            {timeline.length > 0 && <Timeline items={timeline} />}
            {(past.length > 0 || together.length > 0) && (
              <div className="jy-side">
                {together.length > 0 && <Together items={together} />}
                {past.length > 0 && (
                  <div className="jy-past">
                    <h3>Other things we have worked on</h3>
                    {past.map((o) => (
                      <details key={o.key}>
                        <summary><span>{o.title}</span><span className="jy-quiet">{o.state_text || STATE[o.state]}</span></summary>
                        <Objective objective={o} titled={false} />
                      </details>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
