/**
 * The academy's own pages: set-up, the class view and one child's page.
 * docs/academy_pilot_scope.md. Staff only; the server checks the academy on
 * every call (routes/academy.py), so a link to another academy's batch is a 403.
 *
 * WhatsApp: there is no ChessGuru WhatsApp Business number yet, so "Send on
 * WhatsApp" opens WhatsApp with the parent's number and the message filled in,
 * and the coach presses send.
 */
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { API } from "@/App";
import Layout, { rememberAcademyStaff } from "@/components/Layout";
import ParentReport from "@/components/academy/ParentReport";
import { useCoachFile } from "@/lib/coachFile";
import { OpeningHabit, ProgressList, SittingNote, TrapCard, allTraps } from "@/components/coachfile/CoachFileBlocks";

async function call(path, { method = "GET", body } = {}) {
  const res = await fetch(`${API}${path}`, {
    method,
    credentials: "include",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Something went wrong. Try again.");
  return data;
}

function useLoad(path) {
  const [state, setState] = useState({ loading: true });
  const load = useCallback(async () => {
    try {
      setState((s) => ({ ...s, loading: !s.data }));
      setState({ data: await call(path) });
    } catch (err) {
      setState({ error: err.message });
    }
  }, [path]);
  useEffect(() => { load(); }, [load]);
  return [state, load];
}

const field = "rounded-lg border bg-background px-3 py-2 w-full";
const primary = "rounded-full bg-foreground px-4 py-2 font-semibold text-background disabled:opacity-60";
const secondary = "rounded-full border px-4 py-2 font-semibold";

function Page({ children }) {
  return (
    <Layout>
      <div className="mx-auto grid w-full max-w-5xl gap-6 px-4 py-6">{children}</div>
    </Layout>
  );
}

function Eyebrow({ children }) {
  return <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">{children}</p>;
}

function Card({ children, className = "" }) {
  return <section className={`grid gap-3 rounded-2xl border bg-card p-5 ${className}`}>{children}</section>;
}

function WhatsAppButton({ href, label = "Send on WhatsApp", onClick }) {
  return (
    <a href={href} target="_blank" rel="noreferrer" onClick={onClick}
      className="inline-flex items-center rounded-full bg-emerald-600 px-4 py-2 font-semibold text-white">
      {label}
    </a>
  );
}

function CopyButton({ text, label = "Copy link" }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" className={secondary} onClick={async () => {
      try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); }
      catch { window.prompt?.("Copy this link", text); }
    }}>
      {done ? "Copied" : label}
    </button>
  );
}

// ---------------------------------------------------------------------------
// /academy
// ---------------------------------------------------------------------------
/** The head coach's view: how each coach ran his students this week. */
function CoachesThisWeek({ academyId }) {
  const [state] = useLoad(`/academy/${academyId}/coaches`);
  if (state.loading || state.error || !state.data) return null;
  const d = state.data;
  return (
    <div className="grid gap-2 rounded-card border border-border/70 p-3" data-testid="coaches-this-week">
      <p className="text-sm font-semibold">This week</p>
      <p className="text-sm text-muted-foreground">
        {d.plans_waiting ? `${d.plans_waiting} plan${d.plans_waiting === 1 ? "" : "s"} waiting for a coach.` : "No plan is waiting for a coach."}
      </p>
      <ul className="grid gap-1 text-sm">
        {(d.coaches || []).map((c) => (
          <li key={c.user_id}>
            <span className="font-semibold">{c.name || "A coach"}</span>: approved {c.approved}
            {c.rule_changed ? ` (changed the rule on ${c.rule_changed})` : ""}, skipped {c.skipped}, reports sent {c.reports}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function AcademyHome() {
  const navigate = useNavigate();
  const [state, reload] = useLoad("/academy/me");
  const [form, setForm] = useState({ name: "", city: "" });
  const [batchName, setBatchName] = useState({});
  const [coachEmail, setCoachEmail] = useState({});
  const [coachReply, setCoachReply] = useState({});   // shown beside the form that was pressed
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    // Defensive on purpose. `call()` turns any unparseable 200 body into
    // {} and returns it as data, so an unexpected reply reaches here as an
    // object with no `academies` -- and an unguarded .length white-screens
    // the whole page. That happened live on 2026-11-27.
    if (state.data) rememberAcademyStaff((state.data.academies || []).length > 0);
  }, [state.data]);

  const run = async (fn) => {
    setError(""); setNote("");
    try { await fn(); await reload(); } catch (err) { setError(err.message); }
  };

  if (state.loading) return <Page><p>Loading…</p></Page>;
  if (state.error) return <Page><p className="text-red-600">{state.error}</p></Page>;
  const academies = state.data.academies || [];

  return (
    <Page>
      <header className="grid gap-1">
        <Eyebrow>ChessGuru for academies</Eyebrow>
        <h1 className="text-3xl font-extrabold">Your academy</h1>
      </header>
      {error && <p className="text-red-600">{error}</p>}
      {note && <p className="text-emerald-700">{note}</p>}

      {/* Nothing set up yet. This used to be two raw forms with the parent
          card stacked on top for everybody, including somebody who had just
          pressed "I'm a coach or academy" on the landing page. The set-up
          itself now lives at /academy/start, which knows which of the two
          they are -- docs/academy_onboarding_scope.md. */}
      {academies.length === 0 && (
        <Card>
          <h2 className="text-xl font-semibold">Let's set you up</h2>
          <p>
            It takes about two minutes: name your academy, add one batch, add
            your first children. A parent is a shorter version of the same
            thing.
          </p>
          <Link
            to="/academy/start"
            data-testid="academy-start-setup"
            className={primary + " w-fit inline-flex min-h-[44px] items-center"}
          >
            Start setting up
          </Link>
        </Card>
      )}

      {academies.map((a) => (
        <div key={a.academy_id} className="grid gap-4">
          <h2 className="text-2xl font-bold">{a.name}{a.city ? ` · ${a.city}` : ""}</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            {a.batches.map((b) => (
              <Link key={b.batch_id} to={`/academy/batch/${b.batch_id}`}
                className="grid gap-1 rounded-2xl border bg-card p-5 hover:border-foreground">
                <span className="text-lg font-semibold">{b.name}</span>
                <span className="text-sm text-muted-foreground">
                  {b.children === 0 ? "No children yet" : b.children === 1 ? "One child" : `${b.children} children`}
                  {b.coach_name ? ` · ${b.coach_name}` : ""}
                </span>
              </Link>
            ))}
          </div>
          <Card>
            <h3 className="font-semibold">Add a batch</h3>
            <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => {
              e.preventDefault();
              run(() => call(`/academy/${a.academy_id}/batches`, { method: "POST", body: batchName[a.academy_id] || {} }));
            }}>
              <label className="grid gap-1.5 text-sm" htmlFor={`batch-name-${a.academy_id}`}>
                <span className="font-medium">Batch name</span>
                <input id={`batch-name-${a.academy_id}`} className={`${field} min-h-[44px] sm:w-56`} placeholder="Saturday batch"
                  value={(batchName[a.academy_id] || {}).name || ""}
                  onChange={(e) => setBatchName({ ...batchName, [a.academy_id]: { ...(batchName[a.academy_id] || {}), name: e.target.value } })} />
              </label>
              <label className="grid gap-1.5 text-sm" htmlFor={`batch-coach-${a.academy_id}`}>
                <span className="font-medium">Who coaches it</span>
                <input id={`batch-coach-${a.academy_id}`} className={`${field} min-h-[44px] sm:w-56`} placeholder="Coach Priya"
                  value={(batchName[a.academy_id] || {}).coach_name || ""}
                  onChange={(e) => setBatchName({ ...batchName, [a.academy_id]: { ...(batchName[a.academy_id] || {}), coach_name: e.target.value } })} />
              </label>
              <button className={`${primary} min-h-[44px]`} type="submit">Add batch</button>
            </form>
          </Card>
          {(a.my_role === "owner" || a.my_role === "admin") && (
            <Card>
              <h3 className="font-semibold">Coaches</h3>
              <ul className="grid gap-1 text-sm">
                {a.staff.map((s) => <li key={s.user_id}>{s.name || s.email} · {s.role}</li>)}
              </ul>
              <CoachesThisWeek academyId={a.academy_id} />
              <form className="flex flex-wrap items-end gap-2" onSubmit={async (e) => {
                e.preventDefault();
                setCoachReply({});
                try {
                  const out = await call(`/academy/${a.academy_id}/coaches`, { method: "POST", body: { email: coachEmail[a.academy_id] || "" } });
                  setCoachReply({ [a.academy_id]: { text: `${out.name || "The coach"} can now open this academy.` } });
                  reload();
                } catch (err) {
                  setCoachReply({ [a.academy_id]: { text: err.message, bad: true } });
                }
              }}>
                <label className="grid gap-1.5 text-sm" htmlFor={`coach-email-${a.academy_id}`}>
                  <span className="font-medium">Coach's ChessGuru email</span>
                  <input id={`coach-email-${a.academy_id}`} className={`${field} min-h-[44px] sm:w-72`} placeholder="priya@example.com"
                    type="email"
                    value={coachEmail[a.academy_id] || ""}
                    onChange={(e) => setCoachEmail({ ...coachEmail, [a.academy_id]: e.target.value })} />
                </label>
                <button className={`${secondary} min-h-[44px]`} type="submit">Add coach</button>
              </form>
              {coachReply[a.academy_id] && (
                <p role="status" data-testid="add-coach-reply"
                  className={coachReply[a.academy_id].bad ? "text-red-600" : "text-emerald-700"}>
                  {coachReply[a.academy_id].text}
                </p>
              )}
            </Card>
          )}
        </div>
      ))}
    </Page>
  );
}

// ---------------------------------------------------------------------------
// class games, on the batch page
// ---------------------------------------------------------------------------
function ClassGames({ batchId, rows }) {
  const [state, reload] = useLoad(`/academy/batch/${batchId}/class-games`);
  const ready = rows.filter((r) => r.consent === "given");
  const [white, setWhite] = useState("");
  const [black, setBlack] = useState("");
  const [made, setMade] = useState(null);
  const [error, setError] = useState("");

  const create = async (e) => {
    e.preventDefault();
    setError("");
    try {
      setMade(await call(`/academy/batch/${batchId}/class-games`, {
        method: "POST", body: { white_student_id: white, black_student_id: black },
      }));
      reload();
    } catch (err) {
      setError(err.message);
    }
  };
  const nameOf = (id) => (rows.find((r) => r.student_id === id) || {}).name;

  return (
    <Card>
      <h2 className="text-lg font-semibold">Class games</h2>
      <p>Pair two children. Each gets a link to play the other here. The game counts in their weekly report.</p>
      {ready.length < 2 ? (
        <p className="text-sm text-muted-foreground">Two children with a parent's agreement are needed.</p>
      ) : (
        <form className="flex flex-wrap items-center gap-2" onSubmit={create}>
          <label htmlFor="cg-white" className="sr-only">White</label>
          <select id="cg-white" className={`${field} sm:w-48`} value={white} onChange={(e) => setWhite(e.target.value)}>
            <option value="">White…</option>
            {ready.map((r) => <option key={r.student_id} value={r.student_id}>{r.name}</option>)}
          </select>
          <span>plays</span>
          <label htmlFor="cg-black" className="sr-only">Black</label>
          <select id="cg-black" className={`${field} sm:w-48`} value={black} onChange={(e) => setBlack(e.target.value)}>
            <option value="">Black…</option>
            {ready.map((r) => <option key={r.student_id} value={r.student_id}>{r.name}</option>)}
          </select>
          <button className={primary} type="submit" disabled={!white || !black}>Start game</button>
        </form>
      )}
      {error && <p className="text-red-600">{error}</p>}
      {made && (
        <div className="grid gap-2 rounded-xl border border-emerald-300 p-3">
          <p>Game ready. Open each link on the child's device, or send it to the parent.</p>
          {["white", "black"].map((c) => (
            <div key={c} className="flex flex-wrap items-center gap-2">
              <span className="w-28 font-semibold">{nameOf(c === "white" ? white : black)} ({c})</span>
              <CopyButton text={made.links[c]} />
              <WhatsAppButton href={made.whatsapp[c]} label="Send to parent" />
            </div>
          ))}
        </div>
      )}
      {(state.data?.games || []).length > 0 && (
        <ul className="grid gap-1.5 text-sm">
          {state.data.games.map((g) => (
            <li key={g.class_game_id} className="flex flex-wrap items-center gap-2">
              <span className="font-semibold">{g.white_name} – {g.black_name}</span>
              <Pill>{g.status === "playing" ? (g.turn === "white" ? `${g.white_name} to move` : `${g.black_name} to move`) : g.status_words}</Pill>
              {g.status === "playing" && (
                <>
                  <CopyButton text={g.links.white} label={`${g.white_name}'s link`} />
                  <CopyButton text={g.links.black} label={`${g.black_name}'s link`} />
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------------------
// /academy/batch/:batchId
// ---------------------------------------------------------------------------
const TREND_TONE = {
  less: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
  more: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300",
};
const HOMEWORK_TONE = {
  kept: TREND_TONE.less, held: TREND_TONE.less, not_started: TREND_TONE.more,
};

function Pill({ tone, children }) {
  return <span className={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-[13px] font-bold ${tone || "bg-muted"}`}>{children}</span>;
}

export function AcademyBatch() {
  const { batchId } = useParams();
  const navigate = useNavigate();
  const [state, reload] = useLoad(`/academy/batch/${batchId}`);
  const blank = { display_name: "", lichess_username: "", chesscom_username: "", parent_name: "", parent_phone: "" };
  const [kid, setKid] = useState(blank);
  const [added, setAdded] = useState(null);
  const [error, setError] = useState("");
  const [planBusy, setPlanBusy] = useState("");
  const [planError, setPlanError] = useState("");

  const planAct = async (label, path) => {
    setPlanBusy(label); setPlanError("");
    try { await call(path, { method: "POST", body: {} }); await reload(); }
    catch (err) { setPlanError(err.message); }
    finally { setPlanBusy(""); }
  };

  if (state.loading) return <Page><p>Loading…</p></Page>;
  if (state.error) return <Page><p className="text-red-600">{state.error}</p></Page>;
  const view = state.data;

  const addKid = async (e) => {
    e.preventDefault();
    setError("");
    try {
      const out = await call(`/academy/batch/${batchId}/students`, { method: "POST", body: kid });
      setAdded({ ...out, name: kid.display_name });
      setKid(blank);
      reload();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <Page>
      <header className="grid gap-1">
        <Link to="/academy" className="text-sm text-muted-foreground underline">{view.academy.name}</Link>
        <h1 className="text-3xl font-extrabold">{view.batch.name}</h1>
        <p>{view.summary}</p>
      </header>

      {view.topic && (
        <Card className="border-transparent bg-amber-50 dark:bg-amber-950/40">
          <Eyebrow>Suggested class topic</Eyebrow>
          <h2 className="text-xl font-semibold">{view.topic.headline}</h2>
          <p>{view.topic.line}</p>
        </Card>
      )}

      {view.rows.some((r) => r.plan?.status === "draft") && (
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className={primary} disabled={!!planBusy}
            onClick={() => planAct("all", `/academy/batch/${batchId}/plans/approve-all`)}>
            {planBusy === "all" ? "Approving…" : "Approve all drafts"}
          </button>
          <span className="text-sm text-muted-foreground">Each child sees the plan on their class link once it is approved.</span>
        </div>
      )}
      {planError && <p className="text-red-600">{planError}</p>}

      {view.rows.length > 0 && (
        <div className="overflow-x-auto rounded-2xl border bg-card">
          <table className="w-full min-w-[840px] border-collapse text-[15px]">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wider text-muted-foreground">
                <th className="p-3">Child</th><th className="p-3">Last seen</th><th className="p-3">Classes this week</th>
                <th className="p-3">Needs you?</th>
                <th className="p-3">Habit seen this week</th>
                <th className="p-3">Compared with last week</th><th className="p-3">Games</th>
                <th className="p-3">Homework</th><th className="p-3">Coach plan</th>
              </tr>
            </thead>
            <tbody>
              {view.rows.map((r) => (
                <tr key={r.student_id} className="cursor-pointer border-t hover:bg-muted/50"
                  onClick={() => navigate(`/academy/student/${r.student_id}`)}>
                  <td className="p-3 font-bold underline">{r.name}</td>
                  <td className="p-3" data-testid="seen-cell">
                    {r.seen_words || "—"}{r.consent === "given" && !r.has_login ? <span className="block text-xs text-muted-foreground">No login yet</span> : null}
                  </td>
                  <td className="p-3">{r.classes_week ?? "—"}</td>
                  <td className={`p-3 ${r.needs_you ? "font-bold text-amber-700 dark:text-amber-400" : ""}`}>
                    {r.needs_you ? `Yes. ${r.needs_you}` : "No"}
                  </td>
                  <td className="p-3">{r.consent === "given" ? r.habit : "—"}</td>
                  <td className="p-3">{r.consent === "given" ? <Pill tone={TREND_TONE[r.trend]}>{r.trend_words}</Pill> : "—"}</td>
                  <td className="p-3">{r.consent === "given" ? r.games_words : "—"}</td>
                  <td className="p-3">{r.consent === "given" ? <Pill tone={HOMEWORK_TONE[r.homework]}>{r.homework_words}</Pill> : "—"}</td>
                  <td className="p-3" data-testid="plan-cell">
                    {r.consent !== "given" || !r.plan || r.plan.status === "none" ? "—" : (
                      <div className="grid gap-1">
                        <span className="font-semibold">{r.plan.problem_label}</span>
                        {r.plan.cause_words && <span className="text-sm text-muted-foreground">{r.plan.cause_words}</span>}
                        <div className="flex flex-wrap items-center gap-2">
                          <Pill tone={PLAN_TONE[r.plan.status]}>{PLAN_WORDS[r.plan.status] || r.plan.status}</Pill>
                          {r.plan.status === "draft" && (
                            <button type="button" className="rounded-full border px-3 py-1 text-sm font-semibold" disabled={!!planBusy}
                              onClick={(e) => { e.stopPropagation(); planAct(r.student_id, `/academy/student/${r.student_id}/plan/approve`); }}>
                              {planBusy === r.student_id ? "Approving…" : "Approve"}
                            </button>
                          )}
                        </div>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ClassGames batchId={batchId} rows={view.rows} />

      {added && (
        <Card className="border-emerald-300">
          <h2 className="text-lg font-semibold">{added.name} is added</h2>
          {view.academy.kind === "family" ? (
            <>
              <p>Read and agree on the next page. Nothing is read until you do.</p>
              <a href={added.links.consent} className={primary + " w-fit"}>Read and agree</a>
            </>
          ) : (
            <>
              <p>Send the parent the link to agree. Nothing is read until they do.</p>
              <div className="flex flex-wrap gap-2">
                <WhatsAppButton href={added.whatsapp} label="Send consent link on WhatsApp" />
                <CopyButton text={added.links.consent} />
              </div>
            </>
          )}
        </Card>
      )}

      <Card>
        <h2 className="text-lg font-semibold">Add a child</h2>
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={addKid}>
          <input id="kid-name" className={field} placeholder="Child's first name" value={kid.display_name}
            onChange={(e) => setKid({ ...kid, display_name: e.target.value })} />
          <input id="kid-lichess" className={field} placeholder="Lichess username (if any)" value={kid.lichess_username}
            onChange={(e) => setKid({ ...kid, lichess_username: e.target.value })} />
          <input id="kid-chesscom" className={field} placeholder="Chess.com username (if any)" value={kid.chesscom_username}
            onChange={(e) => setKid({ ...kid, chesscom_username: e.target.value })} />
          <input id="kid-parent" className={field} placeholder="Parent's name" value={kid.parent_name}
            onChange={(e) => setKid({ ...kid, parent_name: e.target.value })} />
          <input id="kid-phone" className={field} placeholder="Parent's WhatsApp number" inputMode="tel" value={kid.parent_phone}
            onChange={(e) => setKid({ ...kid, parent_phone: e.target.value })} />
          <div className="flex items-center"><button className={primary} type="submit">Add child</button></div>
        </form>
        {error && <p className="text-red-600">{error}</p>}
      </Card>
    </Page>
  );
}

// ---------------------------------------------------------------------------
// coach plan (docs/coach_assistant_plan_scope.md, 2a and 2b)
// ---------------------------------------------------------------------------
const PLAN_TONE = {
  draft: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-300",
  approved: TREND_TONE.less,
  skipped: "bg-muted text-muted-foreground",
};
const PLAN_WORDS = { draft: "Ready to approve", approved: "Approved", skipped: "Skipped this week", none: "No plan" };
const SEEN_WORDS = { no: "didn't see it", ok: "saw it, thought it was fine", unsure: "not sure" };

function CoachPlanCard({ plan, studentId, name, onChange }) {
  const [ruleId, setRuleId] = useState(plan?.rule?.id || "");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { setRuleId(plan?.rule?.id || ""); }, [plan?.rule?.id]);
  if (!plan) return null;

  const act = async (label, path, body) => {
    setBusy(label); setError("");
    try { await call(path, { method: "POST", body }); await onChange(); }
    catch (err) { setError(err.message); }
    finally { setBusy(""); }
  };

  if (plan.status === "none") {
    return (
      <Card>
        <Eyebrow>Coach plan</Eyebrow>
        <p>{plan.reason || `No plan for ${name} this week yet.`}</p>
      </Card>
    );
  }
  const p = plan.problem || {};
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Eyebrow>Coach plan</Eyebrow>
        <Pill tone={PLAN_TONE[plan.status]}>{PLAN_WORDS[plan.status] || plan.status}</Pill>
      </div>

      <div className="grid gap-1">
        <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">Costliest problem</p>
        <p className="text-lg font-semibold">{p.label}</p>
        <p className="text-sm text-muted-foreground">
          Lost {p.games_lost} {p.games_lost === 1 ? "game" : "games"} that were level or better, across {p.games} {p.games === 1 ? "game" : "games"} ({p.moments} {p.moments === 1 ? "moment" : "moments"}).
        </p>
        {(plan.runners_up || []).length > 0 && (
          <p className="text-sm text-muted-foreground">
            Also seen: {plan.runners_up.map((r) => `${r.label} (${r.games_lost} lost, ${r.moments} ${r.moments === 1 ? "moment" : "moments"})`).join(" · ")}
          </p>
        )}
      </div>

      <div className="grid gap-2">
        <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">What {name}'s reflections say</p>
        {(plan.moments || []).length === 0 && <p className="text-sm">No moments picked yet.</p>}
        <ul className="grid gap-2">
          {(plan.moments || []).map((mo) => (
            <li key={mo.key} className="rounded-xl border p-3 text-sm" data-testid="plan-moment">
              <p className="font-semibold">{mo.san}{mo.date ? <span className="font-normal text-muted-foreground"> · {mo.date}</span> : null}
                {mo.pattern ? <span className="font-normal text-muted-foreground"> · {mo.pattern}</span> : null}</p>
              {mo.taker_words && <p className="text-muted-foreground">{mo.taker_words}</p>}
              {mo.answers ? (
                <p>
                  Wanted: {(mo.answers.wanted || []).length ? mo.answers.wanted.join(", ") : "not sure"} ·
                  {" "}Found it when asked: {mo.answers.found_when_asked ? "yes" : "no"} ·
                  {" "}In the game: {SEEN_WORDS[mo.answers.seen_in_game] || "not asked"}
                </p>
              ) : (
                <p className="text-muted-foreground">{mo.done ? "Reflected." : "Not reflected yet."}</p>
              )}
            </li>
          ))}
        </ul>
        {plan.cause?.words && <p><b>Cause:</b> {plan.cause.words}</p>}
      </div>

      {plan.warning_sign?.text && (
        <div className="grid gap-1">
          <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">Warning sign</p>
          <p>{plan.warning_sign.title ? <b>{plan.warning_sign.title}: </b> : null}{plan.warning_sign.text}</p>
        </div>
      )}

      <div className="grid gap-1">
        <label htmlFor={`plan-rule-${studentId}`} className="text-xs font-bold uppercase tracking-wider text-muted-foreground">Rule for real games this week</label>
        {(plan.rule_options || []).length > 1 && plan.status !== "approved" ? (
          <select id={`plan-rule-${studentId}`} className={field} value={ruleId} onChange={(e) => setRuleId(e.target.value)}>
            {plan.rule_options.map((o) => <option key={o.id} value={o.id}>{o.text}</option>)}
          </select>
        ) : (
          <p id={`plan-rule-${studentId}`}>{plan.rule?.text}</p>
        )}
      </div>

      {plan.last_check?.words && (
        <div className="grid gap-1">
          <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">Last week's check</p>
          <p>{plan.last_check.words}</p>
        </div>
      )}

      {plan.status === "approved" ? (
        <p className="text-sm text-muted-foreground">
          Approved{plan.approved_by_name ? ` by ${plan.approved_by_name}` : ""}. {name} sees it on the class link.
        </p>
      ) : (
        <div className="flex flex-wrap gap-2">
          <button type="button" className={primary} disabled={!!busy}
            onClick={() => act("approve", `/academy/student/${studentId}/plan/approve`, { rule_id: ruleId || undefined })}>
            {busy === "approve" ? "Approving…" : "Approve and send"}
          </button>
          {plan.status !== "skipped" && (
            <button type="button" className={secondary} disabled={!!busy}
              onClick={() => act("skip", `/academy/student/${studentId}/plan/skip`, {})}>
              Skip this week
            </button>
          )}
        </div>
      )}
      {error && <p className="text-red-600">{error}</p>}
    </Card>
  );
}

// ---------------------------------------------------------------------------
// /academy/student/:studentId
// ---------------------------------------------------------------------------
/** The child's login: the coach sets a username and a password and passes them on. */
function StudentLogin({ studentId, name, current, onSaved }) {
  const [username, setUsername] = useState(current || "");
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async (e) => {
    e.preventDefault();
    setBusy(true); setMsg("");
    try {
      const out = await call(`/academy/student/${studentId}/login`, {
        method: "POST", body: { username, password },
      });
      setMsg(`Saved. ${name} signs in at chessguru.ai/login with the username ${out.username} and this password.`);
      setPassword("");
      onSaved && onSaved();
    } catch (err) {
      setMsg(err.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card>
      <Eyebrow>{name}'s login</Eyebrow>
      <p className="text-sm text-muted-foreground">
        {current ? `Username: ${current}. Set a new password here if it is forgotten.` : `Give ${name} a username and a password to sign in with.`}
      </p>
      <form onSubmit={save} className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]" data-testid="student-login-form">
        <input className="rounded-control border border-border bg-background px-3 py-2 text-sm" placeholder="Username"
          value={username} onChange={(e) => setUsername(e.target.value)} autoCapitalize="none" required />
        <input className="rounded-control border border-border bg-background px-3 py-2 text-sm" placeholder="Password (6+ characters)"
          type="text" value={password} onChange={(e) => setPassword(e.target.value)} minLength={6} required />
        <button type="submit" className={primary} disabled={busy}>{current ? "Save" : "Create login"}</button>
      </form>
      {msg && <p className="text-sm">{msg}</p>}
    </Card>
  );
}

/**
 * The student's player file (docs/coach_pages_scope.md, "Academy"): the same
 * document his own coach pages read, so the coach and the child see one
 * answer. The habit itself is the coach plan above; this adds his openings,
 * traps, sittings and how each habit is changing. Read only after consent
 * (the server answers {enabled: false} before it).
 */
function StudentCoachFile({ studentId, name }) {
  const file = useCoachFile(`/academy/student/${studentId}/coach-file`);
  if (!file?.enabled) return null;
  if (file.state === "building") {
    return (
      <Card>
        <Eyebrow>From {name}'s games</Eyebrow>
        <p className="text-sm text-muted-foreground">Reading the games. This takes a moment the first time.</p>
      </Card>
    );
  }
  const notation = file.notation !== false;
  const openings = file.openings || [];
  const traps = allTraps(file);
  return (
    <Card>
      <Eyebrow>From {name}'s games</Eyebrow>
      <div data-testid="academy-coach-file" className="grid gap-6">
        <SittingNote sitting={file.sitting} />
        <div>
          <p className="text-lg font-semibold">How each habit is changing</p>
          <div className="mt-2">
            {(file.progress?.habits?.length || file.progress?.kept?.length) ? (
              <ProgressList file={{ ...file, habit: null }} />
            ) : (
              <p className="text-sm text-muted-foreground">None of the problems we can check showed up yet.</p>
            )}
          </div>
        </div>
        {(openings.length > 0 || traps.length > 0) && (
          <div className="grid gap-8">
            <p className="text-lg font-semibold">Opening file</p>
            {openings.map((h) => (
              <OpeningHabit key={`${h.side}-${h.line}-${h.idea}`} habit={h} notation={notation} canPlay={false} />
            ))}
            {traps.map((t) => <TrapCard key={`${t.key}-${t.headline}`} trap={t} notation={notation} showGame={false} />)}
          </div>
        )}
      </div>
    </Card>
  );
}

const OUTCOME_WORD = { win: "Won", loss: "Lost", draw: "Drew" };

/**
 * The child's recent games, each opening on the coach board, where the coach
 * can play any line to show the student (docs/play_any_line_scope.md).
 * Read only after the parent has agreed, like every other read of the games.
 */
function StudentGames({ studentId, name }) {
  const [state] = useLoad(`/academy/student/${studentId}/games`);
  const games = state.data?.games || [];
  if (!state.data?.enabled || games.length === 0) return null;
  return (
    <Card>
      <Eyebrow>{name}'s games</Eyebrow>
      <p className="text-sm text-muted-foreground">
        Open a game and move any piece to show {name} a line. The board answers each move.
      </p>
      <ul className="grid gap-1" data-testid="academy-student-games">
        {games.map((g) => (
          <li key={g.game_id}>
            <Link className="flex flex-wrap gap-x-2 text-sm hover:underline"
              to={`/academy/student/${studentId}/game/${g.game_id}`}>
              <span className="font-semibold">{OUTCOME_WORD[g.outcome] || "Played"}</span>
              <span>{g.opponent_name ? `vs ${g.opponent_name}` : ""}</span>
              <span className="text-muted-foreground">
                {g.played_at ? new Date(g.played_at).toLocaleDateString() : ""}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function AcademyStudent() {
  const { studentId } = useParams();
  const navigate = useNavigate();
  const [state, reload] = useLoad(`/academy/student/${studentId}`);
  const [note, setNote] = useState("");
  const [sent, setSent] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);

  if (state.loading) return <Page><p>Loading…</p></Page>;
  if (state.error) return <Page><p className="text-red-600">{state.error}</p></Page>;
  const view = state.data;
  const s = view.student;
  const consented = s.consent?.status === "given";

  const act = async (label, fn) => {
    setBusy(label); setError("");
    try { await fn(); } catch (err) { setError(err.message); } finally { setBusy(""); }
  };

  return (
    <Page>
      <header className="grid gap-1">
        <Link to={`/academy/batch/${view.batch.batch_id}`} className="text-sm text-muted-foreground underline">
          {view.academy.name} · {view.batch.name}
        </Link>
        <h1 className="text-3xl font-extrabold">{s.display_name}</h1>
        <p className="text-sm text-muted-foreground">
          {[s.lichess_username && `Lichess: ${s.lichess_username}`, s.chesscom_username && `Chess.com: ${s.chesscom_username}`].filter(Boolean).join(" · ") || "No online account added"}
          {s.parent_name ? ` · Parent: ${s.parent_name}` : ""}
        </p>
      </header>
      {error && <p className="text-red-600">{error}</p>}

      {!consented ? (
        <Card>
          <h2 className="text-lg font-semibold">Waiting for the parent to agree</h2>
          <p>Nothing about {s.display_name} is read until the parent agrees on the consent link.</p>
          <div className="flex flex-wrap gap-2">
            {view.academy.kind === "family" ? (
              <a href={view.links.consent} className={primary}>Read and agree</a>
            ) : (
              <>
                <WhatsAppButton href={view.whatsapp_consent} label="Send consent link on WhatsApp" />
                <CopyButton text={view.links.consent} />
              </>
            )}
          </div>
        </Card>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,460px)]">
          <div className="grid content-start gap-4">
            {view.first_steps && (
              <Card>
                <Eyebrow>First steps classes</Eyebrow>
                {!view.first_steps.placed ? (
                  <p>{s.display_name} hasn't started yet. The first visit asks three quick questions to find the right class.</p>
                ) : view.first_steps.all_done ? (
                  <p>{s.display_name} has finished every rules class and is ready for real games.</p>
                ) : (
                  <p>Next class: <b>{view.first_steps.next?.title}</b></p>
                )}
                {view.first_steps.placed && (
                  <p className="text-sm text-muted-foreground" data-testid="first-steps-classes">
                    {view.first_steps.classes.map((c) => `${c.passed || c.skipped ? "✔" : "○"} ${c.title}`).join("  ·  ")}
                  </p>
                )}
                {view.first_steps.last && <p className="text-sm">Last class: {view.first_steps.last.parent}</p>}
                {view.first_steps.notes?.length > 0 && (
                  <p className="text-sm">What the taps show: {s.display_name} {view.first_steps.notes.join("; ")}.</p>
                )}
                <div className="flex flex-wrap gap-2">
                  {view.academy.kind === "family" ? (
                    <a href={view.links.class} className={primary}>Open the class</a>
                  ) : (
                    <WhatsAppButton href={view.whatsapp_class} label="Send class link on WhatsApp" />
                  )}
                  <CopyButton text={view.links.class} label="Copy class link" />
                </div>
              </Card>
            )}
            <Card>
              <Eyebrow>This week</Eyebrow>
              <p className="text-lg">{view.row.habit}</p>
              <p className="text-sm text-muted-foreground">
                Compared with last week: {view.row.trend_words} · Homework: {view.row.homework_words}
              </p>
              <div className="flex flex-wrap gap-2">
                <button type="button" className={secondary} disabled={!!busy}
                  onClick={() => act("refresh", async () => { await call(`/academy/student/${studentId}/refresh`, { method: "POST" }); await reload(); })}>
                  {busy === "refresh" ? "Reading games…" : "Refresh from games"}
                </button>
              </div>
              {!view.week_built_at && (
                <p className="text-sm">
                  {s.lichess_username || s.chesscom_username
                    ? "The first games are being imported. Press Refresh in a few minutes."
                    : `This week fills in when ${s.display_name} finishes a lesson or plays a class game.`}
                </p>
              )}
            </Card>
            <CoachPlanCard plan={view.plan} studentId={studentId} name={s.display_name} onChange={reload} />
            <StudentCoachFile studentId={studentId} name={s.display_name} />
            <StudentGames studentId={studentId} name={s.display_name} />
            <StudentLogin studentId={studentId} name={s.display_name} current={view.login?.username} onSaved={reload} />
            {(view.preview?.sections || []).some((sec) => sec.kind === "good") && (
              <Card>
                <Eyebrow>A good moment</Eyebrow>
                {(view.preview.sections.find((sec) => sec.kind === "good") || {}).confirmed ? (
                  <p>You confirmed this move. The report says so, in your name.</p>
                ) : (
                  <>
                    <p>Does this move show {s.display_name} understands the idea? If you confirm it, the report says so in your name.</p>
                    <button type="button" className={secondary} disabled={!!busy}
                      onClick={() => act("confirm", async () => { await call(`/academy/student/${studentId}/confirm-good-moment`, { method: "POST", body: {} }); await reload(); })}>
                      Yes, it shows they understand
                    </button>
                  </>
                )}
              </Card>
            )}
            <Card>
              <Eyebrow>Your note to the parent</Eyebrow>
              <textarea id="coach-note" rows={4} className={field} value={note} maxLength={400}
                placeholder={`One or two sentences about ${s.display_name}. Words only.`}
                onChange={(e) => setNote(e.target.value)} />
              <div className="flex flex-wrap gap-2">
                <button type="button" className={primary} disabled={!!busy || !view.preview || !!view.preview?.blocked}
                  onClick={() => act("approve", async () => {
                    setSent(await call(`/academy/student/${studentId}/report`, { method: "POST", body: { coach_note: note } }));
                    await reload();
                  })}>
                  Approve this week's report
                </button>
              </div>
              {view.preview?.blocked && <p className="text-sm">{view.preview.blocked}</p>}
              {sent && (
                <div className="grid gap-2 rounded-xl border border-emerald-300 p-3">
                  <p>Approved. The parent's link now shows this report.</p>
                  <div className="flex flex-wrap gap-2">
                    <WhatsAppButton href={sent.whatsapp}
                      onClick={() => { call(`/academy/student/${studentId}/sent`, { method: "POST" }).catch(() => {}); }} />
                    <CopyButton text={sent.link} />
                  </div>
                </div>
              )}
              {view.last_report && !sent && (
                <p className="text-sm text-muted-foreground">
                  Last report approved by {view.last_report.approved_by_name}
                  {view.last_report.first_opened_at ? ". The parent has opened it." : ". Not opened yet."}
                </p>
              )}
            </Card>
            <Card>
              <Eyebrow>Links for the family</Eyebrow>
              <div className="flex flex-wrap gap-2">
                <CopyButton text={view.links.report} label="Copy report link" />
                {(view.preview?.sections || []).some((sec) => sec.kind === "homework") && (
                  <CopyButton text={view.links.homework} label="Copy homework link" />
                )}
              </div>
              {!confirmRemove ? (
                <button type="button" className="w-fit text-sm text-red-700 underline" onClick={() => setConfirmRemove(true)}>
                  Remove {s.display_name} and delete their data
                </button>
              ) : (
                <div className="flex flex-wrap items-center gap-2">
                  <span>This cannot be undone.</span>
                  <button type="button" disabled={!!busy}
                    className="rounded-full bg-red-600 px-4 py-2 font-semibold text-white disabled:opacity-60"
                    onClick={() => act("remove", async () => {
                      await call(`/academy/student/${studentId}`, { method: "DELETE" });
                      navigate(`/academy/batch/${view.batch.batch_id}`);
                    })}>
                    {busy === "remove" ? "Removing…" : "Remove"}
                  </button>
                  <button type="button" className={secondary} onClick={() => setConfirmRemove(false)}>Keep</button>
                </div>
              )}
            </Card>
          </div>
          <div className="grid content-start gap-2">
            <Eyebrow>What the parent will see</Eyebrow>
            {view.preview ? <ParentReport report={view.preview} /> : <p>Nothing to report yet this week.</p>}
          </div>
        </div>
      )}
    </Page>
  );
}
