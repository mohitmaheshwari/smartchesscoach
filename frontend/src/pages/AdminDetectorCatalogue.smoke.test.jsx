/**
 * /admin/detectors renders the real payload shape for all 523 rows.
 *
 * The fixture is a verbatim slice of what GET /api/admin/detectors returned
 * on 2026-12-05: a row that may speak, a row blocked on a missing chess
 * judgement, a built row that is muted, and a row from a family with nothing
 * built. If a field name moves, this fails instead of the page rendering
 * blanks at Mohit.
 */
import { createRoot } from "react-dom/client";
import { act } from "react";
import AdminDetectorCatalogue from "@/pages/AdminDetectorCatalogue";

jest.mock("@/App", () => ({ API: "http://test/api" }));
// react-router-dom 7 is ESM-only, so jest cannot resolve it for a mock
// factory; `virtual` satisfies the page's import without touching the real
// package. The page only uses <Link> for the Admin back-link.
jest.mock(
  "react-router-dom",
  () => ({ Link: ({ children, ...p }) => <a {...p}>{children}</a> }),
  { virtual: true }
);

const PAYLOAD = {
  measured_on: "2026-12-05",
  caveats: ["Nothing holds time control fixed ACROSS players. UNTESTED."],
  calibration: { players: 64, game_cap: 400 },
  decomposition: { independent_signals: 8 },
  totals: {
    rows: 523, built: 222, not_built: 301,
    can_speak: 12, built_but_mute: 210,
    by_scope: { move: 138, player: 59, composite: 25 },
    behaviour_rows: 56, separates_players: 21, independent_signals: 8,
  },
  families: [
    { family: "CG-01", category: "Confidence and opponent-dependent behavior", rows: 12, built: 6, can_speak: 0 },
    { family: "CG-09", category: "Checkmate patterns", rows: 31, built: 24, can_speak: 7 },
    { family: "CG-10", category: "Openings", rows: 24, built: 0, can_speak: 0 },
  ],
  rows: [
    {
      id: "CG-01-02", family: "CG-01",
      category: "Confidence and opponent-dependent behavior",
      name: "Underconfidence", registry_name: null,
      fires_when: "Repeatedly forgoes sound active options in favor of inferior defensive choices.",
      must_not_fire: "Sound caution, objectively dangerous positions.",
      built: false, scope: null, quality_id: null,
      grade: null, grade_plain: null, can_speak: false,
      sentence: "Against stronger opponents he picks a passive move over a safe active one.",
      status: "PRIMITIVE",
      status_plain: "Not built. Needs one chess judgement we do not compute.",
      blocker: "move_activity_class: nothing stored says whether a move is active or passive.",
      confound: null, measured: null, separates_players: false, cluster: null,
    },
    {
      id: "CG-02-11", family: "CG-02", category: "Impulsiveness and patience",
      name: "Unnecessary forcing moves", registry_name: "Unnecessary forcing moves",
      fires_when: "A check, capture or direct threat is materially inferior to a sound quiet move.",
      must_not_fire: "Equivalent forcing choices, forced defense.",
      built: true, scope: "player", quality_id: "behaviour:cg_02_11",
      grade: "shadow",
      grade_plain: "Runs, but nothing it says ever reaches a player.",
      can_speak: false,
      sentence: "When he forces and the best move was quiet, he errs more often.",
      status: "READY", status_plain: "Built. Runs on real games today.",
      blocker: null, confound: null,
      measured: {
        players: 35, mean_pct: 32.79, spread_sd_pp: 5.03,
        noise_sd_pp: 2.13, phi: 5.54, admitted: true, why_not: null,
        bands: { beginner_high: { rate_pct: 31.12, players: 13, chances: 7847 } },
      },
      separates_players: true,
      cluster: { id: 1, size: 11, members: ["CG-02-11"] },
    },
    {
      id: "CG-09-01", family: "CG-09", category: "Checkmate patterns",
      name: "Mate in one", registry_name: "Mate in one",
      fires_when: "A legal move immediately checkmates.",
      must_not_fire: "Check without mate, illegal move, stalemate.",
      built: true, scope: "move", quality_id: "shape:mate_in_one",
      grade: "caption",
      grade_plain: "Allowed to write a line on a game review.",
      can_speak: true,
      sentence: null, status: null, status_plain: null,
      blocker: null, confound: null, measured: null,
      separates_players: false, cluster: null,
    },
    {
      id: "CG-10-01", family: "CG-10", category: "Openings",
      name: "Opening repertoire breadth", registry_name: null,
      fires_when: "Plays a narrow set of first moves across many games.",
      must_not_fire: "A deliberate specialist repertoire.",
      built: false, scope: null, quality_id: null,
      grade: null, grade_plain: null, can_speak: false,
      sentence: null, status: null, status_plain: null,
      blocker: null, confound: null, measured: null,
      separates_players: false, cluster: null,
    },
  ],
};

let container, root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  global.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200, json: async () => PAYLOAD,
  });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete global.fetch;
});

const text = () => container.textContent;
const render = async () => act(async () => root.render(<AdminDetectorCatalogue />));
const clickText = async (label) => {
  const btn = Array.from(container.querySelectorAll("button"))
    .find((b) => b.textContent.trim() === label);
  await act(async () => btn.click());
};
const card = (name) =>
  Array.from(container.querySelectorAll("button"))
    .find((b) => b.textContent.includes(name));

test("leads with the three numbers that matter: 523, 222 built, 12 that may speak", async () => {
  await render();
  expect(container.querySelector('[data-testid="admin-detector-catalogue"]')).toBeTruthy();
  expect(text()).toContain("523");
  expect(text()).toContain("222");
  expect(text()).toContain("12");
  expect(text()).toContain("210");          // built but muted
});

test("the family table shows a family with nothing built", async () => {
  await render();
  expect(text()).toContain("CG-10");
  expect(text()).toContain("Openings");
  expect(text()).toContain("Checkmate patterns");
});

test("built-and-muted is marked differently from can-speak", async () => {
  await render();
  expect(card("Mate in one").textContent).toContain("can speak");
  const forcing = card("Unnecessary forcing moves");
  expect(forcing.textContent).toContain("built");
  expect(forcing.textContent).toContain("muted");
  expect(forcing.textContent).toContain("tells players apart");
});

test("opening a blocked row names what it is waiting on", async () => {
  await render();
  await act(async () => card("Underconfidence").click());
  expect(text()).toContain("move_activity_class");
  expect(text()).toContain("Needs one chess judgement we do not compute");
});

test("opening a muted row says nobody ever hears it", async () => {
  await render();
  await act(async () => card("Unnecessary forcing moves").click());
  expect(text()).toContain("nothing it says ever reaches a player");
  expect(text()).toContain("Must NOT fire on");
});

test("the Can speak filter leaves only the rows that may speak", async () => {
  await render();
  await clickText("Can speak to a player");
  expect(text()).toContain("Mate in one");
  expect(text()).not.toContain("Underconfidence");
  expect(text()).not.toContain("Unnecessary forcing moves");
});

test("the About the player filter keeps only the behaviour families", async () => {
  await render();
  await clickText("About the player");
  expect(text()).toContain("Underconfidence");
  expect(text()).toContain("Unnecessary forcing moves");
  expect(text()).not.toContain("Mate in one");
});

test("the measurement date and its caveats are always on the page", async () => {
  await render();
  expect(text()).toContain("2026-12-05");
  expect(text()).toContain("64");
  expect(text()).toContain("UNTESTED");
});
