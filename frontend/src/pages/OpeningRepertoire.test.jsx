/**
 * /openings is a coach, not a catalogue: one order, one session, no promises
 * the data cannot keep, and nothing empty that looks broken.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import OpeningRepertoire from "./OpeningRepertoire";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let mockSearch = "";
jest.mock("react-router-dom", () => ({
  useSearchParams: () => [new URLSearchParams(mockSearch), () => {}],
  Link: ({ to, children, ...rest }) => <a href={to} {...rest}>{children}</a>,
}), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: new Proxy({}, { get: (_t, k) => k }),
  trackCurriculum: jest.fn(),
}), { virtual: true });
jest.mock("framer-motion", () => ({
  motion: new Proxy({}, { get: (made, tag) => {
    const { createElement } = jest.requireActual("react");
    made[tag] = made[tag] || (({ children, initial, animate, exit, transition, ...p }) => createElement(tag, p, children));
    return made[tag];
  } }),
  AnimatePresence: ({ children }) => <>{children}</>,
  useReducedMotion: () => true,
}), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/ChessLoader", () => () => <div data-testid="loader" />, { virtual: true });
jest.mock("@/components/LichessBoard", () => ({ fen }) => <div data-fen={fen} />, { virtual: true });

const FEN = "rnbqkbnr/ppp1pppp/8/8/2pP4/2N5/PP2PPPP/R1BQKBNR b KQkq - 1 3";
const family = (name, over = {}) => ({
  family_key: name.toLowerCase().replace(/\W/g, "_"), name, games: 12, variations: [],
  familiarity: "regular", early_decisions: "no_repeated_problem", studied: {},
  preview_fen: FEN, preview_line_san: ["d4"], lesson_key: "k", ...over,
});
const WHY = "It cost you. There is a stronger move.";
const REC = {
  objective: { key: "o1", title: "Bring out a new piece first", why: WHY, kind: "early_decision" },
  opening: { lesson_key: "qg", name: "Queen's Gambit", player_color: "black", family_key: "qg" },
  board: { fen: FEN, orientation: "black", line_san: [], arrows: [
    { from: "c8", to: "f5", kind: "played" }, { from: "a7", to: "a6", kind: "better" }] },
  evidence: [{ game_id: "g1", date: "2026-11-12", href: "/game/g1?move=3" }, { game_id: "g2", date: "2026-10-30" }],
  status: "new", cta: { label: "Start the session", href: "/openings/qg?objective=o1" },
  practice: { play_with_coach: { available: false, href: null },
    watch_with_coach: { available: null, href: "/watch/model?fen=x", availability_url: "/api/coach/watch/model/availability?fen=x" } },
};
const DATA = {
  assessment: { headline: "One early choice keeps costing you.", body: ["You mostly play the Italian Game.", WHY], games_read: 60, uncertainty: null },
  recommendation: REC, continue: null, recent_developments: [],
  repertoire: { white: [family("Italian Game")], black: [] }, library: { count: 41 },
};

let container;
let root;
let calls;
async function show(data, { watch = false, fail = false } = {}) {
  calls = [];
  global.fetch = jest.fn((url) => {
    calls.push(url);
    if (url === "/api/openings/coach") return Promise.resolve({ ok: !fail, status: fail ? 500 : 200, json: async () => data });
    if (url.includes("availability")) return Promise.resolve({ ok: true, json: async () => ({ available: watch }) });
    if (url === "/api/openings/library") return Promise.resolve({ ok: true, json: async () => ({ openings: [{ key: "a", name: "Alekhine", color: "black" }] }) });
    return Promise.resolve({ ok: true, json: async () => ({}) });
  });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(<OpeningRepertoire user={{ user_id: "u" }} />));
  await act(async () => {});
}
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  mockSearch = "";
});
const q = (id) => container.querySelector(`[data-testid="${id}"]`);

test("the order is the coach, the session, unfinished work, new games, families, then the folds", async () => {
  await show({ ...DATA,
    continue: { name: "Italian Game", href: "/openings/it", state: "seen_only" },
    recent_developments: [{ game_id: "g9", date: "2026-12-08", event: "new_opening", text: "Something new." }] });
  const order = ["opening-assessment", "opening-session", "opening-continue", "opening-recent", "opening-families", "opening-statistics", "opening-library"].map(q);
  expect(order.every(Boolean)).toBe(true);
  for (let i = 1; i < order.length; i += 1) {
    expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  }
});

test("the reason is said once, and the folds cost nothing until opened", async () => {
  await show(DATA);
  expect(container.textContent.split(WHY)).toHaveLength(2);
  expect(q("opening-session-start").getAttribute("href")).toBe("/openings/qg?objective=o1");
  expect(calls).not.toContain("/api/openings/library");
  expect(calls).not.toContain("/api/openings/repertoire");
});

test("the model game appears only on a yes", async () => {
  await show(DATA);
  expect(calls).toContain("/api/coach/watch/model/availability?fen=x");
  expect(q("opening-model-game")).toBeNull();
  act(() => root.unmount());
  container.remove();
  await show(DATA, { watch: true });
  expect(q("opening-model-game").getAttribute("href")).toBe("/watch/model?fen=x");
});

test("the server's status and its reason for moving on are shown", async () => {
  await show({ ...DATA, recommendation: { ...REC, status: "studied", status_text: "Next, find the move yourself.", because: "Here is the next one." } });
  expect(q("opening-status").textContent).toBe("Next, find the move yourself.");
  expect(q("opening-because").textContent).toBe("Here is the next one.");
});

test("no games: the shared empty state, and no session or results", async () => {
  await show({ ...DATA, assessment: { headline: "Connect your games and I will read your openings.", body: [], games_read: 0, uncertainty: "x" }, recommendation: null, repertoire: { white: [], black: [] } });
  expect(q("openings-empty-import")).not.toBeNull();
  // A game with the coach does not fill this page, so it is not offered as a way to.
  expect(q("openings-empty").textContent).not.toContain("play one with your coach");
  expect(q("opening-no-session")).toBeNull();
  expect(q("opening-statistics")).toBeNull();
  expect(q("opening-library")).not.toBeNull();
});

test("a few games: the uncertainty is said and the missing session is explained", async () => {
  await show({ ...DATA, recommendation: null, assessment: { ...DATA.assessment, games_read: 7, uncertainty: "This is a first look." } });
  expect(q("opening-uncertainty").textContent).toBe("This is a first look.");
  expect(q("opening-no-session")).not.toBeNull();
});

test("a nameless game is never shown as an opening", async () => {
  await show({ ...DATA, recommendation: null,
    assessment: { ...DATA.assessment, body: ["You mostly play the Racing Kings - None as White.", "Fine."] },
    recent_developments: [{ game_id: "g", event: "new_opening", text: "You played the Racing Kings - None as White." }],
    repertoire: { white: [family("Racing Kings - None"), family("Undefined"), family("Italian Game")], black: [] } });
  expect(container.textContent).not.toMatch(/None|Undefined/);
  expect(container.textContent).toContain("Italian Game");
});

test("a failed read says so and can be tried again; view=library opens the library", async () => {
  mockSearch = "view=library";
  await show(DATA, { fail: true });
  expect(container.textContent).toContain("did not load");
  expect(container.textContent).toContain("Alekhine");
  await act(async () => [...container.querySelectorAll("button")].find((b) => b.textContent === "Try again").click());
  expect(calls.filter((c) => c === "/api/openings/coach")).toHaveLength(2);
});

test("while the coach reads, the page stands and the library already works", async () => {
  mockSearch = "view=library";
  let answer;
  global.fetch = jest.fn((url) => url === "/api/openings/coach"
    ? new Promise((r) => { answer = () => r({ ok: true, json: async () => DATA }); })
    : Promise.resolve({ ok: true, json: async () => ({ openings: [{ key: "a", name: "Alekhine", color: "black" }] }) }));
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(<OpeningRepertoire user={{ user_id: "u" }} />));
  await act(async () => {});
  expect(q("opening-reading")).not.toBeNull();
  const library = q("opening-library");
  expect(library.textContent).toContain("Alekhine");
  await act(async () => answer());
  expect(q("opening-session")).not.toBeNull();
  expect(q("opening-library")).toBe(library);
});

test("an opening the opponent chose is faced, not played", async () => {
  const fam = (chosen_by) => ({
    family_key: "scandinavian_defense", name: "Scandinavian Defense", player_color: "white",
    familiarity: "regular", early_decisions: "no_repeated_problem", variations: [], chosen_by,
  });
  await show({ ...DATA, repertoire: { white: [fam("opponent")], black: [] } });
  expect(container.textContent).toContain("You face this a lot.");
  expect(container.textContent).not.toContain("You play this a lot");
  act(() => root.unmount());
  container.remove();
  await show({ ...DATA, repertoire: { white: [fam("you")], black: [] } });
  expect(container.textContent).toContain("You play this a lot.");
});

test("a student whose only games are with the coach is told that, not to connect", async () => {
  await show({ ...DATA, assessment: { headline: "So far I have only seen our games together.",
    body: ["Bring those in and I will read your openings."], games_read: 0, state: "coach_games_only" },
    recommendation: null, repertoire: { white: [], black: [] } });
  expect(container.textContent).toContain("So far I have only seen our games together.");
  expect(q("openings-empty").textContent).toContain("Bring those in and I will read your openings.");
});
