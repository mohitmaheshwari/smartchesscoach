/**
 * The in-game coaching moment.
 *
 * The thing worth guarding here is the one that went wrong in Game Review: the
 * card must render the way of answering that the COACH chose for this position,
 * and nothing else. A card that always draws option buttons makes every moment
 * a questionnaire however good the backend is, and that is a frontend bug that
 * no backend test can see -- which is exactly how it shipped the first time.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import SessionMomentCard from "./SessionMomentCard";

async function render(element) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => root.render(element));
  return {
    host,
    unmount: () => act(() => root.unmount()),
    find: (id) => host.querySelector(`[data-testid="${id}"]`),
    rerender: async (next) => act(async () => root.render(next)),
  };
}

const ASK_TEXT = "There was something to win here. What were you looking at?";

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
});

describe("SessionMomentCard", () => {
  test("a text question gives him a box to type in, and NO option buttons", async () => {
    const view = await render(
      <SessionMomentCard
        moment={{ action: "ask", text: ASK_TEXT, input_mode: "text" }}
      />
    );
    expect(view.find("session-moment-text").textContent).toBe(ASK_TEXT);
    expect(view.find("session-moment-input")).toBeTruthy();
    expect(view.find("session-moment-options")).toBeNull();
    view.unmount();
  });

  test("options are the coach's own strings for this position", async () => {
    const onAnswer = jest.fn();
    const view = await render(
      <SessionMomentCard
        moment={{
          action: "ask",
          text: ASK_TEXT,
          input_mode: "options",
          options: ["I was worried about Qh4", "I never looked at e4"],
        }}
        onAnswer={onAnswer}
      />
    );
    // not a fixed vocabulary: whatever the coach wrote is what he sees
    expect(view.find("session-moment-option-0").textContent).toBe(
      "I was worried about Qh4"
    );
    expect(view.find("session-moment-input")).toBeNull();
    await act(async () => {
      view.find("session-moment-option-1").click();
    });
    expect(onAnswer).toHaveBeenCalledWith({ option: "I never looked at e4" });
    view.unmount();
  });

  test("his own words are sent as text, not as a code", async () => {
    const onAnswer = jest.fn();
    const view = await render(
      <SessionMomentCard
        moment={{ action: "ask", text: ASK_TEXT, input_mode: "text" }}
        onAnswer={onAnswer}
      />
    );
    const box = view.find("session-moment-input");
    // React tracks the value itself, so a direct assignment is invisible to
    // onChange. Go through the native setter the way a real keystroke does.
    const setValue = Object.getOwnPropertyDescriptor(
      window.HTMLTextAreaElement.prototype, "value").set;
    await act(async () => {
      setValue.call(box, "I saw Nxe4 but thought Qh4 would hurt me");
      box.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => {
      view.find("session-moment-text-form").dispatchEvent(
        new Event("submit", { bubbles: true, cancelable: true })
      );
    });
    expect(onAnswer).toHaveBeenCalledWith({
      text: "I saw Nxe4 but thought Qh4 would hurt me",
    });
    view.unmount();
  });

  test("a board question hands him the board, and typing stays available", async () => {
    const onAnswer = jest.fn();
    const view = await render(
      <SessionMomentCard
        moment={{ action: "ask", text: "Play me the line you saw.",
                  input_mode: "board" }}
        line={{ startFen: "x", fen: "y", moves: ["Kxf1", "Rxf3"] }}
        onAnswer={onAnswer}
      />
    );
    expect(view.find("session-moment-line").textContent).toBe("Kxf1  Rxf3");
    // he may still prefer to say it in words
    expect(view.find("session-moment-input")).toBeTruthy();
    await act(async () => view.find("session-moment-send-line").click());
    expect(onAnswer).toHaveBeenCalledWith({ moves: ["Kxf1", "Rxf3"] });
    view.unmount();
  });

  test("an empty line cannot be sent as an answer", async () => {
    const view = await render(
      <SessionMomentCard
        moment={{ action: "ask", text: "Play me the line you saw.",
                  input_mode: "board" }}
        line={{ startFen: "x", fen: "x", moves: [] }}
      />
    );
    expect(view.find("session-moment-send-line").disabled).toBe(true);
    expect(view.find("session-moment-undo").disabled).toBe(true);
    view.unmount();
  });

  test("when the coach asked nothing there is nothing to answer", async () => {
    const view = await render(
      <SessionMomentCard
        moment={{ action: "explain", text: "Nxe4 was free there.",
                  input_mode: "none" }}
      />
    );
    expect(view.find("session-moment-input")).toBeNull();
    expect(view.find("session-moment-options")).toBeNull();
    expect(view.find("session-moment-continue")).toBeTruthy();
    view.unmount();
  });

  test("not answering is always available and costs him nothing", async () => {
    const onAnswer = jest.fn();
    const view = await render(
      <SessionMomentCard
        moment={{ action: "ask", text: ASK_TEXT, input_mode: "text" }}
        onAnswer={onAnswer}
      />
    );
    await act(async () => view.find("session-moment-skip").click());
    expect(onAnswer).toHaveBeenCalledWith({ skipped: true });
    view.unmount();
  });

  test("the coach's reply replaces the question, with his answer kept above it", async () => {
    const view = await render(
      <SessionMomentCard
        moment={{
          action: "ask",
          text: ASK_TEXT,
          input_mode: "text",
          answered: true,
          answeredWith: { text: "I saw it but it looked bad" },
          followUp: "Then the work is in the line, not the looking.",
        }}
      />
    );
    expect(view.find("session-moment-reply").textContent).toContain(
      "the work is in the line"
    );
    expect(view.find("session-moment-answered").textContent).toContain(
      "I saw it but it looked bad"
    );
    // the question must not still be soliciting an answer
    expect(view.find("session-moment-input")).toBeNull();
    view.unmount();
  });

  test("a line he played is echoed back as his answer", async () => {
    const view = await render(
      <SessionMomentCard
        moment={{
          action: "ask",
          text: "Play me the line you saw.",
          input_mode: "board",
          answered: true,
          answeredWith: { moves: ["Kxf1", "Kd6"] },
          followUp: "Kxf1 takes the rook.",
        }}
      />
    );
    expect(view.find("session-moment-said-line").textContent).toContain(
      "Kxf1  Kd6"
    );
    view.unmount();
  });

  test("nothing renders when the coach stayed quiet", async () => {
    const view = await render(<SessionMomentCard moment={null} />);
    expect(view.find("session-moment-card")).toBeNull();
    view.unmount();
  });
});
