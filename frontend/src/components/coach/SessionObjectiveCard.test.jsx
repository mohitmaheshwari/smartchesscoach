/**
 * The objective message the student never saw.
 *
 * The backend composed `session_objective` from the moment the pilot shipped;
 * `CoachPlay.jsx` set it into state and nothing read that state, so the
 * student was told nothing about what their coach had decided to watch for.
 * These tests are mostly about what the card must NOT say.
 *
 * Rendered with react-dom directly, matching SessionMomentCard.test.jsx --
 * this project has no @testing-library/react.
 */

import React, { act } from "react";
import { createRoot } from "react-dom/client";

import SessionObjectiveCard, {
  leadSentence,
  objectiveLines,
} from "./SessionObjectiveCard";

async function render(element) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => root.render(element));
  return {
    host,
    unmount: () => act(() => root.unmount()),
    find: (id) => host.querySelector(`[data-testid="${id}"]`),
    text: () => host.textContent || "",
  };
}

const WHAT =
  "One thing today: look for what you can win before anything else. " +
  "I'll mostly stay out of your way.";

const objective = (extra = {}) => ({
  has_objective: true,
  objective_key: "missed_tactic",
  opening_line: WHAT,
  ...extra,
});

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
});

describe("SessionObjectiveCard", () => {
  test("the student is told what the coach is working on", async () => {
    const view = await render(<SessionObjectiveCard objective={objective()} />);
    // The lead sentence, not the whole line: the trailing "I'll mostly stay
    // out of your way" is tone, and keeping it pushed the reason off the
    // bottom of a 390x844 phone. Measured, not guessed -- see the card's
    // `leadSentence` docstring.
    expect(view.find("session-objective-what").textContent).toBe(
      "One thing today: look for what you can win before anything else."
    );
    expect(view.text()).not.toMatch(/stay out of your way/);
    expect(view.text()).toMatch(/Today’s goal/);
    view.unmount();
  });

  test("and why, from what the practice attempts actually showed", async () => {
    const view = await render(
      <SessionObjectiveCard
        objective={objective({
          carry: {
            opening_line:
              "Last time a position like this caught you. Take your time with this one.",
            reason: "last_missed",
          },
        })}
      />
    );
    expect(view.find("session-objective-why").textContent).toMatch(/caught you/);
    view.unmount();
  });

  test("his own words from last time are quoted, not interpreted", async () => {
    const view = await render(
      <SessionObjectiveCard
        objective={objective({
          from_last_session: {
            has_carry: true,
            student_said: "I saw it but it looked bad for me",
          },
        })}
      />
    );
    expect(view.find("session-objective-said").textContent).toMatch(
      /I saw it but it looked bad for me/
    );
    view.unmount();
  });

  test("the coach's tentative reading is never shown to the student", async () => {
    // The reviewer's standing instruction: a tentative behavioural reading is
    // not presented as established fact. It belongs in what the AI reads at
    // the moment itself, where a real position can test it -- not on a card
    // telling him what kind of player he is before he has moved.
    const view = await render(
      <SessionObjectiveCard
        objective={objective({
          from_last_session: {
            has_carry: true,
            student_said: "I thought the knight was defended",
            tentative_reading: "he does not check defenders before capturing",
            alternatives_open: ["he miscounted once"],
            would_settle_it: "give him the same shape again",
          },
        })}
      />
    );
    expect(view.text()).not.toMatch(/does not check defenders/);
    expect(view.text()).not.toMatch(/miscounted once/);
    expect(view.text()).not.toMatch(/same shape again/);
    // but his own words are still there
    expect(view.text()).toMatch(/I thought the knight was defended/);
    view.unmount();
  });

  test("being shown a move is not described as finding it", async () => {
    const view = await render(
      <SessionObjectiveCard
        objective={objective({
          from_last_session: {
            has_carry: true,
            student_moves: ["Kxf1"],
            assisted: true,
          },
        })}
      />
    );
    const said = view.find("session-objective-said").textContent;
    expect(said).toMatch(/played back the move I had already named/);
    expect(said).not.toMatch(/you found/i);
    view.unmount();
  });

  test("a move he found on his own is described as his own", async () => {
    const view = await render(
      <SessionObjectiveCard
        objective={objective({
          from_last_session: {
            has_carry: true,
            student_moves: ["Nxe5", "dxe5"],
            assisted: false,
          },
        })}
      />
    );
    expect(view.find("session-objective-said").textContent).toMatch(
      /showed me this on the board: Nxe5 dxe5/
    );
    view.unmount();
  });

  test("no objective means no card, not an empty one", async () => {
    const view = await render(
      <SessionObjectiveCard
        objective={{
          has_objective: false,
          reason: "objective_not_supported_in_game",
        }}
      />
    );
    expect(view.find("session-objective-card")).toBeNull();
    expect(view.text()).toBe("");
    view.unmount();

    expect(objectiveLines(null)).toBeNull();
    expect(objectiveLines({ has_objective: true, opening_line: "   " })).toBeNull();
  });

  test("nothing answered yet shows the goal and stops", async () => {
    const view = await render(
      <SessionObjectiveCard
        objective={objective({
          carry: { opening_line: "", reason: "no_attempts_yet" },
          from_last_session: { has_carry: false, reason: "nothing_answered_yet" },
        })}
      />
    );
    expect(view.find("session-objective-what")).toBeTruthy();
    expect(view.find("session-objective-why")).toBeNull();
    expect(view.find("session-objective-said")).toBeNull();
    view.unmount();
  });

  test("the card uses the named type scale, never a pixel literal", () => {
    // The ratchet in .githooks/pre-commit counts these; a new surface must not
    // add to the count.
    const fs = require("fs");
    const path = require("path");
    const source = fs.readFileSync(
      path.join(__dirname, "SessionObjectiveCard.jsx"),
      "utf8"
    );
    expect(source).not.toMatch(/text-\[[0-9.]+px\]/);
  });

  test("the lead sentence is the one that carries the point", () => {
    expect(leadSentence("Goal here. Tone after.")).toBe("Goal here.");
    expect(leadSentence("No full stop")).toBe("No full stop");
    expect(leadSentence("")).toBe("");
    expect(leadSentence(null)).toBe("");
    // A decimal or an abbreviation must not split the sentence early.
    expect(leadSentence("You are 1.5 pawns up. Keep going.")).toBe(
      "You are 1.5 pawns up."
    );
  });
});
