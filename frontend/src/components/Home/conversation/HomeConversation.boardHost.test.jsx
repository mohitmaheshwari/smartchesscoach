/**
 * My Coach draws the talk's board beside the words (`boardHost`). There is
 * still one board on screen, it is the latest one, and moves on it still
 * answer. Without a host nothing changes (the replaces test covers that).
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("framer-motion", () => ({
  AnimatePresence: ({ children }) => <>{children}</>,
  motion: {
    div: ({ children, className }) => <div className={className}>{children}</div>,
  },
  useReducedMotion: () => true,
}), { virtual: true });
jest.mock("@/components/LichessBoard", () => ({ fen, interactive, onMove }) => (
  <button type="button" data-testid="board" data-fen={fen} data-live={interactive ? "yes" : "no"}
    onClick={() => onMove && onMove({ from: "d8", to: "d4", san: "Qxd4" })} />
), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("react-router-dom", () => ({
  Link: ({ children, to }) => <a href={to}>{children}</a>,
}), { virtual: true });

import HomeConversation from "./HomeConversation";

const FIRST = "8/8/8/8/8/8/8/K6k w - - 0 1";
const SECOND = "8/8/8/8/8/8/8/K5k1 w - - 0 1";

const talk = {
  id: "mine:g1:7:2026-12-14",
  turns: [
    { id: "s0", kind: "say", lines: ["I have been through your game."] },
    { id: "s1", kind: "moment", fen: FIRST, orientation: "white", note: "A note." },
    { id: "s1q", kind: "ask", text: "What were you looking at?", input: "choice", choices: [] },
    { id: "s1q:you", kind: "student", said: "I did not see it" },
    { id: "s1b", kind: "moment", fen: SECOND, orientation: "white", input: "move", side_to_move: "black" },
  ],
};

describe("the board beside the talk", () => {
  let page;
  let side;
  let column;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    jest.useFakeTimers();
    window.scrollBy = jest.fn();
    page = document.createElement("div");
    side = document.createElement("div");
    column = document.createElement("div");
    page.append(side, column);
    document.body.appendChild(page);
    root = createRoot(column);
    global.fetch = jest.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ turns: [] }) }));
  });
  afterEach(() => {
    act(() => root.unmount());
    jest.useRealTimers();
    page.remove();
  });

  const show = () => {
    act(() => root.render(<HomeConversation talk={talk} boardHost={side} answerPath="/home-2/talk/answer" surface="my_coach" />));
    act(() => jest.advanceTimersByTime(5000));
  };

  test("one board, the latest, and it is beside the words, not in them", () => {
    show();
    expect(column.querySelectorAll('[data-testid="board"]')).toHaveLength(0);
    const on = side.querySelectorAll('[data-testid="board"]');
    expect(on).toHaveLength(1);
    expect(on[0].getAttribute("data-fen")).toBe(SECOND);
    expect(column.textContent).toContain("I did not see it");
  });

  test("a move on it answers the turn it belongs to", async () => {
    show();
    const board = side.querySelector('[data-testid="board"]');
    expect(board.getAttribute("data-live")).toBe("yes");
    await act(async () => { board.click(); });
    const body = JSON.parse(global.fetch.mock.calls[0][1].body);
    expect(body).toMatchObject({ turn_id: "s1b", move: "d8d4", surface: "my_coach" });
  });
});
