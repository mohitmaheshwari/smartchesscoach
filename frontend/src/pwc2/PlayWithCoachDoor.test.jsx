/**
 * /play-with-coach opens Play with Coach 2 only when the server's own switch
 * for it is on, and keeps everything after the "?". Off, it is today's page.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import Door from "./PlayWithCoachDoor";
import usePageTwo from "./usePageTwo";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let mockSearch = "";
jest.mock("react-router-dom", () => ({
  Navigate: ({ to }) => <div data-testid="went" data-to={to} />,
  useLocation: () => ({ search: mockSearch }),
}), { virtual: true });
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });

function answer(body) {
  global.fetch = jest.fn(() => Promise.resolve({ ok: body !== null, json: () => Promise.resolve(body) }));
}

async function open(userId) {
  // The answer is kept per account, so each test uses its own account.
  const host = document.createElement("div");
  const root = createRoot(host);
  await act(async () => {
    root.render(<Door user={{ user_id: userId }}><p data-testid="old-page">old page</p></Door>);
  });
  await act(async () => { await Promise.resolve(); });
  return { host, done: () => act(() => root.unmount()) };
}

describe("the door at /play-with-coach", () => {
  it("shows today's page when the switch is off", async () => {
    answer({ on: false, pages: [], play_two_for_all: false });
    const { host, done } = await open("u1");
    expect(host.querySelector('[data-testid="old-page"]')).not.toBeNull();
    expect(host.querySelector('[data-testid="went"]')).toBeNull();
    done();
  });

  it("opens version 2 with the whole query when the switch is on", async () => {
    mockSearch = "?trap=legals_mate&from=my-coach";
    answer({ on: false, pages: ["play_2"], play_two_for_all: true });
    const { host, done } = await open("u2");
    expect(host.querySelector('[data-testid="old-page"]')).toBeNull();
    expect(host.querySelector('[data-testid="went"]').dataset.to)
      .toBe("/play-with-coach-2?trap=legals_mate&from=my-coach");
    done();
    mockSearch = "";
  });

  it("shows today's page when the question is refused (a live Lichess game)", async () => {
    answer(null);
    const { host, done } = await open("u3");
    expect(host.querySelector('[data-testid="old-page"]')).not.toBeNull();
    done();
  });
});

describe("usePageTwo reads the pages list", () => {
  it("opens play_2 alone for an account off the page-2 list when the switch is on", async () => {
    answer({ on: false, pages: ["play_2"], play_two_for_all: true });
    const seen = {};
    function Probe() {
      seen.play = usePageTwo("play_2", "u4");
      seen.home = usePageTwo("home_2", "u4");
      return null;
    }
    const root = createRoot(document.createElement("div"));
    await act(async () => { root.render(<Probe />); });
    await act(async () => { await Promise.resolve(); });
    expect(seen).toEqual({ play: true, home: false });
    act(() => root.unmount());
  });
});
