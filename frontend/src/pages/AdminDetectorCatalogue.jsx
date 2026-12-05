/**
 * /admin/detectors: the whole 523-row detector catalogue, and what each row
 * actually does today.
 *
 * Mohit, 2026-12-05: "give me the live page first, so I can see which all
 * behavioral detectors are built" -- then "but we had 523 detectors, right?"
 *
 * The number this page exists to make unmissable: 523 rows, 222 built, and
 * **12 allowed to say anything to a player**. 210 are built and muted. The
 * 12 that can speak are 7 mate patterns, 2 positional and 3 endgame rows --
 * not one of them describes the player. That is why a page asking "what kind
 * of player is he" cannot be built out of what exists, even though 222 rows
 * are written and running.
 *
 * Three walls, in the order a row has to pass them:
 *   1. is it built at all          (301 are not)
 *   2. may it speak                (210 built rows may not)
 *   3. does it separate players    (measured for the behavioural rows only)
 *
 * Read-only. Admin only.
 */
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { API } from "@/App";

const BEHAVIOUR = ["CG-01", "CG-02", "CG-03", "CG-04"];

const FILTERS = [
  { key: "all", label: "All" },
  { key: "built", label: "Built" },
  { key: "missing", label: "Not built" },
  { key: "speak", label: "Can speak to a player" },
  { key: "mute", label: "Built but muted" },
  { key: "behaviour", label: "About the player" },
];

function Badge({ tone, children }) {
  const tones = {
    good: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30",
    warn: "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30",
    bad: "bg-rose-500/10 text-rose-700 dark:text-rose-400 border-rose-500/30",
    mute: "bg-muted text-muted-foreground border-border",
  };
  return (
    <span className={`inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-meta ${tones[tone] || tones.mute}`}>
      {children}
    </span>
  );
}

function Stat({ label, value, hint, tone }) {
  return (
    <div className={`rounded-card border p-4 ${tone === "bad" ? "border-rose-500/30 bg-rose-500/5" : "border-border"}`}>
      <p className="text-meta text-muted-foreground">{label}</p>
      <p className="mt-1 font-heading text-title text-foreground">{value}</p>
      {hint ? <p className="mt-1 text-meta text-muted-foreground">{hint}</p> : null}
    </div>
  );
}

export default function AdminDetectorCatalogue() {
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const [filter, setFilter] = useState("all");
  const [family, setFamily] = useState("");
  const [open, setOpen] = useState(null);

  useEffect(() => {
    fetch(`${API}/admin/detectors`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((data) => setState({ loading: false, data, error: null }))
      .catch((e) => setState({ loading: false, data: null, error: e.message }));
  }, []);

  const shown = useMemo(() => {
    let rows = state.data?.rows || [];
    if (family) rows = rows.filter((r) => r.family === family);
    if (filter === "built") rows = rows.filter((r) => r.built);
    if (filter === "missing") rows = rows.filter((r) => !r.built);
    if (filter === "speak") rows = rows.filter((r) => r.can_speak);
    if (filter === "mute") rows = rows.filter((r) => r.built && !r.can_speak);
    if (filter === "behaviour") rows = rows.filter((r) => BEHAVIOUR.includes(r.family));
    return rows;
  }, [state.data, filter, family]);

  if (state.loading) return <div className="cg-page p-8 text-body">Loading…</div>;
  if (state.error) {
    return (
      <div className="cg-page p-8 text-body text-rose-600" data-testid="detectors-error">
        {state.error}
      </div>
    );
  }

  const { totals, families, measured_on, caveats, calibration } = state.data;

  return (
    <div className="cg-page mx-auto max-w-5xl p-4 md:p-8" data-testid="admin-detector-catalogue">
      <Link to="/admin" className="text-note text-muted-foreground hover:underline">Admin</Link>
      <h1 className="mt-2 font-heading text-display text-foreground">Detector catalogue</h1>
      <p className="mt-2 max-w-3xl text-body text-muted-foreground">
        Every row has to pass three walls before a player hears anything: it has to be built, it
        has to be allowed to speak, and — if it claims something about the person rather than the
        board — it has to actually tell two players apart.
      </p>

      <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Rows in the catalogue" value={totals.rows} />
        <Stat label="Built" value={totals.built} hint={`${totals.not_built} not built`} />
        <Stat
          label="Can speak to a player"
          value={totals.can_speak}
          hint="everything else is silent"
          tone="bad"
        />
        <Stat
          label="Built but muted"
          value={totals.built_but_mute}
          hint="runs, nobody hears it"
          tone="bad"
        />
      </div>

      <div className="mt-4 rounded-card border border-border p-4">
        <p className="text-note text-foreground">
          By scope: {totals.by_scope?.move ?? 0} move · {totals.by_scope?.player ?? 0} player ·{" "}
          {totals.by_scope?.composite ?? 0} composite.{" "}
          {totals.behaviour_rows} rows describe the player rather than the board, of which{" "}
          {totals.separates_players} were measured to separate real players
          {totals.independent_signals
            ? ` — but those are only ${totals.independent_signals} different signals`
            : ""}
          .
        </p>
        {measured_on ? (
          <p className="mt-2 text-meta text-muted-foreground">
            Behaviour rows measured {measured_on} on {calibration?.players ?? "—"} players, capped
            at {calibration?.game_cap ?? "—"} games each. Everything else on this page is read live
            from the code.
          </p>
        ) : null}
        {(caveats || []).length ? (
          <ul className="mt-2 list-disc space-y-1 pl-5 text-meta text-muted-foreground">
            {caveats.map((c) => <li key={c}>{c}</li>)}
          </ul>
        ) : null}
      </div>

      <h2 className="mt-8 font-heading text-title text-foreground">By family</h2>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[34rem] text-note">
          <thead className="text-left text-muted-foreground">
            <tr>
              <th className="py-2">Family</th><th>Rows</th><th>Built</th>
              <th>Can speak</th><th className="w-1/2">What it covers</th>
            </tr>
          </thead>
          <tbody>
            {families.map((f) => (
              <tr
                key={f.family}
                onClick={() => { setFamily(family === f.family ? "" : f.family); setOpen(null); }}
                className={`cursor-pointer border-t border-border/60 hover:bg-muted/40 ${
                  family === f.family ? "bg-muted/60" : ""
                }`}
              >
                <td className="py-2 font-mono">{f.family}</td>
                <td>{f.rows}</td>
                <td className={f.built === 0 ? "text-rose-600 dark:text-rose-400" : ""}>{f.built}</td>
                <td className={f.can_speak === 0 ? "text-muted-foreground" : "text-emerald-700 dark:text-emerald-400"}>
                  {f.can_speak}
                </td>
                <td className="text-muted-foreground">{f.category}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-8 flex flex-wrap items-center gap-2">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            onClick={() => setFilter(f.key)}
            className={`rounded-full border px-3 py-1.5 text-note transition ${
              filter === f.key
                ? "border-foreground bg-foreground text-background"
                : "border-border text-muted-foreground hover:bg-muted/50"
            }`}
          >
            {f.label}
          </button>
        ))}
        {family ? (
          <button
            type="button"
            onClick={() => setFamily("")}
            className="rounded-full border border-border px-3 py-1.5 text-note text-muted-foreground hover:bg-muted/50"
          >
            {family} ✕
          </button>
        ) : null}
      </div>

      <p className="mt-3 text-meta text-muted-foreground">
        Showing {shown.length} of {totals.rows}
      </p>

      <div className="mt-3 space-y-2">
        {shown.map((r) => {
          const isOpen = open === r.id;
          return (
            <div key={r.id} className="rounded-card border border-border">
              <button
                type="button"
                onClick={() => setOpen(isOpen ? null : r.id)}
                className="flex w-full items-start gap-3 p-4 text-left hover:bg-muted/40"
                aria-expanded={isOpen}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-meta text-muted-foreground">{r.id}</span>
                    <span className="text-body font-medium text-foreground">{r.name}</span>
                    {r.built
                      ? <Badge tone="good">built</Badge>
                      : <Badge tone={r.status === "DATA" ? "bad" : "warn"}>not built</Badge>}
                    {r.can_speak
                      ? <Badge tone="good">can speak · {r.grade}</Badge>
                      : r.built ? <Badge tone="bad">muted</Badge> : null}
                    {r.separates_players ? <Badge tone="good">tells players apart</Badge> : null}
                    {r.confound ? <Badge tone="warn">confounded</Badge> : null}
                    {r.cluster && r.cluster.size > 1
                      ? <Badge tone="mute">overlaps {r.cluster.size - 1}</Badge>
                      : null}
                    {r.scope ? <Badge tone="mute">{r.scope}</Badge> : null}
                  </div>
                  {r.sentence || r.fires_when ? (
                    <p className="mt-1 line-clamp-2 text-note text-muted-foreground">
                      {r.sentence || r.fires_when}
                    </p>
                  ) : null}
                </div>
                <span className="mt-1 shrink-0 text-muted-foreground">{isOpen ? "−" : "+"}</span>
              </button>

              {isOpen ? (
                <div className="space-y-2 border-t border-border/60 p-4 text-note">
                  {r.status_plain ? <p className="text-foreground">{r.status_plain}</p> : null}
                  {r.grade_plain ? <p className="text-foreground">{r.grade_plain}</p> : null}
                  {r.fires_when ? (
                    <p className="text-muted-foreground">
                      <span className="text-foreground">Fires when: </span>{r.fires_when}
                    </p>
                  ) : null}
                  {r.must_not_fire ? (
                    <p className="text-muted-foreground">
                      <span className="text-foreground">Must NOT fire on: </span>{r.must_not_fire}
                    </p>
                  ) : null}
                  {r.blocker ? (
                    <p className="text-muted-foreground">
                      <span className="text-foreground">Waiting on: </span>{r.blocker}
                    </p>
                  ) : null}
                  {r.confound ? (
                    <p className="text-muted-foreground">
                      <span className="text-foreground">Rival explanation not ruled out: </span>
                      {r.confound}
                    </p>
                  ) : null}
                  {r.measured ? (
                    <div className="grid gap-2 pt-1 md:grid-cols-2">
                      <p className="text-muted-foreground">
                        Players measured: <span className="text-foreground">{r.measured.players ?? "—"}</span>
                      </p>
                      <p className="text-muted-foreground">
                        Average rate:{" "}
                        <span className="text-foreground">
                          {r.measured.mean_pct != null ? `${r.measured.mean_pct.toFixed(1)}%` : "—"}
                        </span>
                      </p>
                      <p className="text-muted-foreground">
                        Spread between players:{" "}
                        <span className="text-foreground">
                          {r.measured.spread_sd_pp != null ? `${r.measured.spread_sd_pp.toFixed(1)}pp` : "—"}
                        </span>
                      </p>
                      <p className="text-muted-foreground">
                        Measurement noise:{" "}
                        <span className="text-foreground">
                          {r.measured.noise_sd_pp != null ? `${r.measured.noise_sd_pp.toFixed(1)}pp` : "—"}
                        </span>
                      </p>
                      {r.measured.why_not ? (
                        <p className="text-muted-foreground md:col-span-2">
                          Not measurable: <span className="text-foreground">{r.measured.why_not}</span>
                        </p>
                      ) : null}
                      {Object.keys(r.measured.bands || {}).length ? (
                        <p className="text-muted-foreground md:col-span-2">
                          By level:{" "}
                          {Object.entries(r.measured.bands)
                            .map(([b, v]) => `${b.replace("_", " ")} ${v.rate_pct.toFixed(1)}%`)
                            .join(" · ")}
                        </p>
                      ) : null}
                    </div>
                  ) : null}
                  {r.quality_id ? (
                    <p className="pt-1 font-mono text-meta text-muted-foreground">{r.quality_id}</p>
                  ) : null}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}
