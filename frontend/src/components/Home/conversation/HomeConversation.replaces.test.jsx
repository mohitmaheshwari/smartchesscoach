/**
 * The third rule at the top of HomeConversation.jsx: two moments never sit
 * side by side -- the second REDRAWS the first, on the same board.
 *
 * Home 2's "I did not see it" and "I am not sure" replies need a second look
 * at the same position (an arrow on it, or a move to find on it), and before
 * this they stacked a second board underneath. ad chose the redraw on 10 Dec.
 * The last test here is the one that matters most: a talk that sends no
 * `replaces` must behave exactly as it did before.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("framer-motion", () => ({
  AnimatePresence: ({ children }) => <>{children}</>,
  motion: {
    div: ({ children, initial, animate, transition, className }) => (
      <div className={className}>{children}</div>
    ),
  },
  useReducedMotion: () => true,
}), { virtual: true });
jest.mock("@/components/LichessBoard", () => ({ fen, arrows, interactive, movableColor }) => (
  <div
    data-testid="board"
    data-fen={fen}
    data-arrows={JSON.stringify(arrows || [])}
    data-live={interactive ? "yes" : "no"}
    data-movable={movableColor || ""}
  />
), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("react-router-dom", () => ({
  Link: ({ children, to }) => <a href={to}>{children}</a>,
}), { virtual: true });

import HomeConversation from "./HomeConversation";

const FIRST = "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4";
const AGAIN = "r1bqk1nr/pppp1ppp/2n5/2b1N3/2B1P3/8/PPPP1PPP/RNBQK2R b KQkq - 0 4";
const SAID = "I did not see it";

const talk = (second) => ({
  id: "mine:g1:7:2026-12-10",
  turns: [
    { id: "s0", kind: "say", lines: ["I have been through your game."] },
    { id: "s1", kind: "moment", fen: FIRST, orientation: "white", note: "A note." },
    { id: "s1q", kind: "ask", text: "What were you looking at?", input: "choice", choices: [] },
    { id: "s1q:you", kind: "student", said: SAID },
    { id: "s1h", kind: "say", lines: ["That happens to all of us."] },
    second,
  ],
});

const ARROWED = {
  id: "s1b", kind: "moment", fen: AGAIN, orientation: "white",
  arrows: [["c6", "e5", "red"]], note: "Their knight on c6 can take it.",
};

describe("a second look at the same position", () => {
  let host;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    jest.useFakeTimers();
    window.scrollBy = jest.fn();
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
  });
  afterEach(() => {
    act(() => root.unmount());
    jest.useRealTimers();
    host.remove();
  });

  /* The page lets a reply arrive one turn at a time, so the last turn is not
     on screen until its wait is up. */
  const show = (second) => {
    act(() => root.render(<HomeConversation talk={talk(second)} />));
    act(() => jest.advanceTimersByTime(5000));
  };
  const boards = () => Array.from(host.querySelectorAll('[data-testid="board"]'));

  test("a moment that replaces another leaves one board on the page", () => {
    show({ ...ARROWED, replaces: "s1" });
    const on = boards();
    expect(on).toHaveLength(1);
    // And it is the second position that is on it, arrow and all.
    expect(on[0].getAttribute("data-fen")).toBe(AGAIN);
    expect(JSON.parse(on[0].getAttribute("data-arrows"))).toEqual([["c6", "e5", "red"]]);
    expect(host.textContent).toContain("Their knight on c6 can take it.");
    expect(host.textContent).not.toContain("A note.");
  });

  test("it is redrawn where the first board was, above what he said", () => {
    show({ ...ARROWED, replaces: "s1" });
    const his = Array.from(host.querySelectorAll("p")).find((p) => p.textContent === SAID);
    expect(his).toBeTruthy();
    /* The board showing the SECOND position is above what he said, because it
       is the first board redrawn -- not a new one appended underneath. */
    const second = boards().find((b) => b.getAttribute("data-fen") === AGAIN);
    expect(second).toBeTruthy();
    /* eslint-disable no-bitwise */
    expect(second.compareDocumentPosition(his) & Node.DOCUMENT_POSITION_FOLLOWING)
      .toBeTruthy();
  });

  test("the board it redraws can be the one he moves on", () => {
    show({ id: "s1b", kind: "moment", replaces: "s1", fen: AGAIN,
           orientation: "white", input: "move", side_to_move: "black" });
    expect(boards()).toHaveLength(1);
    expect(boards()[0].getAttribute("data-live")).toBe("yes");
    expect(boards()[0].getAttribute("data-movable")).toBe("black");
  });

  test("a talk that names nothing still gets both boards, as before", () => {
    show(ARROWED);
    expect(boards().map((b) => b.getAttribute("data-fen"))).toEqual([FIRST, AGAIN]);
    expect(host.textContent).toContain("A note.");
  });

  test("a name no turn answers to is drawn, not swallowed", () => {
    show({ ...ARROWED, replaces: "nothing-here" });
    expect(boards().map((b) => b.getAttribute("data-fen"))).toEqual([FIRST, AGAIN]);
  });
});
