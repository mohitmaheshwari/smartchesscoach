/**
 * Watch phase 2, step 1: while the replay is paused, the student may move the pieces and the
 * coach answers through the review page's line board (docs/intelligent_watch_scope.md).
 * Only when the session says explore; the line board itself is tested in useLineBoard.test.js.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import WatchWithCoach from "./WatchWithCoach";
import FIXTURE from "./watchSession.fixture.json";

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/LichessBoard", () => (props) => {
  global.mockBoardProps = props;
  return <div data-testid="board" data-fen={props.fen} data-interactive={String(Boolean(props.interactive))} />;
}, { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, variant, size, ...rest }) => <button {...rest}>{children}</button>,
}), { virtual: true });
jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: {}, track: () => {} }), { virtual: true });

const mockLb = { active: false, fen: null, busy: false, arrows: [], lastMove: null, steps: [],
  play: jest.fn(), exit: jest.fn(), prefetch: jest.fn() };
const mockLbArgs = [];
// Like the real hook, prefetch is a new function on every render (it closes over the engine).
jest.mock("@/hooks/useLineBoard", () => (...args) => {
  mockLbArgs.push(args);
  return { ...mockLb, prefetch: (...a) => mockLb.prefetch(...a) };
});
jest.mock("./LineBoardPanel", () => ({
  __esModule: true,
  default: ({ gameFen }) => <div data-testid="lb-panel" data-game-fen={gameFen} />,
  LineBoardHint: () => <div data-testid="lb-hint" />,
  LineBoardButtons: ({ className }) => <div data-testid="lb-buttons" className={className} />,
}));

const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });
const q = (id) => document.querySelector(`[data-testid="${id}"]`);

describe("Watch: pause and try your own idea", () => {
  let container, root;
  const click = async (id) => {
    const el = q(id);
    if (!el) throw new Error(`missing ${id}: ${document.body.textContent.slice(0, 300)}`);
    await act(async () => { el.click(); });
  };
  const open = async (explore) => {
    const watch = { ...FIXTURE, session: { ...FIXTURE.session, explore } };
    global.fetch = jest.fn((url) => Promise.resolve({ ok: true, status: 200,
      json: () => Promise.resolve(url.endsWith("/availability") ? { available: true } : watch) }));
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    await flush();
    await click("watch-open");
    await flush();
  };

  beforeEach(() => {
    Object.assign(mockLb, { active: false, fen: null, busy: false, steps: [] });
    mockLb.play.mockClear(); mockLb.exit.mockClear(); mockLb.prefetch.mockClear();
    mockLbArgs.length = 0;
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("asks the line board to count its moves as Watch moves", async () => {
    await open(true);
    expect(mockLbArgs[0]).toEqual([FIXTURE.session.game_id, { source: "watch" }]);
  });

  it("without the switch, a paused replay stays a picture", async () => {
    await open(false);
    await click("watch-pause");
    expect(q("board").getAttribute("data-interactive")).toBe("false");
    expect(q("watch-explore")).toBeNull();
  });

  it("with the switch, a paused replay lets the student move and the coach answers", async () => {
    await open(true);
    expect(q("watch-explore")).toBeNull();                      // not while the game plays
    await click("watch-pause");
    expect(q("board").getAttribute("data-interactive")).toBe("true");
    expect(q("lb-hint")).not.toBeNull();
    const pausedFen = q("board").getAttribute("data-fen");
    expect(mockLb.prefetch).toHaveBeenCalledWith(pausedFen);

    act(() => global.mockBoardProps.onMove({ from: "e2", to: "e4" }));
    expect(mockLb.play).toHaveBeenCalledWith(pausedFen, "e2", "e4", undefined);

    // the line board now holds a line: the board shows it and the panel replaces the hint
    Object.assign(mockLb, { active: true, fen: "8/8/8/8/8/8/8/K6k w - - 0 1" });
    await click("watch-pause");        // resume ...
    expect(mockLb.exit).toHaveBeenCalled();
    mockLb.exit.mockClear();
    await click("watch-pause");        // ... and pause again
    expect(q("board").getAttribute("data-fen")).toBe("8/8/8/8/8/8/8/K6k w - - 0 1");
    expect(q("lb-panel")).not.toBeNull();
    expect(q("lb-hint")).toBeNull();
  });

  it("warms the engine once per paused position, not on every render", async () => {
    await open(true);
    await click("watch-pause");
    const calls = mockLb.prefetch.mock.calls.length;
    for (let i = 0; i < 3; i += 1) {                                     // re-renders, same position
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    }
    await flush();
    expect(mockLbArgs.length).toBeGreaterThan(3);
    expect(mockLb.prefetch.mock.calls.length).toBe(calls);
  });

  it("on a phone brings the hint, each answer and its why into view above the pinned buttons", async () => {
    const seen = [];
    Element.prototype.scrollIntoView = function scrollIntoView(o) { seen.push(`${this.getAttribute("data-testid")}:${o.block}`); };
    try {
      await open(true);
      seen.length = 0;
      await click("watch-pause");
      expect(seen).toContain("watch-explore:start");   // jsdom: a narrow screen
      expect(q("watch-explore").className).toContain("scroll-mb-28");
      expect(q("watch-explore").className).toContain("scroll-mt-[calc(");
      seen.length = 0;
      Object.assign(mockLb, { active: true, fen: "8/8/8/8/8/8/8/K6k w - - 0 1",
        steps: [{ why_state: "loading" }] });
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
      expect(seen).toContain("watch-explore:start");   // jsdom: a narrow screen
      seen.length = 0;
      mockLb.steps = [{ why_state: "done" }];
      await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
      expect(seen).toContain("watch-explore:start");   // jsdom: a narrow screen
    } finally {
      delete Element.prototype.scrollIntoView;
    }
  });

  it("on a phone, an open line puts its buttons in the pinned bar; a wide screen keeps Play and Skip", async () => {
    await open(true);
    await click("watch-pause");
    expect(q("lb-buttons")).toBeNull();                    // no line yet: Play and Skip only
    Object.assign(mockLb, { active: true, fen: "8/8/8/8/8/8/8/K6k w - - 0 1", steps: [{ why_state: "none" }] });
    await act(async () => { root.render(<WatchWithCoach gameId="g" userColor="white" />); });
    const bar = q("watch-actions");
    const buttons = bar.querySelector('[data-testid="lb-buttons"]');
    expect(buttons).not.toBeNull();
    expect(buttons.className).toContain("lg:hidden");
    const pause = bar.querySelector('[data-testid="watch-pause"]');
    expect(pause).not.toBeNull();
    expect(pause.parentElement.className).toContain("hidden lg:contents");
  });
});
