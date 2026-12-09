// The first lesson (docs/meet_your_coach_scope.md): the rules behind the
// scenes, kept out of the components so they can be read and tested alone.
import { API } from "@/App";

// What the coach says back to the Scene 2 answer. The coach is told that
// answer (services/coaching_conversation.py, StudentContext.wants), but it
// does not choose the lessons, so none of these may promise that it does.
export const MOTIVATION_REPLIES = Object.freeze({
  stuck_rating: "That’s a frustrating place to be. Show me how you think.",
  repeat_mistakes: "Knowing it and doing it in a game are two different things. Show me how you think.",
  lose_winning_games: "Those are the ones that hurt. Show me how you think.",
  get_stronger: "I like that. Show me how you think.",
  enjoy_learning: "Good. Then no tests, just chess. Show me how you think.",
});

export const MOMENTS_PER_LESSON = 3;

export const SELF_LEVELS = Object.freeze([
  { value: "learning_moves", label: "I’m still learning how the pieces move" },
  { value: "know_rules", label: "I know the rules and play with friends" },
  { value: "plays_regularly", label: "I play regularly and know some openings" },
  { value: "experienced", label: "I’m experienced and know my theory" },
]);

// ── resume ──────────────────────────────────────────────────────────────
// Kept in this browser only. On another device the account link itself is
// the memory: the lesson reopens at "connect your games", already filled in.

const keyFor = (userId) => `chessguru:first-lesson:${userId}`;

export function loadLesson(userId) {
  if (!userId) return null;
  try {
    return JSON.parse(window.localStorage.getItem(keyFor(userId))) || null;
  } catch {
    return null;
  }
}

export function saveLesson(userId, lesson) {
  if (!userId) return;
  try {
    window.localStorage.setItem(keyFor(userId), JSON.stringify(lesson));
  } catch { /* private mode: the lesson still works, it just won't resume */ }
}

export function clearLesson(userId) {
  if (!userId) return;
  try { window.localStorage.removeItem(keyFor(userId)); } catch { /* as above */ }
}

/** Which scene to open on. `null` means the lesson is over: go home. */
export function openingScene({ startAt, needsOnboarding, saved, hasAccount }) {
  if (startAt === "connect") return "connect";
  // These three are about one game. Onboarding counts as finished as soon as
  // that game has been read, which is exactly when they begin.
  const aboutAGame = ["reading", "discovery", "objective"].includes(saved?.scene);
  if (needsOnboarding === false) return aboutAGame && saved.gameId ? saved.scene : null;
  if (aboutAGame && !saved.gameId) return "connect";
  if (saved?.scene) return saved.scene;
  return hasAccount ? "connect" : "meet";
}

// ── what the queue says, in the only words the page may use ─────────────

export function readingState(status) {
  switch (status?.status) {
    case "analyzed":
    case "completed":
      return "ready";
    case "failed":
    case "skipped":
      return "failed";
    case "processing":
      return status.retrying || status.retry_count > 0 ? "retrying" : "reading";
    default:
      return status?.retrying ? "retrying" : "waiting";
  }
}

// ── the server ──────────────────────────────────────────────────────────

export async function callApi(path, body) {
  const res = await fetch(`${API}${path}`, {
    credentials: "include",
    ...(body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "");
  return data;
}

// POST /import-games keeps at most this many per account, while total_found
// counts everything it looked at (up to 60 on Chess.com).
const GAMES_KEPT = 30;

export const PLATFORM_NAME = Object.freeze({ "chess.com": "Chess.com", lichess: "Lichess" });

/** Check each username on our server, then bring its games in.
 *  Throws with a sentence the student can read. */
export async function connectAccounts(accounts, onStep = () => {}) {
  let detected = null;
  for (const a of accounts.filter((x) => !x.linked)) {
    onStep(`Finding you on ${PLATFORM_NAME[a.platform]}…`);
    let data;
    try {
      data = await callApi("/settings/link-account", { platform: a.platform, username: a.username });
    } catch (err) {
      throw new Error(err.message || `I couldn’t find that ${PLATFORM_NAME[a.platform]} username. Check the spelling and try again.`);
    }
    if (data.assessed_rating && (!detected || a.platform === "chess.com")) {
      detected = { rating: data.assessed_rating, platform: a.platform };
    }
  }
  let found = 0;
  let imported = 0;
  for (const a of accounts) {
    onStep(`Bringing in your ${PLATFORM_NAME[a.platform]} games…`);
    let data;
    try {
      data = await callApi("/import-games", { platform: a.platform, username: a.username });
    } catch {
      // A name that does not exist usually gets this far on Lichess, and the
      // server's own words ("Could not fetch Lichess games") do not help.
      throw new Error(`I couldn’t get any games for “${a.username}” on ${PLATFORM_NAME[a.platform]}. Check the spelling, then try again.`);
    }
    found += Math.min(Number(data.total_found) || 0, GAMES_KEPT);
    imported += Number(data.imported) || 0;
  }
  return { detected, found: Math.max(found, imported), imported };
}
