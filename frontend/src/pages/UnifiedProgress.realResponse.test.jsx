import fs from "fs";
import path from "path";
import { act } from "react";
import { createRoot } from "react-dom/client";
import UnifiedProgress from "./UnifiedProgress";

/*
 * The page against what the server really sends. The three files come from the
 * real code (services/progress_student.build) run on the made-up student in
 * backend/tests/journey_student.py; only the coach's letter is a stand-in.
 */
jest.mock("react-router-dom", () => ({
  Link: ({ to, children, ...rest }) => <a href={to} {...rest}>{children}</a>,
  useNavigate: () => jest.fn(),
}), { virtual: true });
jest.mock("@/components/LichessBoard", () => (p) => <div data-testid="board" data-fen={p.fen} />);
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>);
jest.mock("@/App", () => ({ API: "https://api.test/api" }));
jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: { PROGRESS_VIEWED: "progress_viewed" }, trackCurriculum: jest.fn() }));

const sent = (name) => JSON.parse(fs.readFileSync(
  path.join(__dirname, "../components/chessjourney/__fixtures__", `${name}.json`), "utf8"));

let host;
let root;
const show = async (name) => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const body = sent(name);
  global.fetch = jest.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(body) }));
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => { root.render(<UnifiedProgress user={{ user_id: "u1" }} />); });
  return body;
};
afterEach(() => { act(() => root.unmount()); host.remove(); });

const text = () => host.textContent;
const has = (id) => host.querySelector(`[data-testid="${id}"]`);
const insights = (body) => body.player.dimensions.flatMap((d) => d.insights);

test("everything a well-known student is sent is on the page", async () => {
  const body = await show("plenty");
  [body.note.title, ...body.note.paragraphs].forEach((p) => expect(text()).toContain(p));
  body.player.dimensions.forEach((d) => expect(text()).toContain(d.title));
  insights(body).forEach((i) => expect(text()).toContain(i.headline));
  body.situations.forEach((s) => expect(text()).toContain(s.what_i_see));
  body.strengths.forEach((s) => expect(text()).toContain(s.headline || s.text));
  body.charts.forEach((c) => expect(has(`journey-chart-${c.key}`)).toBeTruthy());
  expect(has("journey-objective-piece_safety")).toBeTruthy();
  expect(host.querySelectorAll('[data-testid="board"]').length).toBeGreaterThan(1);
});

test("every insight opens and says the whole of itself", async () => {
  const body = await show("plenty");
  for (const i of insights(body)) {
    const row = has(`journey-insight-${i.id}`);
    if (row.getAttribute("aria-expanded") !== "true") await act(async () => { row.click(); });
    [i.what_i_see, i.what_it_may_mean, i.other_reading, i.ask?.question, i.sure_text, i.next?.text]
      .filter(Boolean).forEach((words) => expect(text()).toContain(words));
  }
});

test("what the How You Play card said is under How you like to play", async () => {
  const body = await show("plenty");
  const likes = body.player.dimensions.find((d) => d.key === "preferences");
  const style = likes.insights.find((i) => i.id === "preferences.style");
  await act(async () => { has("journey-insight-preferences.style").click(); });
  expect(likes.title).toBe("How you like to play");
  expect(text()).toContain(style.what_i_see);
});

test("one name and one thing to work on, and no measuring voice", async () => {
  const body = await show("plenty");
  expect(body.working_on.title).toBe(body.development.objectives[0].title);
  expect(has("progress-working-on").textContent).toContain(body.working_on.title);
  expect(text()).not.toMatch(/%|undefined|null|NaN|\[object|counted|call it yet|only (the )?last one counts/i);
});

test("a game still being read is a small line, and the letter stays", async () => {
  const body = await show("reading");
  expect(has("progress-reading-more").textContent).toContain("still reading one of your games");
  expect(text()).toContain(body.note.paragraphs[0]);
});

test("two games: a short letter, no claims, and nothing said twice", async () => {
  const body = await show("little");
  expect(text()).toContain(body.note.paragraphs[0]);
  expect(has("journey-player")).toBeNull();
  expect(has("journey-situations")).toBeNull();
  expect(has("journey-development")).toBeNull();
  expect(has("progress-no-objective").textContent).toContain(body.working_on.message);
});
