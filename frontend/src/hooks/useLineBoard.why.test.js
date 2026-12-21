/**
 * 22 Dec: the verdict said "d4 was better" while the why, from its own search, named O-O.
 * The why request now carries the better move the verdict named (routes/line_board.py /why).
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import useLineBoard from "./useLineBoard";

jest.mock("@/App", () => ({ API: "http://test/api" }), { virtual: true });
jest.mock("@/hooks/useBrowserEngine", () => ({
  __esModule: true, ENGINE_NAME: "x", default: () => ({ state: "failed", analyse: jest.fn() }),
}));

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

it("sends the move answer's best_san with the why request, and nothing when the move was best", async () => {
  const bodies = [];
  let isBest = false;
  global.fetch = jest.fn((url, opts) => {
    bodies.push({ url, body: JSON.parse(opts.body) });
    const data = url.endsWith("/coach/line/move")
      ? { student: { san: "a3", is_best: isBest, best_san: "e4", text: "a3 is a mistake: e4 was better." },
          reply: { san: "e5", text: "They answer e5." }, arrows: [], needs_why: true }
      : { found: false };
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(data) });
  });
  let lb;
  function Probe() { lb = useLineBoard("g", { source: "watch" }); return null; }
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const root = createRoot(document.createElement("div"));
  await act(async () => { root.render(<Probe />); });
  const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await Promise.resolve(); });

  await act(async () => { lb.play(START, "a2", "a3"); });
  await settle();
  const why = bodies.find((b) => b.url.endsWith("/coach/line/why"));
  expect(why.body).toMatchObject({ move: "a3", better_move: "e4", source: "watch" });

  bodies.length = 0;
  isBest = true;
  await act(async () => { lb.exit(); });
  await act(async () => { lb.play(START, "a2", "a3"); });
  await settle();
  expect(bodies.find((b) => b.url.endsWith("/coach/line/why")).body.better_move).toBeNull();
  act(() => root.unmount());
});
