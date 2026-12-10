import { act } from "react";
import { createRoot } from "react-dom/client";
import CanonicalReviewFocus from "./CanonicalReviewFocus";


describe("CanonicalReviewFocus", () => {
  let container;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  test("leads with the instruction and opens verified matching moves", () => {
    const onMoveSelect = jest.fn();
    const context = {
      primary_focus: {
        label: "Keeping your pieces safe",
        instruction_text: "Before every move, ask: can this piece be taken?",
      },
      surface_context: {
        focus_evidence_state: "observed",
        message: "Your current check showed up in this game.",
        primary_matches: [
          { move_number: 12, move_san: "Qd5", severity: "blunder" },
          { move_number: 19, move_san: "Ra2", severity: "mistake" },
        ],
      },
    };

    act(() => root.render(
      <CanonicalReviewFocus context={context} onMoveSelect={onMoveSelect} />
    ));

    expect(container.textContent).toContain("Your focus in this game");
    expect(container.textContent).toContain("Before every move, ask: can this piece be taken?");
    expect(container.querySelectorAll("[data-testid='canonical-review-move']")).toHaveLength(2);

    act(() => {
      container.querySelector("[data-testid='canonical-review-move']").dispatchEvent(
        new MouseEvent("click", { bubbles: true })
      );
    });
    expect(onMoveSelect).toHaveBeenCalledWith(12);
  });

  test("says nothing about a game it knows nothing about", () => {
    const context = {
      primary_focus: {
        label: "Keeping your pieces safe",
        instruction_text: "Before every move, ask: can this piece be taken?",
      },
      surface_context: {
        focus_evidence_state: "not_observed",
        message: null,
        primary_matches: [],
        handled_matches: [],
      },
    };

    act(() => root.render(<CanonicalReviewFocus context={context} />));

    expect(container.textContent).toBe(
      "Your focusBefore every move, ask: can this piece be taken?"
    );
  });

  test("shows the student's own good move and opens it", () => {
    const onMoveSelect = jest.fn();
    act(() => root.render(
      <CanonicalReviewFocus
        onMoveSelect={onMoveSelect}
        context={{
          primary_focus: { instruction_text: "Look at every check." },
          surface_context: {
            focus_evidence_state: "handled",
            message: "You found checkmate with Qf2#. That is what you are working on.",
            primary_matches: [],
            handled_matches: [{ move_number: 13, move_san: "Qf2#" }],
          },
        }}
      />
    ));

    expect(container.textContent).toContain("Your focus in this game");
    expect(container.textContent).toContain("You found checkmate with Qf2#.");
    act(() => {
      container.querySelector("[data-testid='canonical-review-move']").dispatchEvent(
        new MouseEvent("click", { bubbles: true })
      );
    });
    expect(onMoveSelect).toHaveBeenCalledWith(13);
  });

  test("shows nothing to a student with no focus yet", () => {
    act(() => root.render(
      <CanonicalReviewFocus
        context={{
          primary_focus: null,
          surface_context: {
            focus_evidence_state: "unavailable",
            message: "I need a verified focus before comparing this game against it.",
            primary_matches: [],
          },
        }}
      />
    ));

    expect(container.textContent).toBe("");
  });
});

