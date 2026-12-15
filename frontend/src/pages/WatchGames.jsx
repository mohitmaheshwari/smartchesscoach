/**
 * Watch with coach: the player's recent games, each with its state and about how long.
 *
 * Mohit, 2026-12-09: "i need an option to see games watch with coach directly on site
 * with ETA". Before this, Watch opened only from inside one game's review page, and the
 * time left showed only after pressing. Here every game says whether it is ready, how
 * many moments it has, or about how long it would take, and a game being prepared shows
 * its progress live. Scope: docs/coach_session_engine_scope.md section 10.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Play, PowerOff, RefreshCw } from "lucide-react";
import { API } from "@/App";
import Layout from "@/components/Layout";
import { Button } from "@/components/ui/button";
import { WatchOverlay } from "@/components/review/WatchWithCoach";
import { timeLeft } from "@/components/review/watchPreparing";

const POLL_MS = 4000;
const PILL = "h-10 rounded-full px-4 text-note font-semibold gap-2 shrink-0";
const EYEBROW = "text-meta font-semibold uppercase tracking-[0.14em]";

/** "Ready in under a minute" / "Ready in about 3 minutes", from a predicted number of seconds. */
export function readyIn(seconds) {
  if (seconds == null) return "";
  if (seconds < 60) return "Ready in under a minute";
  const m = Math.round(seconds / 60);
  return m <= 1 ? "Ready in about a minute" : `Ready in about ${m} minutes`;
}

/** "New version in under a minute" / "New version in about 3 minutes". */
export function newIn(seconds) {
  const r = readyIn(seconds);
  return r ? r.replace(/^Ready in/, "New version in") : "";
}

/** "14 Dec" from a PGN date ("2026.12.14") or a stored time ("2026-12-14T16:04:08.389920+00:00").
 * Only a PGN date has its dots swapped: swapping every dot broke the stored time's fraction of a
 * second, and the raw string showed on screen (report_2026-12-14). Nothing shows if it can't be read. */
export function playedOn(value) {
  if (!value) return "";
  const s = String(value).trim();
  const pgn = s.match(/^(\d{4})\.(\d{2})\.(\d{2})$/);
  const d = new Date(pgn ? `${pgn[1]}-${pgn[2]}-${pgn[3]}T12:00:00` : s.replace(/(\.\d{3})\d+/, "$1"));
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

const RESULT = {
  won: { label: "Won", cls: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" },
  lost: { label: "Lost", cls: "bg-red-500/15 text-red-700 dark:text-red-300" },
  draw: { label: "Draw", cls: "bg-muted text-muted-foreground" },
};

/** What the row says about the game's Watch, and what its button does. */
function describe(g) {
  const offline = (g.progress || g.predicted || {}).worker_online === false;
  switch (g.state) {
    case "ready":
      if (g.old_rules) {
        return { line: "I can prepare this game better now", sub: newIn(g.predicted?.eta_seconds),
                 button: "Prepare again", icon: RefreshCw, primary: true, offline };
      }
      return { line: g.stops === 1 ? "1 moment to watch" : `${g.stops} moments to watch`,
               button: "Watch", icon: Play, primary: true };
    case "no_lesson":
      return { line: "Your coach can't show this lesson properly", button: null };
    case "no_moment":
      if (g.old_rules) {
        return { line: "I can prepare this game better now", sub: newIn(g.predicted?.eta_seconds),
                 button: "Prepare again", icon: RefreshCw, primary: true, offline };
      }
      return { line: "No mistakes to stop for", button: "Watch", icon: Play, primary: false };
    case "preparing":
      return { line: offline ? "Waiting for your coach's computer" : timeLeft(g.progress?.eta_seconds),
               button: "Open", icon: Play, primary: false, fraction: g.progress?.fraction ?? 0.04, offline };
    case "not_started":
      return { line: readyIn(g.predicted?.eta_seconds), button: "Watch", icon: Play, primary: true, offline };
    case "failed":
      return { line: "Your coach could not prepare this game", button: "Try again", icon: RefreshCw, primary: false };
    case "unsupported":
      return { line: "Works on standard chess games only", button: null };
    default:
      return { line: "", button: null };
  }
}

function GameRow({ game, onOpen }) {
  const d = describe(game);
  const result = RESULT[game.result];
  const Icon = d.icon;
  return (
    <li className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:gap-4" data-testid="watch-game-row">
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 items-baseline gap-2">
          <span className="truncate font-semibold text-foreground">vs {game.opponent || "Opponent"}</span>
          {game.opponent_rating ? <span className="text-note text-muted-foreground">{game.opponent_rating}</span> : null}
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-note text-muted-foreground">
          {result && <span className={`rounded-full px-2 py-0.5 text-meta font-semibold ${result.cls}`}>{result.label}</span>}
          <span>{playedOn(game.played_at)}</span>
          {game.time_control && <span className="capitalize">· {game.time_control}</span>}
          {game.opening && <span className="truncate">· {game.opening}</span>}
        </div>
      </div>
      <div className="flex min-w-0 items-center gap-3 sm:w-[23rem] sm:justify-end">
        <div className="min-w-0 flex-1 sm:text-right">
          <div className={`text-note ${d.offline ? "text-amber-700 dark:text-amber-300" : "text-foreground"}`}
               data-testid="watch-game-status">
            {d.line}
          </div>
          {d.sub && <div className="mt-0.5 text-meta text-muted-foreground">{d.sub}</div>}
          {d.fraction != null && (
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-border/70" aria-hidden="true">
              <div className="h-full rounded-full bg-primary transition-[width] duration-700 ease-out"
                   style={{ width: `${Math.max(4, Math.round(d.fraction * 100))}%` }} />
            </div>
          )}
        </div>
        {d.button && (
          <Button onClick={() => onOpen(game)} variant={d.primary ? "default" : "outline"} className={PILL}
                  data-testid="watch-game-open">
            <Icon className={`h-4 w-4 ${Icon === Play ? "fill-current" : ""}`} /> {d.button}
          </Button>
        )}
      </div>
    </li>
  );
}

export default function WatchGames({ user }) {
  const [games, setGames] = useState(null);
  const [state, setState] = useState("loading"); // loading | ok | off | error
  const [open, setOpen] = useState(null);
  const timer = useRef(null);

  const load = useCallback(async () => {
    clearTimeout(timer.current);
    try {
      const res = await fetch(`${API}/coach/watch/games`, { credentials: "include" });
      if (res.status === 404) { setState("off"); return; }
      if (!res.ok) throw new Error(String(res.status));
      const body = await res.json();
      setGames(body.games || []);
      setState("ok");
      if ((body.games || []).some((g) => g.state === "preparing")) timer.current = setTimeout(load, POLL_MS);
    } catch {
      setState((s) => (s === "ok" ? s : "error"));
      timer.current = setTimeout(load, POLL_MS * 2);
    }
  }, []);

  useEffect(() => { load(); return () => clearTimeout(timer.current); }, [load]);

  const offline = (games || []).some((g) => (g.progress || g.predicted || {}).worker_online === false);

  return (
    <Layout user={user}>
      <div className="mx-auto w-full max-w-3xl py-8" data-testid="watch-games-page"
           style={{ paddingLeft: "max(16px, env(safe-area-inset-left, 0px))",
                    paddingRight: "max(16px, env(safe-area-inset-right, 0px))" }}>
        <div className={`${EYEBROW} text-primary`}>Watch with coach</div>
        <h1 className="mt-2 font-serif text-title text-foreground" style={{ textWrap: "balance" }}>
          Watch your games with your coach
        </h1>
        <p className="mt-2 max-w-prose text-note text-muted-foreground">
          Your coach plays the game back and stops at every mistake, yours and your opponent's,
          and at captures that look free but are not.
        </p>

        {offline && (
          <div className="mt-5 flex items-start gap-3 rounded-panel border border-amber-500/30 bg-amber-500/10 p-4 text-note text-foreground"
               data-testid="watch-offline">
            <PowerOff className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            <span>Your coach's computer is off right now. Games you pick wait in line and start when it is back.</span>
          </div>
        )}

        <div className="mt-6 rounded-panel border border-border bg-card px-4 sm:px-5">
          {state === "loading" && <p className="py-6 text-note text-muted-foreground">Loading your games…</p>}
          {state === "off" && (
            <p className="py-6 text-note text-muted-foreground">Watch with coach is not switched on for your account yet.</p>
          )}
          {state === "error" && <p className="py-6 text-note text-muted-foreground">Could not load your games. Trying again…</p>}
          {state === "ok" && games.length === 0 && (
            <p className="py-6 text-note text-muted-foreground">No games yet. Import your games and they will show here.</p>
          )}
          {state === "ok" && games.length > 0 && (
            <ul className="divide-y divide-border">
              {games.map((g) => <GameRow key={g.game_id} game={g} onOpen={setOpen} />)}
            </ul>
          )}
        </div>
      </div>
      {open && createPortal(
        <WatchOverlay gameId={open.game_id} userColor={open.user_color} backLabel="Back to your games"
                      onClose={() => { setOpen(null); load(); }} />,
        document.body,
      )}
    </Layout>
  );
}
