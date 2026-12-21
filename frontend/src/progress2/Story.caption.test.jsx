/**
 * The coach does not say the same sentence twice in a row.
 *
 * The board sits under the paragraph that points at it, and captioned itself
 * with the move it had just played -- which the paragraph had already said a
 * line above ("You played Nxe5." twice, ad, 10 Dec). The caption is dropped
 * when the paragraph says it, and kept when it does not.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import Story from "./Story";

jest.mock("react-router-dom", () => ({
  Link: ({ children }) => <>{children}</>,
}), { virtual: true });
jest.mock("@/components/LichessBoard", () => () => <div data-testid="board" />, { virtual: true });
jest.mock("framer-motion", () => ({ useReducedMotion: () => true }));

/* 1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5, White to play Nxe5. */
const FEN = "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4";
const MOMENT = {
  id: "m1", fen: FEN, orientation: "white", played: { uci: "f3e5", san: "Nxe5" },
  note: "Your knight on e5 could be taken here.", words: "your game on 8 December",
  href: null, when: null,
};

const storyWith = (tail) => ({
  schema_version: "progress_two.v1",
  sample: false,
  said: [["Here is one of them, from ", { words: MOMENT.words, moment: "m1" }, tail]],
  show: "m1",
  moments: { m1: MOMENT },
  next: { text: "Open that game again.", href: "/game/g1", label: "Open the game" },
});

const render = async (story) => {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => { root.render(<Story story={story} />); });
  /* In loaded full runs this test failed now and then with the caption
     missing, and passed alone (R154, R157). Wait for the story itself to be
     on the page -- never for the caption -- so a late first paint is told
     apart from a missing caption. */
  for (let i = 0; i < 60 && !container.querySelector('[data-testid="progress-two-story"]'); i += 1) {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
  }
  return { container, done: () => { act(() => root.unmount()); container.remove(); } };
};

const times = (text, sentence) => text.split(sentence).length - 1;

/* The count, and the page when the count is wrong, so a failure says why. */
const said = (container, sentence) => {
  const n = times(container.textContent, sentence);
  return n === 1 ? 1 : `${n} times in ${container.innerHTML.slice(0, 3000)}`;
};

describe("the board's caption", () => {
  beforeEach(() => { global.IS_REACT_ACT_ENVIRONMENT = true; });

  it("is not printed when the paragraph above has just said it", async () => {
    const { container, done } = await render(
      storyWith(". Your knight on e5 could be taken here. You played Nxe5."));
    const text = container.textContent;
    expect(times(text, "You played Nxe5.")).toBe(1);
    expect(times(text, "Your knight on e5 could be taken here.")).toBe(1);
    done();
  });

  it("is printed when the paragraph does not say it", async () => {
    const { container, done } = await render(storyWith(". Have a look at this one."));
    expect(said(container, "You played Nxe5.")).toBe(1);
    done();
  });

  it("leaves the board itself alone either way", async () => {
    const { container, done } = await render(
      storyWith(". Your knight on e5 could be taken here. You played Nxe5."));
    expect(container.querySelector('[data-testid="board"]')).not.toBeNull();
    expect(container.querySelector('[data-testid="progress-two-board"]')).not.toBeNull();
    done();
  });
});
