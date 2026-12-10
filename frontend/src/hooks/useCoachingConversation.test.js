import React, { act } from "react";
import { createRoot } from "react-dom/client";

import useCoachingConversation from "./useCoachingConversation";

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });

const BEFORE = "r1b2rk1/ppp2pbp/3q2p1/4N2n/4P3/P1NP2B1/1PQ2PPP/R3K2R w KQ - 3 13";
const ok = (body) => ({ ok: true, json: () => Promise.resolve(body) });
const question = (n) => ({
  act: { kind: "ask", input_mode: "board", text: `What did you expect at ${n}?` },
  facts: { fen_before: BEFORE },
  reflection_id: `r${n}`,
});

describe("the review coach's questions", () => {
  let root;
  let cc;
  let asked;
  let answer;

  const Probe = () => { cc = useCoachingConversation("g1"); return null; };
  const flush = () => act(async () => { for (let i = 0; i < 10; i += 1) await Promise.resolve(); });

  beforeEach(async () => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    asked = [];
    answer = (n) => Promise.resolve(ok(question(n)));
    global.fetch = jest.fn((url, init) => {
      if (url.endsWith("/moments")) {
        return Promise.resolve(ok({ enabled: true, moments: [{ move_number: 12 }, { move_number: 13 }] }));
      }
      const n = JSON.parse(init.body).move_number;
      asked.push(n);
      return answer(n);
    });
    root = createRoot(document.createElement("div"));
    await act(async () => root.render(<Probe />));
    await flush();
  });

  afterEach(() => {
    act(() => root.unmount());
    delete global.fetch;
  });

  const open = async (n) => { await act(async () => { cc.open(n); }); await flush(); };

  test("going to another question and back asks once and keeps the line he played", async () => {
    await open(13);
    act(() => cc.demoPlay("e5", "c4"));
    act(() => cc.setText("I saw the pawn"));
    await open(12);
    expect(cc.turn.moveNumber).toBe(12);
    expect(cc.demo.moves).toEqual([]);

    await open(13);
    expect(cc.turn.moveNumber).toBe(13);
    expect(cc.demo.moves).toEqual(["Nc4"]);
    expect(cc.text).toBe("I saw the pawn");
    expect(asked).toEqual([13, 12]);
  });

  test("a coach that cannot answer is asked once, not on every render", async () => {
    answer = () => Promise.resolve({ ok: false });
    await open(13);
    await open(13);
    await open(13);
    expect(asked).toEqual([13]);
    expect(cc.busy).toBe(false);
  });

  test("a failure is not a verdict, stays on its own move, and only he retries it", async () => {
    answer = () => Promise.resolve({ ok: false });
    await open(13);
    expect(cc.turn).toMatchObject({ moveNumber: 13, failed: true });
    expect(cc.turn.engineSaysFine).toBeFalsy();

    answer = (n) => Promise.resolve(ok(question(n)));
    await open(12);
    expect(cc.turn).toMatchObject({ moveNumber: 12, act: { kind: "ask" } });
    await open(13);
    expect(cc.turn.failed).toBe(true);
    expect(asked).toEqual([13, 12]);

    await act(async () => { cc.retry(); });
    await flush();
    expect(asked).toEqual([13, 12, 13]);
    expect(cc.turn).toMatchObject({ moveNumber: 13, act: { kind: "ask" } });
    expect(cc.turn.failed).toBeFalsy();
  });

  test("a silent coach is a failure unless the server says it chose to be quiet", async () => {
    const silentWith = (extra) => () => Promise.resolve(ok({ act: { kind: "silent" }, ...extra }));
    answer = silentWith({ reason: "coach unavailable" });
    await open(13);
    expect(cc.turn.failed).toBe(true);

    answer = silentWith({ outcome: "quiet", engine_says_fine: false });
    await open(12);
    expect(cc.turn).toMatchObject({ failed: false, engineSaysFine: false });
    await act(async () => { cc.retry(); });
    await flush();
    expect(asked).toEqual([13, 12]);
  });
});
