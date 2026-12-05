/**
 * /admin/behaviour-detectors renders the real payload shape.
 *
 * The fixture below is a verbatim slice of what
 * GET /api/admin/behaviour/detectors returned on 2026-12-05 -- a built row
 * that separates players, a row blocked on a missing chess judgement, and a
 * row that is not buildable at all. If the endpoint's field names move, this
 * test fails rather than the page rendering blanks at Mohit.
 */
import { createRoot } from "react-dom/client";
import { act } from "react";
import AdminBehaviourDetectors from "@/pages/AdminBehaviourDetectors";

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
  method: "phi = (variance of per-player rates) / (binomial variance at their n).",
  caveats: ["Nothing holds time control fixed ACROSS players. UNTESTED."],
  calibration: { players: 64, game_cap: 400 },
  decomposition: {
    behaviour_effect_sd_pp: 14.859377503074104,
    player_effect_sd_pp: 2.1253367607368228,
    independent_signals: 8,
  },
  totals: {
    rows: 56, built: 29, not_built: 27,
    separates_players: 21, independent_signals: 8, impossible: 2,
  },
  categories: [
    "Confidence and opponent-dependent behavior",
    "Impulsiveness and patience",
    "Pressure handling and resilience",
  ],
  rows: [
    {
      id: "CG-02-11",
      name: "Unnecessary forcing moves",
      sentence: "When he plays a forcing move and the best move was not forcing, he errs more often.",
      category: "Impulsiveness and patience",
      status: "READY",
      status_plain: "Built. Runs on real games today.",
      built: true, blocker: null, confound: null,
      slice: "forcing_when_best_was_not",
      baseline: "quiet_when_best_was_quiet",
      metric: "avoidable_error_rate",
      measured: {
        players: 35, mean_pct: 32.79259224931066,
        spread_sd_pp: 5.031896383764902, noise_sd_pp: 2.1366310807121662,
        phi: 5.546311992292432, admitted: true, why_not: null,
        bands: { beginner_high: { rate_pct: 31.12017331464254, players: 13, chances: 7847 } },
      },
      separates_players: true, trait_beyond_accuracy: true,
      cluster: { id: 1, size: 11, members: ["CG-02-11"] },
    },
    {
      id: "CG-01-02",
      name: "Underconfidence",
      sentence: "He forgoes sound active options.",
      category: "Confidence and opponent-dependent behavior",
      status: "PRIMITIVE",
      status_plain: "Not built. Needs one chess judgement we do not compute.",
      built: false,
      blocker: "move_activity_class: nothing stored says whether a move is active or passive.",
      confound: null, slice: null, baseline: null, metric: null,
      measured: null, separates_players: false,
      trait_beyond_accuracy: false, cluster: null,
    },
    {
      id: "CG-03-09",
      name: "Must-win performance",
      sentence: "He plays worse when the game must be won.",
      category: "Pressure handling and resilience",
      status: "DATA",
      status_plain: "Not built, and not buildable: the data was never captured.",
      built: false,
      blocker: "event standings and stated goals are not captured.",
      confound: null, slice: null, baseline: null, metric: null,
      measured: null, separates_players: false,
      trait_beyond_accuracy: false, cluster: null,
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
const clickText = async (label) => {
  const btn = Array.from(container.querySelectorAll("button"))
    .find((b) => b.textContent.trim() === label);
  await act(async () => btn.click());
};

test("shows the build counts and every row's name", async () => {
  await act(async () => root.render(<AdminBehaviourDetectors />));
  expect(container.querySelector('[data-testid="admin-behaviour-detectors"]')).toBeTruthy();
  expect(text()).toContain("Behaviour detectors");
  expect(text()).toContain("29");                      // built
  expect(text()).toContain("Underconfidence");
  expect(text()).toContain("Unnecessary forcing moves");
  expect(text()).toContain("Must-win performance");
});

test("a built row is marked built and a blocked row is not", async () => {
  await act(async () => root.render(<AdminBehaviourDetectors />));
  const cards = Array.from(container.querySelectorAll("button"));
  const built = cards.find((b) => b.textContent.includes("Unnecessary forcing moves"));
  const blocked = cards.find((b) => b.textContent.includes("Underconfidence"));
  expect(built.textContent).toContain("built");
  expect(built.textContent).toContain("tells players apart");
  expect(blocked.textContent).toContain("not built");
  expect(blocked.textContent).not.toContain("tells players apart");
});

test("opening a blocked row names what it is waiting on", async () => {
  await act(async () => root.render(<AdminBehaviourDetectors />));
  const blocked = Array.from(container.querySelectorAll("button"))
    .find((b) => b.textContent.includes("Underconfidence"));
  await act(async () => blocked.click());
  expect(text()).toContain("move_activity_class");
  expect(text()).toContain("Needs one chess judgement we do not compute");
});

test("the Not built filter hides the built rows", async () => {
  await act(async () => root.render(<AdminBehaviourDetectors />));
  await clickText("Not built");
  expect(text()).toContain("Underconfidence");
  expect(text()).not.toContain("Unnecessary forcing moves");
});

test("the measurement date and its caveats are always on the page", async () => {
  await act(async () => root.render(<AdminBehaviourDetectors />));
  expect(text()).toContain("2026-12-05");
  expect(text()).toContain("64");
  expect(text()).toContain("UNTESTED");
});
