/**
 * A clock focus must never render the puzzle surface.
 *
 * /training/pattern/time_collapse showed "No puzzles for Calculate the Reply
 * yet", an empty board and "Nothing to solve here right now", while Progress
 * called time discipline the player's number one focus. The focus was correct
 * -- 144 of 783 games lost on the clock -- but puzzles cannot train clock use,
 * so there was nothing to show. Reported live 2026-09-09.
 *
 * See docs/time_management_practice_scope.md.
 */
import { act } from "react";
import { createRoot } from "react-dom/client";

const mockNavigate = jest.fn();
let mockPattern = "time_collapse";

jest.mock("react-router-dom", () => ({
  useNavigate: () => mockNavigate,
  useSearchParams: () => [new URLSearchParams(""), jest.fn()],
  useParams: () => ({ pattern: mockPattern }),
  Link: ({ children }) => children,
}), { virtual: true });

jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });
jest.mock("framer-motion", () => ({
  motion: new Proxy({}, { get: () => ({ children }) => children }),
}), { virtual: true });
jest.mock("@/components/LichessBoard", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/components/training/PICPieceSafetyLesson", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/components/training/CanonicalTrainingAssignment", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/components/training/DifficultySelector", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/components/training/PersonalizedLessonWorkspace", () => ({
  __esModule: true, default: () => null,
}), { virtual: true });
jest.mock("@/hooks/useMoveCaption", () => ({
  __esModule: true, default: () => ({}),
}), { virtual: true });

const PrescribedTraining = require("./PrescribedTraining").default;

let container;
let root;

const profile = {
  eligible: true,
  games_with_clock_data: 55,
  timeout_losses: 14,
  timeout_loss_rate_pct: 25.5,
  sample: "timeout_losses",
  sample_size: 14,
  pct_clock_by_move_10: 42.8,
  pct_clock_by_move_20: 76.7,
  avg_longest_think_seconds: 67,
  worst_think_seconds: 141,
  long_thinks_per_game: 0.8,
  longest_think_phase: { moves_1_10: 3, moves_11_20: 6, moves_21_30: 4, moves_31_plus: 1 },
  burn_moments: [{ game_id: "g1", move_number: 7, seconds: 141, lost_on_time: true }],
  words: {
    summary: "Some of your recent games ended with your clock running out. What follows comes from the games you lost on time, so it is your own clock, not an average player's.",
    pace: "By the middle of the game, most of the time you use is already gone.",
    long_thinks: "In many of your games, a move takes you a long time.",
    long_thinks_note: "You are not slow. A few decisions per game run long.",
    longest: "Your longest think took a long time.",
    moments: [{ where: "In the opening", length: "a long time", lost_on_time: true, href: "/game/g1?move=7" }],
  },
};

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  window.posthog = { capture: jest.fn() };
  global.fetch = jest.fn(() =>
    Promise.resolve({ ok: true, json: () => Promise.resolve(profile) })
  );
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete window.posthog;
  delete global.fetch;
  mockPattern = "time_collapse";
});

const render = async () => {
  act(() => root.render(<PrescribedTraining user={{ id: "u1" }} />));
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
};

// Digits and number words ("one or two", "three"): no numbers in student text.
const NUMBER = /\d|\b(one|two|three|four|five|six|seven|eight|nine|ten|twice|dozen)\b/i;

test("a clock focus shows the time profile, not a puzzle board", async () => {
  await render();
  expect(container.querySelector('[data-testid="time-profile-panel"]')).not.toBeNull();
  expect(container.textContent).not.toContain("No puzzle available");
  expect(container.textContent).not.toContain("Calculate the Reply");
  expect(container.textContent).not.toContain("Nothing to solve here right now");
});

test("it shows the server's words and no number at all", async () => {
  await render();
  const panel = container.querySelector('[data-testid="time-profile-panel"]');
  expect(panel.textContent).toContain(profile.words.summary);
  expect(panel.textContent).toContain(profile.words.pace);
  expect(panel.textContent).toContain(profile.words.long_thinks);
  expect(panel.textContent).toContain(profile.words.longest);
  expect(panel.textContent).toContain("In the opening");
  // The numbers are still in the reply; none of them reaches the student.
  expect(panel.textContent).not.toMatch(NUMBER);
});

test("a moment opens the game at that exact move", async () => {
  await render();
  const row = container.querySelector('[data-testid="time-profile-moment"]');
  act(() => row.click());
  expect(mockNavigate).toHaveBeenCalledWith("/game/g1?move=7");
});

test("it stays silent when there is not enough clock data", async () => {
  global.fetch = jest.fn(() =>
    Promise.resolve({
      ok: true,
      json: () => Promise.resolve({
        eligible: false, reason: "not_enough_clock_data",
        games_with_clock_data: 2, games_needed: 5,
      }),
    })
  );
  await render();
  expect(container.textContent).toContain("a few more games with a clock");
  expect(container.querySelector('[data-testid="time-profile-panel"]').textContent).not.toMatch(NUMBER);
});

test("a board pattern still uses the puzzle surface", async () => {
  mockPattern = "piece_safety";
  global.fetch = jest.fn(() =>
    Promise.resolve({ ok: true, json: () => Promise.resolve({ puzzles: [], pool_thin: true }) })
  );
  await render();
  expect(container.querySelector('[data-testid="time-profile-panel"]')).toBeNull();
});

/**
 * The same bug, through the other door.
 *
 * /training carries no pattern, so `weakness` is the literal string "current"
 * and CLOCK_FOCUSES never matched it. A time-management player landed on the
 * puzzle surface and read "Let's Practise Tactical Training" over "No puzzles
 * for Tactical Training yet" and an empty board -- the exact dead end this file
 * was written to stop, reached by a route the guard did not cover. Reported
 * live 2026-09-28, the day after time_management became a plannable focus.
 *
 * The guard must test the focus the player HAS, not the word in the URL.
 */
test("a clock focus reached via /training with no pattern is still guarded", async () => {
  mockPattern = undefined;               // /training, no :pattern segment
  global.fetch = jest.fn((url) =>
    Promise.resolve({
      ok: true,
      json: () =>
        Promise.resolve(
          String(url).includes("/coach/active-focus")
            ? { topic_key: "time_management" }   // what the server says
            : profile
        ),
    })
  );

  await render();

  expect(container.querySelector('[data-testid="time-profile-panel"]')).not.toBeNull();
  expect(container.textContent).not.toContain("Tactical Training");
  expect(container.textContent).not.toContain("Nothing to solve here right now");
});

test("a board focus reached the same way is NOT swallowed by the guard", async () => {
  /** The guard must catch only clock focuses. If it swallowed every visit to
   *  /training, every player would be shown their clock instead of puzzles. */
  mockPattern = undefined;
  global.fetch = jest.fn((url) => {
    const target = String(url);
    let body = profile;
    if (target.includes("/coach/active-focus")) {
      body = { topic_key: "piece_safety" };
    } else if (target.includes("/training/")) {
      // The puzzle surface needs a training payload; the clock profile has no
      // `puzzles` array and the component reads its length.
      body = { puzzles: [], coaching_intro: { lesson: "Piece safety" } };
    }
    return Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
  });

  await render();

  expect(container.querySelector('[data-testid="time-profile-panel"]')).toBeNull();
});

test("the clock page is where the clock is practised: it opens clock practice", async () => {
  await render();
  const panel = container.querySelector('[data-testid="time-profile-panel"]');
  expect(panel.textContent).toContain("Here you practise your clock");
  expect(panel.textContent).not.toContain("nothing to solve here");
  await act(async () => {
    container.querySelector('[data-testid="clock-practice-start"]').click();
  });
  expect(mockNavigate).toHaveBeenCalledWith("/play-with-coach?mode=practice&clock=1");
});
