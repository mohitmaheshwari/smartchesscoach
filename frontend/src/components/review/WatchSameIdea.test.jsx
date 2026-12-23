/**
 * Watch phase 2, step 3: "another game with this idea" (docs/watch_explore_and_other_games_scope.md,
 * part B). At the end of the student's own stop the page asks once; an offer shows one card whose
 * "Show me" opens that game's review at the move, and that page leads back to Watch, which goes on
 * after the stop. At most two offers in a viewing. Off unless the session says same_idea.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import WatchWithCoach from "./WatchWithCoach";
import FIXTURE from "./watchSession.fixture.json";

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/LichessBoard", () => (props) => (
  <div data-testid="board" data-fen={props.fen} />
), { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, variant, size, ...rest }) => <button {...rest}>{children}</button>,
}), { virtual: true });
jest.setTimeout(60000);
const mockTrack = jest.fn();
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: {
    WATCH_STARTED: "watch_started", WATCH_STOP_REACHED: "watch_stop_reached",
    WATCH_STOP_ANSWERED: "watch_stop_answered", WATCH_FINISHED: "watch_finished", WATCH_CLOSED: "watch_closed",
    WATCH_TRAP_LINE_SHOWN: "watch_trap_line_shown",
    WATCH_SAME_IDEA_SHOWN: "watch_same_idea_shown", WATCH_SAME_IDEA_OPENED: "watch_same_idea_opened",
  },
  track: (...args) => mockTrack(...args),
}), { virtual: true });

const GID = FIXTURE.session.game_id;
const STOPS = FIXTURE.session.stops;
const OFFER = { game_id: "g2", move: 25, text: "You had the same kind of chance in another game." };

function mockApi({ sameIdea = true, offer = OFFER } = {}) {
  global.fetch = jest.fn((url) => {
    let body;
    if (url.endsWith("/availability")) body = { available: true };
    else if (url.includes("/same-idea")) body = { offer };
    else body = { ...FIXTURE, session: { ...FIXTURE.session, same_idea: sameIdea } };
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
  });
}

const sameIdeaCalls = () => global.fetch.mock.calls.map((c) => c[0]).filter((u) => u.includes("/same-idea"));
const flush = () => act(async () => { for (let i = 0; i < 4; i += 1) await Promise.resolve(); });

describe("Watch: another game with the same idea", () => {
  let container, root, navigate;
  const q = (id) => document.querySelector(`[data-testid="${id}"]`);
  const click = async (id) => {
    const el = q(id);
    if (!el) throw new Error(`missing ${id}: ${document.body.textContent.slice(0, 300)}`);
    await act(async () => { el.click(); });
  };
  const render = async (gameId = "g") => {
    await act(async () => { root.render(<WatchWithCoach gameId={gameId} userColor="white" navigate={navigate} />); });
    await flush();
  };
  // Play to stop i and through all its beats.
  const toEndOfStop = async (i) => {
    await click("watch-skip");
    expect(q("watch-stop").textContent).toContain(STOPS[i].beats[0].say);
    await click("watch-show-me");
    for (let b = 1; b < STOPS[i].beats.length - 1; b += 1) await click("watch-next-beat");
    await flush();
  };

  beforeEach(() => {
    mockTrack.mockClear();
    navigate = jest.fn();
    window.sessionStorage.clear();
    window.history.replaceState(null, "", "/game/g");
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    window.history.replaceState(null, "", "/");
  });

  it("asks nothing and shows no card while the switch is off", async () => {
    mockApi({ sameIdea: false });
    await render();
    await click("watch-open");
    await flush();
    await toEndOfStop(0);
    expect(sameIdeaCalls()).toHaveLength(0);
    expect(q("watch-same-idea")).toBeNull();
  });

  it("asks once at the end of the student's stop, then Show me opens that game at the move", async () => {
    mockApi();
    await render();
    await click("watch-open");
    await flush();
    await click("watch-skip");
    await click("watch-show-me");
    expect(sameIdeaCalls()).toHaveLength(0);                       // not before the stop's end
    for (let b = 1; b < STOPS[0].beats.length - 1; b += 1) await click("watch-next-beat");
    await flush();
    expect(sameIdeaCalls()).toEqual([`https://api.test/coach/watch/${GID}/same-idea?ply=${STOPS[0].ply}`]);
    expect(q("watch-same-idea").textContent).toContain(OFFER.text);
    expect(mockTrack.mock.calls.map((c) => c[0])).toContain("watch_same_idea_shown");

    await click("watch-replay");                                   // the card waits for the end again
    expect(q("watch-same-idea")).toBeNull();
    for (let b = 1; b < STOPS[0].beats.length - 1; b += 1) await click("watch-next-beat");
    await flush();
    expect(q("watch-same-idea")).not.toBeNull();
    expect(sameIdeaCalls()).toHaveLength(1);                       // still one ask for this stop

    await click("watch-same-idea-open");
    expect(navigate).toHaveBeenCalledWith(`/game/g2?move=25&from_watch=${GID}&from_ply=${STOPS[0].ply}`);
    expect(mockTrack.mock.calls.map((c) => c[0])).toContain("watch_same_idea_opened");
    await flush();
    expect(q("watch-overlay")).toBeNull();                         // Watch closes; the review page opens
  });

  it("shows no card when there is nothing to offer", async () => {
    mockApi({ offer: null });
    await render();
    await click("watch-open");
    await flush();
    await toEndOfStop(0);
    expect(sameIdeaCalls()).toHaveLength(1);
    expect(q("watch-same-idea")).toBeNull();
  });

  it("the card stays with its own stop", async () => {
    mockApi();
    await render();
    await click("watch-open");
    await flush();
    await toEndOfStop(0);
    expect(q("watch-same-idea")).not.toBeNull();
    await click("watch-next-stop");
    expect(q("watch-same-idea")).toBeNull();
  });

  it("the other game's page leads back to Watch, after the stop it was at", async () => {
    mockApi();
    window.history.replaceState(null, "", `/game/g2?move=25&from_watch=${GID}&from_ply=${STOPS[0].ply}`);
    await render("g2");
    expect(q("watch-open")).toBeNull();
    expect(q("watch-back-to-watch").textContent).toContain("Back to Watch");
    await click("watch-back-to-watch");
    expect(navigate).toHaveBeenCalledWith(`/game/${GID}?watch=${STOPS[0].ply}`);
  });

  it.each([
    ["/game/g2?from_watch=../../x&from_ply=12"],
    ["/game/g2?from_watch=g1&from_ply=abc"],
    ["/game/g2?from_watch=g1"],
  ])("an address that does not check out keeps the normal Watch button: %s", async (url) => {
    mockApi();
    window.history.replaceState(null, "", url);
    await render("g2");
    expect(q("watch-back-to-watch")).toBeNull();
    expect(q("watch-open")).not.toBeNull();
  });

  it("back in Watch, the game goes on after that stop", async () => {
    mockApi();
    window.history.replaceState(null, "", `/game/g?watch=${STOPS[0].ply}`);
    await render();
    expect(q("watch-overlay")).not.toBeNull();                     // opened without a click
    await click("watch-skip");
    expect(q("watch-stop").textContent).toContain(STOPS[1].beats[0].say);  // the next stop, not the same one
  });

  it("the page header can remount while the game loads: Watch still opens, and closing cleans the address", async () => {
    mockApi();
    window.history.replaceState(null, "", `/game/g?watch=${STOPS[0].ply}&move=3`);
    await render();
    act(() => root.unmount());                                     // LabV2 shows its loader
    root = createRoot(container);
    await render();
    expect(q("watch-overlay")).not.toBeNull();
    await click("watch-close");
    expect(q("watch-overlay")).toBeNull();
    expect(window.location.search).toBe("?move=3");
  });

  it("never more than two offers in a viewing, and never the same game twice", async () => {
    mockApi();
    window.sessionStorage.setItem(`watch-same-idea:${GID}`, JSON.stringify({ plies: [3, 5], games: ["a", "b"] }));
    window.history.replaceState(null, "", "/game/g?watch=0");      // the same viewing, resumed
    await render();
    await toEndOfStop(0);
    expect(sameIdeaCalls()).toHaveLength(0);

    act(() => root.unmount());
    root = createRoot(container);
    window.sessionStorage.setItem(`watch-same-idea:${GID}`, JSON.stringify({ plies: [3], games: ["a:1"] }));
    window.history.replaceState(null, "", "/game/g?watch=0");
    await render();
    await toEndOfStop(0);
    expect(sameIdeaCalls()).toEqual([`https://api.test/coach/watch/${GID}/same-idea?ply=${STOPS[0].ply}&exclude=a%3A1`]);
  });

  it("a new viewing starts its own count", async () => {
    mockApi();
    window.sessionStorage.setItem(`watch-same-idea:${GID}`, JSON.stringify({ plies: [3, 5], games: ["a", "b"] }));
    await render();
    await click("watch-open");
    await flush();
    await toEndOfStop(0);
    expect(sameIdeaCalls()).toHaveLength(1);
  });
});
