/**
 * The clock panel's "your clock and theirs" row (9F clock note): it shows the
 * line the backend wrote, in words, and nothing at all when there is none.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import TimeProfilePanel from "./TimeProfilePanel";

jest.mock("react-router-dom", () => ({ useNavigate: () => jest.fn() }), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("lucide-react", () => ({
  ArrowLeft: () => <span />, Clock: () => <span />, Loader2: () => <span />,
}), { virtual: true });

// An eligible profile always carries its sentences: the server sets
// profile["words"] on every eligible reply (time_management_service.py), and
// the panel draws nothing past the summary without them. This fixture had
// none, so the row under test was never drawn.
const PROFILE = {
  eligible: true,
  games_read: 36,
  burn_moments: [],
  words: { summary: "Your clock runs low in the middle of the game.", pace: "You move quickly early on." },
};

function mock(body) {
  global.fetch = jest.fn(() => Promise.resolve({
    ok: true, status: 200, json: () => Promise.resolve(body),
  }));
}

describe("TimeProfilePanel clock gap row", () => {
  let container, root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    delete global.fetch;
  });

  async function render() {
    await act(async () => root.render(<TimeProfilePanel />));
    await act(async () => { for (let i = 0; i < 12; i += 1) await Promise.resolve(); });
  }

  test("shows the clock gap line in words", async () => {
    mock({ ...PROFILE, clock_gap: { line: "In most of your recent games you were well behind on the clock by the middle of the game." } });
    await render();
    const row = container.querySelector("[data-testid='time-profile-clock-gap']");
    expect(row).toBeTruthy();
    expect(row.textContent).toContain("well behind on the clock");
    expect(row.textContent).not.toMatch(/\d/);
  });

  test("no clock gap, no row", async () => {
    mock({ ...PROFILE, clock_gap: null });
    await render();
    expect(container.querySelector("[data-testid='time-profile-clock-gap']")).toBeNull();
  });
});
