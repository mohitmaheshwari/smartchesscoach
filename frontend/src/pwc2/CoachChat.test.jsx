import React, { act } from "react";
import { createRoot } from "react-dom/client";
import CoachChat from "./CoachChat";

jest.mock("@/App", () => ({ API: "http://test.local/api" }), { virtual: true });
jest.mock("@/components/ui/button", () => ({ Button: ({ children, size, ...p }) => <button {...p}>{children}</button> }), { virtual: true });
jest.mock("@/components/ui/textarea", () => {
  const { forwardRef } = require("react");
  return { Textarea: forwardRef((p, ref) => <textarea ref={ref} {...p} />) };
}, { virtual: true });
jest.mock("@/components/shared/FlagMoveDialog", () => ({ InlineFlag: () => null }), { virtual: true });

describe("the one-tap question beside a game", () => {
  let container, root;
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.body.appendChild(document.createElement("div"));
    root = createRoot(container);
    global.fetch = jest.fn(async () => ({ ok: true, json: async () => ({ response: "Guard your pawn." }) }));
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); });

  const tap = async (props) => {
    const onOpenChange = jest.fn();
    act(() => root.render(
      <CoachChat sessionId="s" docked open={false} fen="F" onOpenChange={onOpenChange} {...props} />,
    ));
    await act(async () => { container.querySelector('[data-testid="coach-chat-starter"]').click(); });
    return onOpenChange;
  };

  test("is answered in the coach's own words, and the conversation stays shut", async () => {
    const onSpeak = jest.fn();
    expect(await tap({ onSpeak })).not.toHaveBeenCalled();
    expect(onSpeak.mock.calls).toEqual([
      [{ fen: "F", loading: true }], [{ fen: "F", answer: "Guard your pawn." }],
    ]);
  });

  test("after the game it opens the conversation", async () => {
    const onSpeak = jest.fn();
    expect(await tap({ onSpeak, gameOver: true })).toHaveBeenCalledWith(true);
    expect(onSpeak).not.toHaveBeenCalled();
  });
});
