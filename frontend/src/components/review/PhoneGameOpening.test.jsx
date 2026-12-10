import React, { act } from "react";
import { createRoot } from "react-dom/client";

import useGameOpening from "@/hooks/useGameOpening";

import PhoneGameOpening, { PhoneGameMore } from "./PhoneGameOpening";

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });

const WORDS = ["You were winning this game, and it got away.", "Nxe5 lost a knight."];
const MOMENTS = [{ move_number: 15, san: "Nxe5", side: "you" }];

let seen;
function Screen() {
  seen = useGameOpening("g1", true);
  return (
    <PhoneGameOpening words={seen ? seen.words : null} start={<button>Start</button>}><p>The report</p></PhoneGameOpening>
  );
}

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
    await act(async () => { root.render(<Screen />); });
  };
  const ok = (body) => () => Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
  const at = (id) => container.querySelector(`[data-testid="${id}"]`);

  test("says the coach's sentences, then Start, with the rest folded away", async () => {
    await show(ok({ plan: { opening_words: WORDS, opening_moments: MOMENTS, opening_closing: "Look first." } }));
    expect(at("opening-words").textContent).toBe(WORDS.join(" "));
    expect(seen).toMatchObject({ words: WORDS, moments: MOMENTS, closing: "Look first." });
    expect(container.textContent.indexOf(WORDS[0])).toBeLessThan(container.textContent.indexOf("Start"));
    expect(container.textContent).not.toContain("The report");
    expect(global.fetch.mock.calls[0][0]).toBe("https://api.test/games/g1/story?headline=0");

    await act(async () => { at("more-about-game").click(); });
    expect(container.textContent).toContain("The report");
    expect(at("more-about-game").getAttribute("aria-expanded")).toBe("true");
  });

  test("what else happened opens its move, and says nothing when there is nothing", async () => {
    const open = jest.fn();
    const more = [{ move_number: 12, san: "Bxb5", side: "them", text: "They went wrong with Bxb5, and you found Nxb5." }];
    await act(async () => { root.render(<PhoneGameMore opening={{ more }} onOpenMove={open} />); });
    await act(async () => { at("more-line").click(); });
    expect(open).toHaveBeenCalledWith({ move_number: 12, move_san: "Bxb5", side: "them" });
    await act(async () => { root.render(<PhoneGameMore opening={null} />); });
    expect(container.innerHTML).toBe("");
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
    expect(seen.moments).toEqual([]);
  });
});
