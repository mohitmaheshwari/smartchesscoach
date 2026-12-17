/**
 * Home 1's "did it hold?" line (9G, 17 Dec): shown inside the talk only when
 * GET /home/follow-up has one, with a link to the move.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import FollowUpLine from "./FollowUpLine";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("react-router-dom", () => ({
  Link: ({ to, children, ...rest }) => <a href={to} {...rest}>{children}</a>,
}), { virtual: true });
jest.mock("lucide-react", () => new Proxy({}, { get: () => () => <span /> }), { virtual: true });

async function render(body, ok = true) {
  global.fetch = jest.fn(() => Promise.resolve({ ok, json: () => Promise.resolve(body) }));
  const host = document.createElement("div");
  document.body.appendChild(host);
  await act(async () => {
    createRoot(host).render(<FollowUpLine />);
  });
  return host;
}

afterEach(() => { document.body.innerHTML = ""; delete global.fetch; });

test("shows the verdict and links to the move", async () => {
  const host = await render({
    follow_up: {
      state: "not_yet", question: "Did it hold?",
      text: "Not yet. Since we talked about answering their threats, it came back in a new game. Let's look at it together.",
      link: "See where it came back", href: "/game/g2?move=11",
    },
  });
  expect(global.fetch.mock.calls[0][0]).toMatch(/^\/api\/home\/follow-up\?tz=/);
  const line = host.querySelector('[data-testid="home-follow-up"]');
  expect(line.getAttribute("data-state")).toBe("not_yet");
  expect(line.textContent).toContain("Did it hold? Not yet.");
  expect(host.querySelector('[data-testid="home-follow-up-link"]').getAttribute("href")).toBe("/game/g2?move=11");
});

test("renders nothing when there is no follow-up yet", async () => {
  const host = await render({ follow_up: null });
  expect(host.querySelector('[data-testid="home-follow-up"]')).toBeNull();
});

test("renders nothing when the read fails", async () => {
  const host = await render({}, false);
  expect(host.querySelector('[data-testid="home-follow-up"]')).toBeNull();
});
