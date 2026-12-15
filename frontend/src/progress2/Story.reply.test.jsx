/**
 * Progress 2 answers the student, instead of filing his words.
 *
 * Before this, anything he typed got "Thank you — I have that now." — the
 * same fault Home 2 had (ad, 10 Dec). The words now come from the server with
 * the question, and they are home_two_student's: one coach, one vocabulary.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("framer-motion", () => ({
  useReducedMotion: () => true,
}), { virtual: true });
jest.mock("@/components/LichessBoard", () => () => <div data-testid="board" />,
  { virtual: true });
jest.mock("react-router-dom", () => ({
  Link: ({ children, to }) => <a href={to}>{children}</a>,
}), { virtual: true });

import Story from "./Story";

const MOMENT = {
  id: "m1", fen: "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
  played: { uci: "g1f3", san: "Nf3" }, orientation: "white", note: "A note.",
};
const story = (reply) => ({
  schema_version: 3, sample: false,
  said: [["You put a piece where it could be taken."]],
  show: "m1", moments: { m1: MOMENT },
  ask: { id: "progress_2_m1_Nf3", question: "What were you looking at?",
         placeholder: "A few words.", ...(reply ? { reply } : {}) },
  next: { text: "Next time, ask whether they can take it.", href: "/play-with-coach-2",
          label: "Play a game" },
});

describe("what the coach says when he has answered", () => {
  let host;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
  });
  afterEach(() => { act(() => root.unmount()); host.remove(); });

  const answer = async (reply, sent = async () => ({ saved: true })) => {
    await act(async () => {
      root.render(<Story story={story(reply)} onAnswer={sent} />);
    });
    const box = host.querySelector("#progress-two-answer");
    /* React listens to its own value setter, not to the property, so typing
       has to go in the way the browser does it. */
    const type = Object.getOwnPropertyDescriptor(
      window.HTMLTextAreaElement.prototype, "value").set;
    await act(async () => {
      type.call(box, "I thought it was safe");
      box.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => {
      host.querySelector('[data-testid="progress-two-send"]').click();
    });
  };

  test("it says the coach's own words, not a receipt", async () => {
    await answer(["Thank you. That tells me more than the move does.",
                  "Before you let go of a piece, ask one thing: can anything take it?"]);
    const said = host.querySelector('[data-testid="progress-two-reply"]').textContent;
    expect(said).toContain("That tells me more than the move does");
    expect(said).toContain("can anything take it");
    expect(host.textContent).not.toContain("I have that now");
    // His own words are still shown back to him, and the game is still next.
    expect(host.textContent).toContain("I thought it was safe");
    expect(host.querySelector('[data-testid="progress-two-next"]')).toBeTruthy();
  });

  test("what he typed is answered as read on the board, not with the fixed words", async () => {
    // The Qd4 bug (14 Dec): the server now reads his words on the move and
    // its reply wins over the words that came with the question.
    await answer(["Thank you. That tells me more than the move does."],
      async () => ({ saved: true, reply: [
        "You are right. If they did nothing, Qxf2# would be checkmate.",
        "But it was their move first. Their knight on f3 could take your queen."] }));
    const said = host.querySelector('[data-testid="progress-two-reply"]').textContent;
    expect(said).toContain("Qxf2# would be checkmate");
    expect(said).toContain("Their knight on f3 could take your queen");
    expect(said).not.toContain("That tells me more than the move does");
  });

  test("one line is one paragraph, so the habit is not run into the thanks", async () => {
    await answer(["Thank you.", "The habit."]);
    const ps = host.querySelectorAll('[data-testid="progress-two-reply"] p');
    expect(Array.from(ps).map((p) => p.textContent)).toEqual(["Thank you.", "The habit."]);
  });

  test("a story with no reply of its own still thanks him", async () => {
    await answer(undefined, async () => ({ saved: true, thanks: "Noted." }));
    expect(host.querySelector('[data-testid="progress-two-reply"]').textContent)
      .toBe("Noted.");
  });

  test("after a reload his answer and the reply are still there, with no empty box", async () => {
    const kept = { ...story(["Thank you."]) };
    kept.ask = { ...kept.ask, answered: { said: "I was forking their queen and rook",
      reply: ["Your knight on f7 attacks their queen on d8, but not their rook."] } };
    const send = jest.fn();
    await act(async () => { root.render(<Story story={kept} onAnswer={send} />); });
    expect(host.querySelector("#progress-two-answer")).toBeNull();
    expect(host.textContent).toContain("I was forking their queen and rook");
    expect(host.querySelector('[data-testid="progress-two-reply"]').textContent)
      .toBe("Your knight on f7 attacks their queen on d8, but not their rook.");
    expect(send).not.toHaveBeenCalled();
  });

  test("a send that fails says so and keeps his words", async () => {
    await answer(["Thank you."], async () => { throw new Error("no"); });
    expect(host.textContent).toContain("didn’t send");
    expect(host.querySelector("#progress-two-answer").value).toBe("I thought it was safe");
  });
});
