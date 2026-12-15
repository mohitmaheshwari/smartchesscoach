// The first lesson (docs/meet_your_coach_scope.md): the rules behind the
// scenes, kept out of the components so they can be read and tested alone.
import { API } from "@/App";

// What the coach says back to the Scene 2 answer. The coach is told that
// answer (services/coaching_conversation.py, StudentContext.wants), and it
// picks which kind of position comes first (services/onboarding_moments.py,
// LEAD_FOR_MOTIVATION). It does not choose the lessons, so none of these may
// promise that it does.
export const MOTIVATION_REPLIES = Object.freeze({
  stuck_rating: "That’s a frustrating place to be. Show me how you think.",
  repeat_mistakes: "Knowing it and doing it in a game are two different things. Show me how you think.",
  lose_winning_games: "Those are the ones that hurt. Show me how you think.",
  get_stronger: "I like that. Show me how you think.",
  enjoy_learning: "Good. Then no tests, just chess. Show me how you think.",
});

export const MOMENTS_PER_LESSON = 3;

// Asked before the first position (the "level" scene), and again only if it
// was skipped. "learning_moves" is the student who wants to learn chess: they
// are taught how the pieces move (StepsScene), never handed a puzzle.
export const LEVEL_QUESTION = "Where are you with chess right now?";

export const SELF_LEVELS = Object.freeze([
  { value: "learning_moves", label: "I’m new to chess and want to learn how to play" },
  { value: "know_rules", label: "I know the rules and play with friends" },
  { value: "plays_regularly", label: "I play regularly and know some openings" },
  { value: "experienced", label: "I’m experienced and know my theory" },
]);

// ── resume ──────────────────────────────────────────────────────────────
// Kept in this browser and, scene by scene, on the account
// (/settings/profile -> /onboarding/status), so another device carries on too.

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

/** The lesson as the account remembers it, in this page's words. Nulls are
 *  left out so they never wipe what this browser knows. */
export function lessonFromAccount(place) {
  if (!place) return null;
  const all = {
    scene: place.scene, gameId: place.game_id, wasLoss: place.was_loss,
    found: place.found, readingSince: place.reading_since, at: place.at, motivation: place.motivation,
    level: place.level,
  };
  return Object.fromEntries(Object.entries(all).filter(([, v]) => v !== undefined && v !== null));
}

/** Where they got to last, on whichever device that was. */
export function latestLesson(here, onAccount) {
  if (!here || !onAccount) return here || onAccount;
  return (here.at || 0) > (onAccount.at || 0) ? { ...onAccount, ...here } : { ...here, ...onAccount };
}

/** What to keep on the account at each scene. Never finishes onboarding. */
export function lessonForAccount(lesson) {
  return {
    still_in_lesson: true,
    player_motivation: lesson.motivation || null,
    // Saved as it is given, so the first position is already at their level.
    self_assessed_level: lesson.level || null,
    detected_rating: lesson.detected?.rating ?? null,
    detected_platform: lesson.detected?.platform ?? null,
    first_lesson: {
      scene: lesson.scene, game_id: lesson.gameId ?? null, was_loss: lesson.wasLoss ?? null,
      found: lesson.found ?? null, reading_since: lesson.readingSince ?? null, at: lesson.at ?? null,
    },
  };
}

/** True once per sitting. A reload, or a phone throwing the page away while
 *  its screen is locked, is still the same sitting. */
export function isNewSitting(userId) {
  if (!userId) return false;
  try {
    const key = `${keyFor(userId)}:sitting`;
    const isNew = !window.sessionStorage.getItem(key);
    window.sessionStorage.setItem(key, "1");
    return isNew;
  } catch {
    return false;
  }
}

/** Which scene to open on. `null` means the lesson is over: go home. */
export function openingScene({ startAt, needsOnboarding, finishedAt, saved, hasAccount }) {
  if (startAt === "connect") return "connect";
  // /learn-the-moves: the rules classes, whether or not onboarding is over.
  if (startAt === "steps") return "steps";
  // These three are about one game. Onboarding counts as finished as soon as
  // that game has been read, which is exactly when they begin.
  const aboutAGame = ["reading", "discovery", "objective"].includes(saved?.scene);
  // Finished since, on another device.
  if (needsOnboarding === false && Date.parse(finishedAt) > (saved?.at || 0)) return null;
  if (needsOnboarding === false) return aboutAGame && saved.gameId ? saved.scene : null;
  // A name is already linked, and nothing says which game we were on. Asking
  // for the username again is the one thing we must not do: they gave it, and
  // their games are already here. Pick the first game and carry on reading.
  if (aboutAGame && !saved.gameId) return "resume";
  if (saved?.scene) return saved.scene;
  return hasAccount ? "resume" : "meet";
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

// A session can end mid-lesson: it expired, or the password was changed on
// another device. The lesson listens for this, whichever scene it is on.
export const SIGNED_OUT = "first-lesson:signed-out";

export async function callApi(path, body, { signal } = {}) {
  const res = await fetch(`${API}${path}`, {
    credentials: "include",
    signal,
    ...(body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) {
    window.dispatchEvent(new Event(SIGNED_OUT));
    throw Object.assign(new Error("You’ve been signed out. Please sign in again."), { status: 401 });
  }
  if (!res.ok) {
    throw Object.assign(new Error(typeof data.detail === "string" ? data.detail : ""), { status: res.status });
  }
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
    // The server saved the name but could not reach the platform to confirm
    // it. Stopping here is the point: going on to the import would fail on the
    // same outage, and the sentence below it tells the student to check their
    // spelling — which would be wrong, and would send them to change a name
    // that is correct and already saved.
    if (data.platform_unavailable) {
      throw new Error(data.message || `${PLATFORM_NAME[a.platform]} isn’t answering right now. We’ve saved your name and we’ll try again shortly.`);
    }
    if (data.assessed_rating && (!detected || a.platform === "chess.com")) {
      detected = { rating: data.assessed_rating, platform: a.platform };
    }
  }
  let found = 0;
  let imported = 0;
  // One failing name must not throw away a site that worked. A student with a
  // good Chess.com name and a dead Lichess one used to see "I couldn't get any
  // games for u on Lichess", with no sign that their Chess.com games had just
  // come in. Each site's outcome is collected and only a total failure throws.
  const failed = [];
  for (const a of accounts) {
    onStep(`Bringing in your ${PLATFORM_NAME[a.platform]} games…`);
    let data;
    try {
      data = await callApi("/import-games", { platform: a.platform, username: a.username });
    } catch {
      // A name that does not exist usually gets this far on Lichess, and the
      // server's own words ("Could not fetch Lichess games") do not help.
      failed.push(a.platform);
      continue;
    }
    found += Math.min(Number(data.total_found) || 0, GAMES_KEPT);
    imported += Number(data.imported) || 0;
  }

  const total = Math.max(found, imported);
  // Nothing came in anywhere: now it is a failure, and the student is told
  // which site to look at.
  if (!total && failed.length) {
    const names = failed.map((p) => PLATFORM_NAME[p]).join(" or ");
    const only = accounts.find((a) => failed.includes(a.platform));
    throw new Error(`I couldn’t get any games for “${only.username}” on ${names}. Check the spelling, then try again.`);
  }
  // Something came in. The dead name is a note beside the success, not a
  // failure on top of it.
  const note = total && failed.length
    ? `I couldn’t find your ${failed.map((p) => PLATFORM_NAME[p]).join(" or ")} account, so I’ve used your other games. You can fix that name in Settings.`
    : "";
  return { detected, found: total, imported, note, failed };
}
