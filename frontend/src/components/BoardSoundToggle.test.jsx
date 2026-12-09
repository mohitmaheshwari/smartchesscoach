import React, { act } from "react";
import { createRoot } from "react-dom/client";

import BoardSoundToggle, { FloatingBoardSoundToggle, useAudibleBoard } from "./BoardSoundToggle";
import { isMuted } from "@/lib/chessSounds";

const Board = ({ audible = true }) => { useAudibleBoard(audible); return <div />; };

describe("the mute button", () => {
  let container, root;
  const show = (ui) => act(async () => root.render(ui));
  const button = (id) => container.querySelector(`[data-testid="${id}"]`);

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    window.localStorage.clear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });
  afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

  test("a page with a board and no button of its own gets the floating one", async () => {
    await show(<><Board /><FloatingBoardSoundToggle /></>);
    expect(button("sound-toggle-floating")).not.toBeNull();
  });

  test("it does not float where there is already a button, or no board to hear", async () => {
    await show(<><Board /><BoardSoundToggle /><FloatingBoardSoundToggle /></>);
    expect(button("sound-toggle-floating")).toBeNull();
    await show(<><Board audible={false} /><FloatingBoardSoundToggle /></>);
    expect(button("sound-toggle-floating")).toBeNull();
  });

  test("it goes when the board goes", async () => {
    await show(<><Board /><FloatingBoardSoundToggle /></>);
    await show(<FloatingBoardSoundToggle />);
    expect(button("sound-toggle-floating")).toBeNull();
  });

  test("one press mutes every board, every button shows it, and it is remembered", async () => {
    await show(<><BoardSoundToggle testId="a" /><BoardSoundToggle testId="b" /></>);
    expect(isMuted()).toBe(false);
    await act(async () => button("a").click());
    expect(isMuted()).toBe(true);
    expect(window.localStorage.getItem("chessguru.board_sound_muted")).toBe("true");
    expect(button("b").getAttribute("aria-label")).toBe("Turn board sound on");
    await act(async () => button("b").click());
    expect(isMuted()).toBe(false);
  });
});
