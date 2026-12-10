import React, { act } from "react";
import { createRoot } from "react-dom/client";

import PhoneGameOpening from "./PhoneGameOpening";

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });

const WORDS = ["You were winning this game, and it got away.", "Nxe5 lost a knight."];

describe("PhoneGameOpening", () => {
  let container, root;
  beforeEach(() => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); });

  const show = async (answer) => {
    global.fetch = jest.fn(answer);
    await act(async () => {
      root.render(<PhoneGameOpening gameId="g1" start={<button>Start</button>}><p>The report</p></PhoneGameOpening>);
    });
  };
  const ok = (body) => () => Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
  const at = (id) => container.querySelector(`[data-testid="${id}"]`);

  test("says the coach's sentences, then Start, with the rest folded away", async () => {
    await show(ok({ plan: { opening_words: WORDS } }));
    expect(at("opening-words").textContent).toBe(WORDS.join(" "));
    expect(container.textContent.indexOf(WORDS[0])).toBeLessThan(container.textContent.indexOf("Start"));
    expect(container.textContent).not.toContain("The report");
    expect(global.fetch.mock.calls[0][0]).toBe("https://api.test/games/g1/story?headline=0");

    await act(async () => { at("more-about-game").click(); });
    expect(container.textContent).toContain("The report");
    expect(at("more-about-game").getAttribute("aria-expanded")).toBe("true");
  });

  test.each([
    ["the server has nothing to say", ok({ plan: {} })],
    ["the game has no story", () => Promise.resolve({ ok: false, status: 404 })],
    ["the request fails", () => Promise.reject(new Error("offline"))],
  ])("still opens the game when %s", async (_, answer) => {
    await show(answer);
    expect(at("opening-words")).toBeNull();
    expect(at("opening-words-loading")).toBeNull();
    expect(container.textContent).toContain("Start");
  });
});
