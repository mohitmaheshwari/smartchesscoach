import { act } from "react";
import { createRoot } from "react-dom/client";
import UnifiedProgress from "./UnifiedProgress";

/*
 * REWRITTEN 2026-12-10 with Your Chess Journey. What the older files protected
 * still holds: a failed read is said out loud and can be retried, no backend
 * reason string reaches a student, no empty state hides something real, and
 * there is never a bare percentage. Added: a section without evidence is left
 * out, and the page never again tells a student that only one kind of learning
 * counts.
 */

const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({
  Link: ({ to, children, ...rest }) => <a href={to} {...rest}>{children}</a>,
  useNavigate: () => mockNavigate,
}), { virtual: true });
jest.mock("@/components/LichessBoard", () => (p) => <div data-testid="board" data-fen={p.fen} />);
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>);
jest.mock("@/App", () => ({ API: "https://api.test/api" }));
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: { PROGRESS_VIEWED: "progress_viewed" },
  trackCurriculum: jest.fn(),
}));

const example = (over = {}) => ({
  fen: "r1bqkbnr/ppp2ppp/2np4/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4",
  orientation: "white",
  played: { san: "Ng5", uci: "f3g5" },
  better: { san: "O-O", uci: "e1g1" },
  reply: { san: "Qxg5", uci: "d8g5" },
  replay: [],
  text: "Your knight on g5 can be taken by the queen.",
  good: false,
  when: "2 December",
  href: "/game/g1?move=4",
  ...over,
});

const insight = (over = {}) => ({
  id: "thinking.quick",
  headline: "Your quick moves are where pieces go missing",
  what_i_see: "Eight of the eleven came on quick moves.",
  what_it_may_mean: "It looks like you do check, when you give yourself the time.",
  other_reading: null,
  sure: "likely",
  sure_text: "I see this often",
  counts: [{ label: "Quick moves", part: 8, whole: 60, good: false }],
  how_counted: "Your last 30 games.",
  examples: [example()],
  next: { text: "Look at what can take it.", label: "Practise this", href: "/training/pattern/piece_safety" },
  ask: { question: "Were you in a hurry there?", answers: [{ key: "yes", label: "I was rushing" }, { key: "unsure", label: "Let's look together" }], answered: null, thanks: null },
  ...over,
});

const student = (over = {}) => ({
  schema_version: "progress_student.v2",
  stage: "read",
  games: { imported: 40, read: 40, being_read: 0 },
  note: {
    id: "n1", status: "coach", updating: false,
    title: "You see the attack before you see the reply",
    paragraphs: ["You want the game to happen.", "What costs you is the move after."],
    written_on: "10 December", because_of: "your last 3 games", links: [],
  },
  player: {
    title: "The player behind the moves",
    dimensions: [
      { key: "thinking", title: "Thinking habits and attention", insights: [insight()] },
      { key: "preferences", title: "How you like to play", insights: [insight({ id: "pref.e4", headline: "You open with 1.e4", examples: [], ask: null, counts: [] })] },
    ],
  },
  situations: [{ key: "winning", title: "When you are winning", what_i_see: "You won 10 of 14.", what_it_may_mean: null, part: 10, whole: 14, part_label: "won", usual_part: null, usual_whole: null, tone: "neutral", example: null }],
  strengths: [{ id: "s1", kind: "moment", kind_text: "A good decision", text: "You found Nf3.", headline: "You hit back", why_it_was_good: "You took first.", examples: [], href: "/game/g2?move=9" }],
  charts: [{ key: "piece_safety", title: "Keeping your pieces safe", good_label: "safe", bars: [{ key: "before", label: "Earlier games", part: 180, whole: 212 }, { key: "recent", label: "Your last 10 games", part: 46, whole: 49 }], what_it_says: "46 of 49 lately.", too_few: false, details: "How." }],
  development: {
    objectives: [{
      key: "piece_safety", title: "Keeping your pieces safe", state: "current", since: "1 November", why_chosen: "It decides your losses.",
      explored: [{ text: "You studied the lesson.", when: null, href: null }], understood: [], with_help: [{ text: "You found 14 of 20.", when: null, href: null }],
      alone: [], in_games: [], still_to_do: "It slips when you hurry.", coach_next: { text: "Play one slow game.", label: "Play it", href: "/play-with-coach" },
      before_after: null,
    }],
    timeline: [{ when: "8 December", kind: "game", text: "You castled first.", href: null }],
  },
  working_on: { status: "ready", topic_key: "piece_safety", title: "Keeping your pieces safe", what_to_do: "Look first.", why: "It decides your losses.", since: "1 November" },
  change: null,
  steps: [],
  other_habits: [{ label: "Missing forks", text: "In 3 of your last 20 games." }],
  ...over,
});

const EMPTY = {
  note: null, player: null, situations: [], strengths: [], charts: [], development: null,
  working_on: { status: "none", message: "I need a few more games first." }, change: null, steps: [], other_habits: [],
};

let container;
let root;
const el = (id) => container.querySelector(`[data-testid="${id}"]`);
const button = (words) => [...container.querySelectorAll("button")].find((b) => b.textContent.includes(words));
const settle = () => act(async () => { for (let i = 0; i < 8; i += 1) await Promise.resolve(); });

const show = async (bodies) => {
  global.fetch = jest.fn((url) => {
    const path = Object.keys(bodies).sort((a, b) => b.length - a.length).find((p) => String(url).includes(p));
    const body = bodies[path];
    if (body instanceof Error) return Promise.reject(body);
    return Promise.resolve({ ok: body !== undefined, json: async () => body });
  });
  act(() => root.render(<UnifiedProgress user={{ user_id: "u" }} />));
  await settle();
};
const showStudent = (over) => show({ "/progress/student": student(over) });

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  mockNavigate.mockReset();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete global.fetch;
  jest.useRealTimers();
});

test("opens with the coach speaking, then the player, and is called Your Chess Journey", async () => {
  await showStudent();
  expect(container.querySelector("h1").textContent).toBe("Your Chess Journey");
  const order = ["journey-note", "progress-working-on", "journey-player", "journey-situations", "progress-strengths", "journey-development", "progress-details"];
  const at = [...container.querySelectorAll("[data-testid]")].map((n) => n.dataset.testid).filter((t) => order.includes(t));
  expect(at).toEqual(order);
  expect(container.textContent).not.toMatch(/\d%/);
});

test("Progress and Home name the same objective", async () => {
  await showStudent();
  expect(el("progress-working-on").textContent).toContain("Keeping your pieces safe");
  expect(el("progress-to-learn").getAttribute("href")).toBe("/play-with-coach");
  await showStudent({ development: null });
});

test("a section with nothing behind it is left out, not drawn empty", async () => {
  await showStudent({ player: null, situations: [], strengths: [], charts: [], development: null });
  ["journey-player", "journey-situations", "progress-strengths", "journey-before-after", "journey-timeline"]
    .forEach((id) => expect(el(id)).toBeNull());
  // What the server already knew still shows how he is developing.
  expect(el("journey-development").textContent).toContain("It decides your losses.");
});

test("only the kinds of learning that happened are listed, and none is called the only one", async () => {
  await showStudent();
  expect(el("journey-kind-explored")).not.toBeNull();
  expect(el("journey-kind-with_help").textContent).toContain("14 of 20");
  expect(el("journey-kind-alone")).toBeNull();
  expect(el("journey-kind-in_games")).toBeNull();
  expect(container.textContent).not.toMatch(/getting better|not yet/i);
});

test("the coach's own list of evidence is drawn, without what has not happened", async () => {
  const kind = (key, state, text, steps = []) => ({ key, title: `Title ${key}`, state, text, steps });
  await showStudent({
    development: {
      objectives: [
        { key: "piece_safety", title: "Keeping your pieces safe", state: "current", since: "1 December", since_text: "We started on this on 1 December.", why_chosen: "Why.", evidence: [
          kind("explored", "shown", "You looked at it twice.", [{ text: "You opened the lesson.", when: "2 December" }, { text: "You opened the lesson.", when: "2 December" }]),
          kind("alone", "nothing_yet", "We have not set you one yet."),
          kind("in_games", "unknown", "I go by what we see together."),
        ] },
        { key: "fork", title: "Spotting forks", state: "resting", state_text: "Set aside for now", evidence: [kind("in_games", "unknown", "I am not following this.")] },
      ],
      surfaces: [
        { key: "review", title: "Going through your games", state: "used", text: "We went through two games.", href: "/lab" },
        { key: "chat", title: "Talking it over", state: "nothing_yet", text: "We have not talked yet.", href: "/lab" },
      ],
      timeline: [{ when: "2 December", text: "You found the right move." }, { when: "2 December", text: "You found the right move." }],
    },
  });
  expect(el("journey-kind-explored").querySelectorAll("li")).toHaveLength(1);
  expect(el("journey-kind-alone")).toBeNull();
  expect(el("journey-kind-in_games").textContent).toContain("I go by what we see together.");
  expect(el("journey-timeline").querySelectorAll("li")).toHaveLength(1);
  expect(el("journey-together").textContent).toContain("We went through two games.");
  expect(container.textContent).not.toMatch(/We have not talked yet|I am not following this|not set you one/);
});

test("an insight opens onto the real position and says what could happen", async () => {
  await showStudent();
  const player = el("journey-player");
  expect(player.querySelectorAll('[data-testid="board"]')).toHaveLength(1);
  expect(player.textContent).toContain("Your knight on g5 can be taken by the queen.");
  act(() => player.querySelector('[data-testid="journey-stage-better"]').click());
  expect(player.textContent).toContain("A stronger move was O-O.");
  act(() => el("journey-insight-pref.e4").click());
  expect(el("journey-player").querySelectorAll('[data-testid="board"]')).toHaveLength(0);
});

test("the student's answer goes to the coach, and the coach replies", async () => {
  await show({ "/progress/student": student(), "/progress/student/answer": { saved: true, thanks: "Good to know.", href: null } });
  act(() => button("I was rushing").click());
  await settle();
  const [, options] = global.fetch.mock.calls.find(([u]) => String(u).endsWith("/answer"));
  expect(JSON.parse(options.body)).toEqual({ insight_id: "thinking.quick", answer: "yes" });
  expect(el("journey-thanks").textContent).toBe("Good to know.");
});

test("'let's look together' takes the student to the game", async () => {
  await show({ "/progress/student": student(), "/progress/student/answer": { saved: true, thanks: "x", href: "/game/g1?move=4" } });
  act(() => button("Let's look together").click());
  await settle();
  expect(mockNavigate).toHaveBeenCalledWith("/game/g1?move=4");
});

test("an answer that did not save is not thanked for", async () => {
  await show({ "/progress/student": student(), "/progress/student/answer": undefined });
  act(() => button("I was rushing").click());
  await settle();
  expect(el("journey-thanks")).toBeNull();
  expect(el("journey-ask").textContent).toContain("didn’t save");
});

test("both halves of every fraction are printed", async () => {
  await showStudent();
  const chart = el("journey-chart-piece_safety").textContent;
  expect(chart).toContain("180 of 212 safe");
  expect(chart).toContain("46 of 49 safe");
});

test("a game still being read never hides the letter", async () => {
  await showStudent({ games: { imported: 64, read: 63, being_read: 1 } });
  expect(el("progress-reading-more").textContent).toContain("still reading one of your games");
  expect(el("journey-note").textContent).toContain("You want the game to happen.");
});

test("a letter being rewritten is asked for once more, after twenty seconds", async () => {
  jest.useFakeTimers();
  await showStudent({ note: { ...student().note, updating: true } });
  global.fetch.mockImplementation(() => Promise.resolve({ ok: true, json: async () => student({ note: { ...student().note, id: "n2", title: "A new letter", updating: true } }) }));
  const before = global.fetch.mock.calls.length;
  await act(async () => { jest.advanceTimersByTime(20001); });
  await settle();
  expect(el("journey-note").textContent).toContain("A new letter");
  await act(async () => { jest.advanceTimersByTime(60000); });
  expect(global.fetch.mock.calls.length).toBe(before + 1);
});

test("the extra numbers cost nothing until they are opened", async () => {
  await show({
    "/progress/student": student(),
    "/progress/chances": { has_evidence: true, recent_games: 10, axes: [
      { key: "safe", label: "Kept your pieces safe", took: 9, chances: 12, recent: { took: 3, chances: 4 } },
      { key: "punished", label: "Punished their mistake", took: 5, chances: 8, recent: null },
      { key: "never", label: "Never came up", took: 0, chances: 0, recent: null },
      { key: "critical", label: "Found it when it mattered", took: 1, chances: 90, recent: null },
    ] },
  });
  expect(global.fetch).toHaveBeenCalledTimes(1);
  const details = el("progress-details");
  details.open = true;
  act(() => { details.dispatchEvent(new Event("toggle")); });
  await settle();
  expect(global.fetch).toHaveBeenCalledTimes(2);
  expect(el("chance-row-safe").textContent).toContain("9 of 12");
  expect(el("chance-row-punished").textContent).not.toContain("last 10 games");
  expect(el("chance-row-never")).toBeNull();
  expect(el("chance-row-critical")).toBeNull();
  expect(container.textContent).toContain("In 3 of your last 20 games.");
});

test.each([
  ["no_games", "progress-empty", "not read any of your games yet"],
  ["reading", "progress-reading", "reading 4 of your games now"],
  ["waiting", "progress-waiting", "not read them yet"],
])("a student at %s gets that answer and nothing else", async (stage, id, words) => {
  await showStudent({ ...EMPTY, stage, games: { imported: 9, read: 0, being_read: 4 } });
  expect(el(id).textContent).toContain(words);
  ["progress-no-objective", "progress-details", "journey-development"].forEach((x) => expect(el(x)).toBeNull());
});

test("no empty state hides something real", async () => {
  await showStudent({ ...EMPTY, stage: "reading", note: student().note, strengths: student().strengths });
  expect(el("progress-reading")).not.toBeNull();
  expect(el("journey-note")).not.toBeNull();
  expect(el("progress-strengths").textContent).toContain("You hit back");
});

test("games read but nothing to work on is said plainly", async () => {
  await showStudent({ ...EMPTY, strengths: student().strengths });
  expect(el("progress-no-objective").textContent).toContain("a few more games first");
  expect(el("progress-strengths")).not.toBeNull();
});

test("the first version of the endpoint still fills the page", async () => {
  await showStudent({
    ...EMPTY, schema_version: "progress_student.v1", note: undefined, player: undefined, situations: undefined, charts: undefined, development: undefined,
    working_on: student().working_on,
    steps: [{ key: "with_help", label: "x", state: "done", text: "You found it 2 times." }, { key: "alone", label: "x", state: "not_yet", text: "Not yet." }],
    change: { status: "counted", headline: "This is what I have seen so far.", detail: "I am still watching it.", fact: "In 7 games it happened 3 times.", game: { href: "/game/g1" } },
    strengths: [{ kind: "moment", text: "You found Nf3.", href: "/game/g2?move=9" }],
  });
  expect(el("progress-working-on").textContent).toContain("Keeping your pieces safe");
  expect(el("journey-kind-with_help").textContent).toContain("2 times");
  expect(el("journey-kind-alone")).toBeNull();
  expect(el("progress-strengths").textContent).toContain("You found Nf3.");
  expect(container.textContent).not.toContain("Too few to say.");
});

test("a good move keeps the move it was, not only the praise", async () => {
  // `headline` is the praise and `text` is what happened. Drawing one or the
  // other meant a good decision was praised without saying which move it was.
  await showStudent({
    ...EMPTY,
    strengths: [{
      id: "strength.left", kind: "moment", kind_text: "A good decision",
      headline: "You put a piece where it could be taken, and it was right",
      text: "After Nxe5, your knight on e5 could be taken by the bishop, and taking it would have cost them.",
      why_it_was_good: null, how_we_use_it: null, examples: [], href: "/game/g2?move=8",
    }],
  });
  const said = el("progress-strengths").textContent;
  expect(said).toContain("You put a piece where it could be taken");
  expect(said).toContain("your knight on e5 could be taken by the bishop");
});

test.each([["http", undefined], ["network", new Error("offline")], ["malformed", {}]])(
  "a %s failure is explicit and can be retried", async (_name, body) => {
    await show({ "/progress/student": body });
    expect(el("progress-load-error").textContent).toContain("Your games and your work are safe.");
    expect(el("progress-empty")).toBeNull();
    global.fetch.mockImplementation(() => Promise.resolve({ ok: true, json: async () => student() }));
    act(() => button("Try again").click());
    await settle();
    expect(el("progress-working-on")).not.toBeNull();
  }
);

// Nine of these in a row read as a list of numbers, not as a coach talking.
test("only the first few situations are shown, the rest wait behind a button", async () => {
  const many = ["winning", "losing", "stronger_opponents", "after_a_mistake", "quiet"].map((key, i) => ({
    key, title: `Card ${i}`, what_i_see: `You won ${i} of 14.`, what_it_may_mean: null,
    part: i, whole: 14, part_label: "won", usual_part: null, usual_whole: null,
    tone: "neutral", example: null,
  }));
  await showStudent({ situations: many });
  const cards = () => container.querySelectorAll('[data-testid^="journey-situation-"]');
  expect(cards()).toHaveLength(3);
  const more = el("journey-situations-more");
  expect(more.textContent).toContain("Show the other 2");
  act(() => more.click());
  expect(cards()).toHaveLength(5);
  // Every card is still on the page, counts and all -- nothing was dropped.
  expect(container.textContent).toContain("You won 4 of 14.");
});
