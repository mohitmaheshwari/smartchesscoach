/**
 * The trap school told the coach nothing. A trap already taught therefore came
 * back as if it were new (S11 journey, 9G item 5). Reaching the end of the
 * line now posts it, and nothing else does.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import { TrapSchoolTrap } from "./TrapSchool";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/LichessBoard", () => () => <div data-testid="board" />, { virtual: true });
jest.mock("framer-motion", () => ({ motion: new Proxy({}, { get: () => ({ children, ...r }) => <div {...r}>{children}</div> }) }), { virtual: true });
jest.mock("lucide-react", () => new Proxy({}, { get: () => () => <span /> }), { virtual: true });
jest.mock("react-router-dom", () => ({
  Link: ({ to, children, ...rest }) => <a href={to} {...rest}>{children}</a>,
  useParams: () => ({ slug: "petrov-defense-1" }),
}), { virtual: true });

const START = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2";
const TRAP = {
  slug: "petrov-defense-1",
  name: "Petroff trap",
  how_common: "It happens often at club level.",
  setter: "white",
  victim: "black",
  setup_fen: START,
  description: "The line starts here.",
  how_to_avoid: "Develop instead.",
  tempting_move: "Nxe4",
  steps: [
    { san: "Nf3", fen_after: START, explanation: "White develops." },
    { san: "Nf6", fen_after: START, explanation: "Black copies." },
  ],
  examples: [],
};

function posts() {
  return global.fetch.mock.calls.filter(([, init]) => init && init.method === "POST");
}

async function open() {
  global.fetch = jest.fn((url, init) => Promise.resolve({
    ok: true,
    json: () => Promise.resolve(init && init.method === "POST" ? { ok: true } : TRAP),
  }));
  const host = document.createElement("div");
  document.body.appendChild(host);
  await act(async () => { createRoot(host).render(<TrapSchoolTrap />); });
  return host;
}

function next(host) {
  const button = [...host.querySelectorAll("button")].find((b) => /Next/.test(b.textContent));
  return act(async () => { button.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
}

test("opening the page alone does not claim he worked through the line", async () => {
  const host = await open();
  expect(host.querySelector('[data-testid="trap-line"]')).toBeTruthy();
  expect(posts()).toHaveLength(0);
});

test("stepping to the end of the line tells the coach, once", async () => {
  const host = await open();
  await next(host);
  expect(posts()).toHaveLength(0);   // mid-line is not finished
  await next(host);
  const sent = posts();
  expect(sent).toHaveLength(1);
  expect(sent[0][0]).toBe("/api/trap-school/petrov-defense-1/finished");
});

test("stepping back and forward again is the same reading, not a second one", async () => {
  const host = await open();
  await next(host);
  await next(host);
  const back = [...host.querySelectorAll("button")].find((b) => /Back/.test(b.textContent));
  await act(async () => { back.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
  await next(host);
  expect(posts()).toHaveLength(1);
});
