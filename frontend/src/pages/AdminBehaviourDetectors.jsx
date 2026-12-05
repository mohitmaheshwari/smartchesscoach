/**
 * /admin/behaviour-detectors: which behavioural detectors are built, and
 * which of them can actually tell two players apart.
 *
 * Mohit, 2026-12-05: "give me the live page first, so I can see which all
 * behavioral detectors are built". There was no such page. "29 of 56 built"
 * lived in a chat log, so nobody could look at it, and the four traits he
 * actually asked for -- bold, timid, impulsive, fragile -- turned out to be
 * half unbuilt without that being visible anywhere.
 *
 * Two columns of truth, deliberately separate:
 *   BUILT       read live from the registry and the definitions file.
 *   SEPARATES   a dated measurement over 64 players. A row can be built and
 *               still be useless, because a number every player scores the
 *               same cannot personalise anything.
 *
 * Read-only. Admin only.
 */
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { API } from "@/App";

const FILTERS = [
  { key: "all", label: "All" },
  { key: "built", label: "Built" },
  { key: "missing", label: "Not built" },
  { key: "useful", label: "Tells players apart" },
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

function Stat({ label, value, hint }) {
  return (
    <div className="rounded-card border border-border p-4">
      <p className="text-meta text-muted-foreground">{label}</p>
      <p className="mt-1 font-heading text-title text-foreground">{value}</p>
      {hint ? <p className="mt-1 text-meta text-muted-foreground">{hint}</p> : null}
    </div>
  );
}

export default function AdminBehaviourDetectors() {
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const [filter, setFilter] = useState("all");
  const [open, setOpen] = useState(null);

  useEffect(() => {
    fetch(`${API}/admin/behaviour/detectors`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((data) => setState({ loading: false, data, error: null }))
      .catch((e) => setState({ loading: false, data: null, error: e.message }));
  }, []);

  const shown = useMemo(() => {
    const rows = state.data?.rows || [];
    if (filter === "built") return rows.filter((r) => r.built);
    if (filter === "missing") return rows.filter((r) => !r.built);
    if (filter === "useful") return rows.filter((r) => r.separates_players);
    return rows;
  }, [state.data, filter]);

  if (state.loading) return <div className="cg-page p-8 text-body">Loading…</div>;
  if (state.error) {
    return (
      <div className="cg-page p-8 text-body text-rose-600" data-testid="behaviour-error">
        {state.error}
      </div>
    );
  }

  const { totals, categories, measured_on, caveats, calibration, decomposition } = state.data;
  const byCategory = categories.map((c) => [c, shown.filter((r) => r.category === c)]);

  return (
    <div className="cg-page mx-auto max-w-5xl p-4 md:p-8" data-testid="admin-behaviour-detectors">
      <Link to="/admin" className="text-note text-muted-foreground hover:underline">Admin</Link>
      <h1 className="mt-2 font-heading text-display text-foreground">Behaviour detectors</h1>
      <p className="mt-2 max-w-3xl text-body text-muted-foreground">
        The 56 rows that are meant to describe what kind of player someone is — bold, timid,
        impulsive, fragile. Built means the code exists and runs. Tells players apart means it was
        measured and real players score differently on it; a row every player scores the same on
        cannot personalise anything, however well it is written.
      </p>

      <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Rows in the catalogue" value={totals.rows} />
        <Stat label="Built" value={totals.built} hint={`${totals.not_built} not built`} />
        <Stat
          label="Tells players apart"
          value={totals.separates_players}
          hint={`but only ${totals.independent_signals ?? "—"} different signals`}
        />
        <Stat label="Impossible" value={totals.impossible} hint="data never captured" />
      </div>

      <div className="mt-4 rounded-card border border-amber-500/30 bg-amber-500/5 p-4">
        <p className="text-note text-foreground">
          Measured {measured_on} on {calibration?.players ?? "—"} players, capped at{" "}
          {calibration?.game_cap ?? "—"} games each. The behaviour you look at moves the number{" "}
          {decomposition?.behaviour_effect_sd_pp
            ? `${decomposition.behaviour_effect_sd_pp.toFixed(1)}pp`
            : "—"}{" "}
          and who the player is moves it only{" "}
          {decomposition?.player_effect_sd_pp
            ? `${decomposition.player_effect_sd_pp.toFixed(1)}pp`
            : "—"}
          , which is why a within-player difference says the same thing about everybody.
        </p>
        {(caveats || []).length ? (
          <ul className="mt-2 list-disc space-y-1 pl-5 text-meta text-muted-foreground">
            {caveats.map((c) => <li key={c}>{c}</li>)}
          </ul>
        ) : null}
      </div>

      <div className="mt-6 flex flex-wrap gap-2">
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
      </div>

      {byCategory.map(([category, rows]) =>
        rows.length === 0 ? null : (
          <section key={category} className="mt-8">
            <h2 className="font-heading text-title text-foreground">{category}</h2>
            <p className="text-meta text-muted-foreground">
              {rows.filter((r) => r.built).length} of {rows.length} shown are built
            </p>

            <div className="mt-3 space-y-2">
              {rows.map((r) => {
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
                          {r.separates_players ? <Badge tone="good">tells players apart</Badge> : null}
                          {r.built && !r.separates_players
                            ? <Badge tone="mute">not measurable yet</Badge>
                            : null}
                          {r.confound ? <Badge tone="warn">confounded</Badge> : null}
                          {r.cluster && r.cluster.size > 1
                            ? <Badge tone="mute">overlaps {r.cluster.size - 1} other{r.cluster.size > 2 ? "s" : ""}</Badge>
                            : null}
                        </div>
                        <p className="mt-1 text-note text-muted-foreground">{r.sentence}</p>
                      </div>
                      <span className="mt-1 shrink-0 text-muted-foreground">{isOpen ? "−" : "+"}</span>
                    </button>

                    {isOpen ? (
                      <div className="border-t border-border/60 p-4 text-note">
                        <p className="text-foreground">{r.status_plain}</p>
                        {r.blocker ? (
                          <p className="mt-2 text-muted-foreground">
                            <span className="text-foreground">Waiting on: </span>{r.blocker}
                          </p>
                        ) : null}
                        {r.confound ? (
                          <p className="mt-2 text-muted-foreground">
                            <span className="text-foreground">Rival explanation not ruled out: </span>
                            {r.confound}
                          </p>
                        ) : null}
                        {r.measured ? (
                          <div className="mt-3 grid gap-2 md:grid-cols-2">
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
                              <p className="md:col-span-2 text-muted-foreground">
                                Not measurable: <span className="text-foreground">{r.measured.why_not}</span>
                              </p>
                            ) : null}
                            {Object.keys(r.measured.bands || {}).length ? (
                              <p className="md:col-span-2 text-muted-foreground">
                                By level:{" "}
                                {Object.entries(r.measured.bands)
                                  .map(([b, v]) => `${b.replace("_", " ")} ${v.rate_pct.toFixed(1)}%`)
                                  .join(" · ")}
                              </p>
                            ) : null}
                          </div>
                        ) : (
                          <p className="mt-2 text-muted-foreground">Never measured — it does not run.</p>
                        )}
                        {r.slice ? (
                          <p className="mt-3 font-mono text-meta text-muted-foreground">
                            {r.slice} vs {r.baseline} · {r.metric}
                          </p>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </section>
        )
      )}
    </div>
  );
}
