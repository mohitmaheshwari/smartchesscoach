import { act } from "react";
import { createRoot } from "react-dom/client";
import UnifiedProgress from "./UnifiedProgress";

/*
 * REWRITTEN 2026-12-09 with the page. The old file tested the phase-8 view
 * that /progress showed only when that gate was on. What it protected still
 * holds and is tested here: practice is never shown as improvement, a failed
 * read is said out loud and can be retried, and no backend reason string
 * reaches a student. Added: no empty state may hide something real.
 */

jest.mock("react-router-dom", () => ({
  Link: ({ to, children, ...rest }) => <a href={to} {...rest}>{children}</a>,
  useNavigate: () => jest.fn(),
}), { virtual: true });
jest.mock("@/components/LichessBoard", () => () => <div data-testid="board" />);
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>);
jest.mock("@/components/coach/HowYouPlayCard", () => () => null);
jest.mock("@/App", () => ({ API: "https://api.test/api" }));
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: { PROGRESS_VIEWED: "progress_viewed" },
  trackCurriculum: jest.fn(),
}));

const student = (over = {}) => ({
  schema_version: "progress_student.v1",
  stage: "read",
  games: { imported: 40, read: 40, being_read: 0 },
  working_on: {
    status: "ready",
    topic_key: "piece_safety",
    title: "Keeping your pieces safe",
    what_to_do: "Before you let go of a piece, ask whether they can take it.",
    why: "In your last 20 games, you put a piece where it could be taken 9 times.",
    since: "1 November",
  },
  change: {
    status: "not_enough",
    headline: "Not enough games yet.",
    detail: "You have played 7 games since 1 November. That is too few to say whether it is changing.",
    fact: "In 7 games since 1 November, you put a piece where it could be taken 3 times.",
    game: { href: "/game/g1?move=12", label: "See the latest one" },
  },
  steps: [
    { key: "studied", label: "Studied it", state: "done", text: "You have opened a lesson on this." },
    { key: "with_help", label: "Practised with help", state: "done", text: "You found it 2 times in practice." },
    { key: "alone", label: "Practised on your own", state: "not_yet", text: "Not yet." },
    { key: "in_games", label: "Doing it in your own games", state: "unknown", text: "Not enough games yet." },
  ],
  strengths: [{ kind: "moment", text: "You found Nf3.", href: "/game/g2?move=9" }],
  other_habits: [{ label: "Missing forks", text: "In 3 of your last 20 games." }],
  ...over,
});

const EMPTY = {
  working_on: { status: "none", message: "I need a few more analysed games before choosing your main focus." },
  change: null,
  steps: [],
  strengths: [],
  other_habits: [],
};

let container;
let root;
const el = (id) => container.querySelector(`[data-testid="${id}"]`);
const settle = () => act(async () => { for (let i = 0; i < 6; i += 1) await Promise.resolve(); });

const show = async (bodies) => {
  global.fetch = jest.fn((url) => {
    const path = Object.keys(bodies).find((p) => String(url).includes(p));
    const body = bodies[path];
    if (body instanceof Error) return Promise.reject(body);
    return Promise.resolve({ ok: body !== undefined, json: async () => body });
  });
  act(() => root.render(<UnifiedProgress user={{ user_id: "u" }} />));
  await settle();
};

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete global.fetch;
});

test("leads with the one thing, then what changed, then strengths, then details", async () => {
  await show({ "/progress/student": student() });
  const order = ["progress-working-on", "progress-change", "progress-steps", "progress-strengths", "progress-details"];
  const at = [...container.querySelectorAll("[data-testid]")]
    .map((n) => n.dataset.testid).filter((t) => order.includes(t));
  expect(at).toEqual(order);
  expect(el("progress-what-to-do").textContent).toBe("Before you let go of a piece, ask whether they can take it.");
  expect(el("progress-to-learn").getAttribute("href")).toBe("/learn");
  expect(el("progress-change-game").getAttribute("href")).toBe("/game/g1?move=12");
  expect(container.textContent).not.toMatch(/\d%/);
});

test("finished practice is not shown as getting better", async () => {
  await show({ "/progress/student": student() });
  expect(el("progress-step-with_help").dataset.state).toBe("done");
  expect(el("progress-step-in_games").dataset.state).toBe("unknown");
  expect(el("progress-steps").textContent).toContain("Only the last one counts as getting better.");
  expect(el("progress-change").textContent).toContain("Not enough games yet.");
});

test("the details cost nothing until they are opened", async () => {
  await show({
    "/progress/student": student(),
    "/progress/chances": { has_evidence: false, axes: [] },
    "/progress/complete-coaching": { enabled: false, paused: true, reason: "composition_disabled" },
  });
  expect(global.fetch).toHaveBeenCalledTimes(1);
  const details = el("progress-details");
  details.open = true;
  act(() => { details.dispatchEvent(new Event("toggle")); });
  await settle();
  expect(global.fetch).toHaveBeenCalledTimes(3);
  expect(container.textContent).toContain("In 3 of your last 20 games.");
  expect(container.textContent).not.toContain("composition_disabled");
});

test.each([
  ["no_games", "progress-empty", "has not read any of your games yet"],
  ["reading", "progress-reading", "reading 4 of your games now"],
  ["waiting", "progress-waiting", "has not read them yet"],
])("a student at %s gets that answer and nothing else", async (stage, id, words) => {
  await show({ "/progress/student": student({ ...EMPTY, stage, games: { imported: 9, read: 0, being_read: 4 } }) });
  expect(el(id).textContent).toContain(words);
  expect(el("progress-no-objective")).toBeNull();
  expect(el("progress-details")).toBeNull();
});

test("strengths are not hidden by an empty state", async () => {
  await show({ "/progress/student": student({ ...EMPTY, stage: "no_games", strengths: student().strengths }) });
  expect(el("progress-empty")).not.toBeNull();
  expect(el("progress-strengths").textContent).toContain("You found Nf3.");
});

test("games read but nothing to work on is said plainly, with the rest still there", async () => {
  await show({ "/progress/student": student({ ...EMPTY, strengths: student().strengths }) });
  expect(el("progress-no-objective").textContent).toContain("a few more analysed games");
  expect(el("progress-change")).toBeNull();
  expect(el("progress-strengths")).not.toBeNull();
  expect(el("progress-details")).not.toBeNull();
});

test("a section that could not load does not take the page with it", async () => {
  await show({ "/progress/student": student({ working_on: { status: "unavailable" }, change: null, steps: [] }) });
  expect(el("progress-load-error")).not.toBeNull();
  expect(el("progress-strengths")).not.toBeNull();
});

test.each([["http", undefined], ["network", new Error("offline")], ["malformed", {}]])(
  "a %s failure is explicit and can be retried", async (_name, body) => {
    await show({ "/progress/student": body });
    expect(el("progress-load-error").textContent).toContain("Your games and your work are safe.");
    expect(el("progress-empty")).toBeNull();
    global.fetch.mockImplementation(() => Promise.resolve({ ok: true, json: async () => student() }));
    act(() => { [...container.querySelectorAll("button")].find((b) => b.textContent.includes("Try again")).click(); });
    await settle();
    expect(el("progress-working-on")).not.toBeNull();
  }
);
