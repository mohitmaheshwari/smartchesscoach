/** "What I noticed": the claim is checkable, and "That's not me" is real. */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("react-router-dom", () => ({
  Link: ({ children, to }) => <a href={to}>{children}</a>,
}), { virtual: true });

import NoticedCard from "./NoticedCard";

const NOTICED = {
  trait: "moves_fast",
  headline: "What I noticed",
  lines: [
    "You move fast. In your games you often play before you have looked.",
    "Before you move, stop once and ask what just changed.",
  ],
  moves: [
    { game_id: "g1", ply: 21, move_number: 11, move_san: "Nxe5", was_mistake: true },
    { game_id: "g2", ply: 9, move_number: 5, move_san: "h4", was_mistake: false },
  ],
};

let host, root;

beforeEach(() => {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

const render = (props) => act(() => root.render(<NoticedCard {...props} />));
const find = (id) => host.querySelector(`[data-testid="${id}"]`);
const click = (el) => act(() => {
  el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
});

test("nothing renders when the coach noticed nothing", () => {
  render({ noticed: null });
  expect(find("my-coach-noticed")).toBeNull();
  expect(host.textContent).toBe("");
});

test("it says the coach's words and no number of its own", () => {
  render({ noticed: NOTICED });
  const card = find("my-coach-noticed");
  expect(card).not.toBeNull();
  for (const line of NOTICED.lines) expect(card.textContent).toContain(line);
  // The coaching sentences carry no digit. (Move numbers live in the
  // evidence list, which is closed until asked for.)
  const prose = Array.from(card.querySelectorAll("p")).map((p) => p.textContent).join(" ");
  expect(prose).not.toMatch(/\d/);
});

test("the moves stay closed until asked for, then prove the claim", () => {
  render({ noticed: NOTICED });
  expect(find("my-coach-noticed-moves")).toBeNull();

  const show = find("my-coach-noticed-show");
  expect(show.getAttribute("aria-expanded")).toBe("false");
  click(show);

  const list = find("my-coach-noticed-moves");
  expect(list).not.toBeNull();
  expect(find("my-coach-noticed-show").getAttribute("aria-expanded")).toBe("true");
  // Each move links to that move in that game, so it can be checked.
  const links = Array.from(list.querySelectorAll("a")).map((a) => a.getAttribute("href"));
  expect(links).toEqual(["/game/g1?move=11", "/game/g2?move=5"]);
  expect(list.textContent).toContain("Nxe5");
});

test("there is no show button when there are no moves behind the claim", () => {
  render({ noticed: { ...NOTICED, moves: [] } });
  expect(find("my-coach-noticed")).not.toBeNull();
  expect(find("my-coach-noticed-show")).toBeNull();
});

test("that's not me hides the card and tells the server once", () => {
  const onNotMe = jest.fn();
  render({ noticed: NOTICED, onNotMe });

  click(find("my-coach-noticed-not-me"));

  expect(find("my-coach-noticed")).toBeNull();
  expect(onNotMe).toHaveBeenCalledTimes(1);
});

test("it works with no handler passed", () => {
  render({ noticed: NOTICED });
  click(find("my-coach-noticed-not-me"));
  expect(find("my-coach-noticed")).toBeNull();
});
