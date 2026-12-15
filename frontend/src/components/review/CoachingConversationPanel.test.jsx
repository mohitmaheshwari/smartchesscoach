import React, { act } from "react";
import { createRoot } from "react-dom/client";

import CoachingConversationPanel from "./CoachingConversationPanel";

describe("when the coach has nothing to show", () => {
  let host;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    host = document.createElement("div");
    root = createRoot(host);
  });
  afterEach(() => act(() => root.unmount()));

  const show = (turn, more = {}) => {
    const cc = { busy: false, follow: null, error: "", text: "", retry: jest.fn(), ...more,
      turn: { moveNumber: 13, act: { kind: "silent" }, silent: true, ...turn } };
    act(() => root.render(<CoachingConversationPanel cc={cc} moveNumber={13} />));
    return cc;
  };

  test("a coach that failed never judges the move, and he can try again", () => {
    const cc = show({ failed: true, engineSaysFine: true });
    expect(host.textContent).toContain("couldn't read this move just now");
    expect(host.textContent).not.toMatch(/fine/i);
    act(() => host.querySelector('[data-testid="coaching-conversation-retry"]').click());
    expect(cc.retry).toHaveBeenCalledTimes(1);
  });

  test("a coach that chose to be quiet calls the move fine only when the engine did", () => {
    show({ engineSaysFine: false });
    expect(host.textContent).not.toMatch(/fine/i);
    expect(host.textContent).not.toMatch(/nothing to add/i);   // the card speaks; the coach stays quiet
    expect(host.querySelector("button")).toBeNull();
    show({ engineSaysFine: true });
    expect(host.textContent).toContain("This move was fine");
  });
});
