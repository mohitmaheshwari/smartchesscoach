/**
 * Which page a student opened — and the guarantee that no id, token or name
 * is recorded with it.
 *
 * Why this file is mostly about leaking: a path carries a game id, a class
 * invitation token and a password-reset token, and this is the first event we
 * fire on EVERY route in the app.
 */
import { routePattern, pageOpened, resetPageOpened, ANALYTICS_EVENTS } from "./analytics";

describe("routePattern", () => {
  test("a known page keeps its name", () => {
    expect(routePattern("/home")).toBe("/home");
    expect(routePattern("/play-with-coach")).toBe("/play-with-coach");
    expect(routePattern("/training/prescribed")).toBe("/training/prescribed");
  });

  test("the root is the root", () => {
    expect(routePattern("/")).toBe("/");
    expect(routePattern("")).toBe("/");
  });

  test("a game id never leaves the browser", () => {
    expect(routePattern("/game/93caa134-87b8-488a-8f51-4bd48ed82b1b")).toBe("/game/:id");
  });

  test("a class invitation token never leaves the browser", () => {
    expect(routePattern("/class/9f3b2a7c1d/reflect")).toBe("/class/:id/reflect");
  });

  test("a query string and a hash are dropped whole", () => {
    // A password-reset token lives here.
    expect(routePattern("/reset-password?token=secret-value")).toBe("/reset-password");
    expect(routePattern("/home?weakness=current#top")).toBe("/home");
  });

  test("anything the route table does not know becomes an id", () => {
    expect(routePattern("/profile/somebodysname")).toBe("/:id/:id");
    expect(routePattern("/openings/1e4-sicilian")).toBe("/openings/:id");
  });

  test("a path is never recorded raw, whatever is in it", () => {
    const nasty = [
      "/game/93caa134-87b8-488a-8f51-4bd48ed82b1b",
      "/class/tok3n/reflect",
      "/reset-password?token=abc",
      "/student/user_8cbc49c577a6",
    ];
    for (const p of nasty) {
      const got = routePattern(p);
      expect(got).not.toMatch(/[0-9]/);
      expect(got).not.toContain("?");
      expect(got).not.toContain("user_");
    }
  });
});

describe("pageOpened", () => {
  let posted;

  beforeEach(() => {
    posted = [];
    resetPageOpened();
    jest.useFakeTimers();
    global.fetch = jest.fn((url, init) => {
      posted.push({ url, body: JSON.parse(init.body) });
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ stored: 1 }) });
    });
  });

  afterEach(() => {
    jest.useRealTimers();
    delete global.fetch;
  });

  const sent = () => posted.flatMap((p) => p.body.events);

  test("opening a page records it, with the route as the path", () => {
    pageOpened("/home");
    jest.runOnlyPendingTimers();
    const events = sent();
    expect(events).toHaveLength(1);
    expect(events[0].event).toBe(ANALYTICS_EVENTS.PAGE_OPENED);
    expect(events[0].props.path).toBe("/home");
  });

  test("the same page twice in a row is one page view", () => {
    // React Router re-renders on things other than a route change; two rows
    // for one visit would make every page look twice as popular as it is.
    pageOpened("/home");
    pageOpened("/home");
    jest.runOnlyPendingTimers();
    expect(sent()).toHaveLength(1);
  });

  test("going somewhere and coming back is two page views", () => {
    pageOpened("/home");
    pageOpened("/lab");
    pageOpened("/home");
    jest.runOnlyPendingTimers();
    expect(sent().map((e) => e.props.path)).toEqual(["/home", "/lab", "/home"]);
  });

  test("two different games are one path, so no id is stored", () => {
    pageOpened("/game/aaaaaaaa-1111-2222-3333-444444444444");
    pageOpened("/game/bbbbbbbb-5555-6666-7777-888888888888");
    jest.runOnlyPendingTimers();
    const paths = sent().map((e) => e.props.path);
    // The second is a different game but the same page, so the de-duplication
    // drops it. Both would have been "/game/:id".
    expect(paths).toEqual(["/game/:id"]);
  });

  test("a page view never blocks on the network", () => {
    // Nothing is sent until the batch timer fires, so a render never waits.
    pageOpened("/home");
    expect(global.fetch).not.toHaveBeenCalled();
    jest.runOnlyPendingTimers();
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  test("a failing network never reaches the caller", () => {
    global.fetch = jest.fn(() => {
      throw new Error("offline");
    });
    expect(() => {
      pageOpened("/lab");
      jest.runOnlyPendingTimers();
    }).not.toThrow();
  });
});
