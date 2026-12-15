import React, { act } from "react";
import { createRoot } from "react-dom/client";
import Pwc2Chat from "./CoachChat";
import OldChat from "@/components/coach-play/CoachChat";

jest.mock("@/App", () => ({ API: "http://test.local/api" }), { virtual: true });
jest.mock("@/components/ui/button", () => ({ Button: ({ children, size, ...p }) => <button {...p}>{children}</button> }), { virtual: true });
jest.mock("@/components/ui/textarea", () => {
  const { forwardRef } = require("react");
  return { Textarea: forwardRef((p, ref) => <textarea ref={ref} {...p} />) };
}, { virtual: true });
jest.mock("@/components/shared/FlagMoveDialog", () => ({ InlineFlag: () => null }), { virtual: true });

// report_2026-12-14, item 10: "I can't show you which game".
describe.each([["Play with Coach 2", Pwc2Chat], ["Play with Coach", OldChat]])("%s chat", (_, Chat) => {
  let container, root;
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.body.appendChild(document.createElement("div"));
    root = createRoot(container);
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); });

  const askWith = async (body) => {
    global.fetch = jest.fn(async () => ({ ok: true, json: async () => body }));
    act(() => root.render(<Chat sessionId="s" open gameOver fen="F" onOpenChange={() => {}} />));
    await act(async () => { container.querySelector('[data-testid="coach-chat-starter"]').click(); });
    return container.querySelector('[data-testid="coach-chat-game-link"]');
  };

  test("an answer about one of his games opens that game", async () => {
    const link = await askWith({ response: "From your games, the thing I'd fix first is keeping your pieces safe.",
                                 link: "/game/g9?move=22" });
    expect(link).not.toBeNull();
    expect(link.getAttribute("href")).toBe("/game/g9?move=22");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.textContent).toBe("Open that game");
  });

  test("no link, no button", async () => {
    expect(await askWith({ response: "Guard your pawn." })).toBeNull();
  });
});
