import { act } from "react";
import { createRoot } from "react-dom/client";
import ActivationHub from "./ActivationHub";
import Onboarding from "./Onboarding";

// 91 tests in one file. Alone the slowest takes about 1.3 s, but in a full
// parallel run the machine stalls now and then and a test passes jest's 5 s
// default, a different test each time (22 Dec 2026). No test here waits on a
// page timer: the level step's 3 s fallback only runs when the save hangs, and
// the one test that hangs it never presses that button. So a longer limit hides
// no page bug.
jest.setTimeout(30000);

const mockNavigate = jest.fn();
const mockTrack = jest.fn();

let mockCameFrom;
let mockSearch = "";
jest.mock("react-router-dom", () => ({
  useNavigate: () => mockNavigate,
  useLocation: () => ({ state: mockCameFrom ? { from: mockCameFrom } : null, search: mockSearch }),
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: new Proxy({}, { get: (_, name) => String(name).toLowerCase() }),
  track: (...args) => mockTrack(...args),
}), { virtual: true });
// The real board needs a layout engine. This one plays a move when pressed.
jest.mock("@/components/LichessBoard", () => (props) => (
  <button
    data-testid="board"
    data-fen={props.fen}
    data-side={props.orientation}
    data-arrows={JSON.stringify(props.arrows || [])}
    onClick={() => {
      if (props.onMove) props.onMove({ san: "exf4", from: "e3", to: "f4" });
      if (props.onSquareClick) props.onSquareClick("d4");
    }}
  />
), { virtual: true });
jest.mock("@/components/room/roomSound", () => ({ woodClick: () => {} }), { virtual: true });

const NOTICE = { item_id: "n1", task: "concept_discrimination", moment: "notice", fen: "n-fen",
  side_to_move: "white", prompt: "Can you win material with a knight fork here?", context_move: "" };
const MOVE = { item_id: "m1", task: "board_move", moment: "move", fen: "m-fen",
  side_to_move: "white", prompt: "Your move.", context_move: "" };
const REPLY = { item_id: "r1", task: "opponent_reply", moment: "reply", fen: "r-fen",
  side_to_move: "black", prompt: "You played Nxc6. What is the opponent's strongest reply?", context_move: "b4c6" };

const GUESS = { topic_key: "piece_safety", title: "Keeping your pieces safe", what_to_do: "Ask whether they can take it.", first_guess: true, practice: null };
const DISCOVERY = {
  praise: null,
  moment: {
    item_id: "fd1", moment: "reply", you_are: "white", move_number: 4, san: "Ng5",
    played: { fen: "after-fen", uci: "f3g5" },
    ideas: [{ id: "attack:f7", label: "Attack the pawn on f7", reply: "Right, it does." },
      { id: "forgot", label: "I don’t remember", reply: "That’s fine." }],
    prompt: "What can they play?", fen: "after-fen", side_to_move: "black", context_move: "f3g5",
  },
  objective: GUESS,
};

// The waiting page's steps are published text: no digits, no number words.
const NUMBERS = /\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|hundred|several|dozen)\b/i;
const stepsHaveNoNumbers = () =>
  expect(document.querySelector('[data-testid="reading-steps"]').textContent).not.toMatch(NUMBERS);

describe("the first lesson", () => {
  let container;
  let root;
  let server;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockNavigate.mockReset();
    mockCameFrom = null;
    mockSearch = "";
    mockTrack.mockReset();
    window.localStorage.clear();
    window.sessionStorage.clear();
    server = {
      "/onboarding/status": { needs_onboarding: true },
      "/auth/me": { user_id: "u1" },
      "/diagnostic/probe/next": [{ item: NOTICE }, { item: MOVE }, { item: REPLY }, { item: null }],
      "/diagnostic/probe/answer": { verdict: "correct", explanation: "PROVED REASON.", answer_move: "e3f4" },
      "/settings/link-account": { assessed_rating: 1210 },
      "/import-games": { imported: 12, total_found: 12 },
      "/journey/first-aha": { game_id: "game_123", was_loss: true },
      "/games/game_123/analysis-status": { status: "pending" },
      "/settings/profile": { message: "saved" },
      "/onboarding/first-discovery/game_123": DISCOVERY,
      "/onboarding/first-discovery/game_123/answer": { verdict: "correct", explanation: "PROVED MOMENT.", answer_move: "e7g5" },
    };
    global.fetch = jest.fn((url, options = {}) => {
      const path = String(url).replace("https://api.test/api", "").split("?")[0];
      let body = server[path];
      if (Array.isArray(body)) body = body.length > 1 ? body.shift() : body[0];
      if (typeof body === "function") body = body(options);
      if (body === undefined || body.detail) {
        return Promise.resolve({ ok: false, status: body?.status || 500, json: () => Promise.resolve(body || {}) });
      }
      if (body.hang) {
        return new Promise((_, reject) => {
          options.signal?.addEventListener("abort", () => reject(new Error("aborted")));
        });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
    });
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  const flush = () => act(async () => {
    for (let i = 0; i < 5; i += 1) await new Promise((r) => setTimeout(r, 0));
  });
  const open = async (page = <ActivationHub />) => { act(() => root.render(page)); await flush(); };
  const reopen = async (page) => {
    act(() => root.unmount());
    root = createRoot(container);
    await open(page);
  };
  const el = (id) => container.querySelector(`[data-testid="${id}"]`);
  const click = async (id) => {
    act(() => { el(id).dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    await flush();
  };
  const type = (id, value) => act(() => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set.call(el(id), value);
    el(id).dispatchEvent(new Event("input", { bubbles: true }));
  });
  const calls = (path) => global.fetch.mock.calls.filter(([url]) => String(url).includes(path));
  const bodies = (path) => calls(path).map(([, o]) => JSON.parse(o.body));
  // The save on the way out, which is the one that finishes onboarding.
  const finished = () => calls("/settings/profile").filter(([, o]) => !JSON.parse(o.body).still_in_lesson);
  const finishedWith = () => JSON.parse(finished()[0][1].body);
  const text = () => container.textContent;

  const toMoments = async (level = null) => {
    await open();
    await click("meet-start");
    await click("hub-motivation-get_stronger");
    await click("why-continue");
    if (level) await click(`hub-level-${level}`);
    await click("level-continue");
  };
  const toConnect = async () => { await toMoments(); await click("moment-enough"); };
  const connect = async () => { type("chesscom-input", "ExamplePlayer"); await click("connect-submit"); };

  // ── a connect that was interrupted ────────────────────────────────────

  describe("a student whose name is already linked", () => {
    const halfConnected = () => {
      server["/auth/me"] = { user_id: "u1", chess_com_username: "ExamplePlayer" };
      server["/onboarding/status"] = { needs_onboarding: true, reason: "lesson_never_started" };
    };

    test("never sees the connect form again, and resumes the reading", async () => {
      halfConnected();
      await open();
      expect(el("scene-connect")).toBeNull();
      expect(el("scene-reading")).not.toBeNull();
      expect(calls("/journey/first-aha")).toHaveLength(1);
      expect(text()).not.toContain("Chess.com");
    });

    test("asks for the name only when there is no game of theirs to read", async () => {
      halfConnected();
      server["/journey/first-aha"] = { game_id: null };
      await open();
      expect(el("scene-connect")).not.toBeNull();
    });

    test("a failed pick still never dead-ends on a blank page", async () => {
      halfConnected();
      delete server["/journey/first-aha"];          // 500
      await open();
      expect(el("scene-connect")).not.toBeNull();
    });

    test("re-submitting the same name resumes instead of starting over", async () => {
      halfConnected();
      server["/journey/first-aha"] = { game_id: null };
      await open();
      server["/journey/first-aha"] = { game_id: "game_123", was_loss: true };
      await connect();
      expect(el("scene-reading")).not.toBeNull();
    });

    test("a different name still works", async () => {
      halfConnected();
      server["/journey/first-aha"] = { game_id: null };
      await open();
      server["/journey/first-aha"] = { game_id: "game_123", was_loss: true };
      type("lichess-input", "SomebodyElse");
      await click("connect-submit");
      expect(bodies("/settings/link-account")[0]).toEqual({ platform: "lichess", username: "somebodyelse" });   // lichess names are lowercase
      expect(el("scene-reading")).not.toBeNull();
    });

    test("the wait is not timed while there is no game yet", async () => {
      // The resume scene renders the same waiting page with no game. Nothing
      // is being read, so neither end of the button wait may be recorded.
      halfConnected();
      server["/journey/first-aha"] = { game_id: null };
      // If the page ever asked about a game it does not have, this is the
      // answer it would get. Nothing may ask, so nothing may be timed.
      server["/games/null/analysis-status"] = { status: "analyzed" };
      await open();
      expect(calls("/games/null/analysis-status")).toHaveLength(0);
      const names = mockTrack.mock.calls.map(([e]) => e);
      expect(names).not.toContain("onboarding_first_game_offered");
      expect(names).not.toContain("onboarding_first_game_opened");
    });

    test("the pick counts in the funnel, the same as a first-time connect", async () => {
      halfConnected();
      await open();
      expect(mockTrack.mock.calls.map(([name]) => name)).toContain("funnel_first_aha");
    });
  });

  // ── the order ─────────────────────────────────────────────────────────

  test("opens on the coach, and does not ask for an account there", async () => {
    await open();
    expect(text()).toContain("I’m your new chess coach");
    expect(text()).not.toMatch(/Chess\.com|Lichess|connect/i);
  });

  test("asks what they would change, and never which part of chess", async () => {
    await open();
    await click("meet-start");
    expect(text()).toContain("What would you most like to change about your chess?");
    expect(text()).not.toMatch(/tactic|opening|endgame/i);
  });

  test("the reply to their answer does not promise it changes the coaching", async () => {
    await open();
    await click("meet-start");
    await click("hub-motivation-lose_winning_games");
    expect(el("motivation-reply").textContent).toContain("Show me how you think");
    expect(el("motivation-reply").textContent).not.toMatch(/i’ll|i will|focus|work on|plan/i);
  });

  test("they can say nothing and still go on", async () => {
    await open();
    await click("meet-start");
    await click("why-continue");
    expect(el("scene-level")).not.toBeNull();
    expect(el("level-continue").textContent).toBe("I’d rather not say");
    await click("level-continue");
    expect(el("scene-moments")).not.toBeNull();
  });

  test("they can go back and change an answer", async () => {
    await toConnect();
    await click("hub-back");
    expect(el("hub-motivation-get_stronger").getAttribute("aria-pressed")).toBe("true");
  });

  // ── the positions ─────────────────────────────────────────────────────

  test("a notice question says what it is about, from the server", async () => {
    server["/diagnostic/probe/next"] = [{ item: { ...NOTICE, item_id: "n9", prompt: "Can you checkmate in one move here?",
      note: "Checkmate means the king is attacked and has no way out." } }, { item: null }];
    await toMoments();
    expect(el("moment-note").textContent).toBe("Checkmate means the king is attacked and has no way out.");
    expect(text()).not.toContain("A fork is");
  });

  test("an older response with no note keeps the fork line", async () => {
    await toMoments();
    expect(el("moment-note").textContent).toContain("A fork is one piece attacking two things at once.");
  });

  test("three positions, each explained only after it is answered", async () => {
    await toMoments();
    expect(text()).toContain("What do you notice?");
    expect(text()).not.toContain("PROVED REASON");
    await click("moment-yes");
    expect(text()).toContain("PROVED REASON.");
    await click("moment-next");
    expect(text()).toContain("What would you play?");
    await click("board");
    expect(text()).toContain("PROVED REASON.");
    await click("moment-next");
    expect(text()).toContain("What will they play back?");
    await click("board");
    expect(el("moment-next").textContent).toBe("Continue");
    await click("moment-next");
    expect(el("scene-connect")).not.toBeNull();

    expect(bodies("/probe/answer").map((b) => b.context)).toEqual(Array(3).fill("first_lesson"));
    expect(bodies("/probe/answer").map((b) => b.answer)).toEqual(["yes", "exf4", "exf4"]);
  });

  test("the mute button is in the page, so the floating one cannot cover Skip", async () => {
    await toMoments();
    expect(el("sound-toggle")).not.toBeNull();
    expect(el("hub-skip")).not.toBeNull();
  });

  test("no arrow gives a position away", async () => {
    await toMoments();
    expect(el("board").dataset.arrows).toBe("[]");
    await click("moment-yes");
    expect(el("board").dataset.arrows).toContain('"e3","f4","green"');
    await click("moment-next");
    expect(el("board").dataset.arrows).toBe("[]");
    await click("board");
    await click("moment-next");
    // "You played Nxc6" — the arrow is the move the question already names.
    expect(el("board").dataset.arrows).toBe('[["b4","c6","blue"]]');
  });

  test("the student sits at the bottom, even when the opponent is to move", async () => {
    server["/diagnostic/probe/next"] = [{ item: REPLY }];
    await toMoments();
    expect(el("board").dataset.side).toBe("white");
    expect(text()).toContain("You played Nxc6");
  });

  test("a wrong answer is never called a mistake, and not sure is fine", async () => {
    server["/diagnostic/probe/answer"] = [
      { verdict: "incorrect", explanation: "X." }, { verdict: "skipped", explanation: "Y." },
    ];
    await toMoments();
    await click("moment-no");
    expect(text()).toContain("Not quite. Here’s what I see.");
    expect(text()).not.toMatch(/wrong|mistake|incorrect|failed/i);
    await click("moment-next");
    await click("moment-unsure");
    expect(text()).toContain("That’s fine.");
  });

  test("positions that cannot be loaded never stop the lesson", async () => {
    server["/diagnostic/probe/next"] = undefined;
    await toMoments();
    expect(el("scene-connect")).not.toBeNull();
  });

  test("an answer that could not be sent can be given again", async () => {
    const good = server["/diagnostic/probe/answer"];
    server["/diagnostic/probe/answer"] = { detail: "down" };
    await toMoments();
    await click("moment-yes");
    expect(text()).toContain("I didn’t catch that");
    server["/diagnostic/probe/answer"] = good;
    await click("moment-yes");
    expect(text()).toContain("PROVED REASON.");
  });

  // ── their games ───────────────────────────────────────────────────────

  test("one name is enough: checked by our server, then imported, then read", async () => {
    await toConnect();
    expect(el("connect-submit").disabled).toBe(true);
    await connect();

    expect(bodies("/settings/link-account")).toEqual([{ platform: "chess.com", username: "exampleplayer" }]);
    expect(bodies("/import-games")).toEqual([{ platform: "chess.com", username: "exampleplayer" }]);
    expect(global.fetch.mock.calls.some(([url]) => /api\.chess\.com|lichess\.org/.test(url))).toBe(false);
    expect(mockTrack).toHaveBeenCalledWith("funnel_import_done", {
      source: "onboarding", status: "new_games", total_items: 12,
    });
    expect(text()).toContain("I have your recent games.");
    stepsHaveNoNumbers();
    expect(text()).toContain("your most recent loss");
    // Still reading, so not finished.
    expect(finished()).toHaveLength(0);
  });

  test("both accounts are imported when both are given", async () => {
    server["/import-games"] = (o) => ({ imported: 2, total_found: JSON.parse(o.body).platform === "lichess" ? 5 : 3 });
    await toConnect();
    type("lichess-input", "LichessPlayer");
    await connect();
    expect(bodies("/import-games")).toEqual([
      { platform: "chess.com", username: "exampleplayer" },
      { platform: "lichess", username: "lichessplayer" },
    ]);
    expect(text()).toContain("I have your recent games.");
    stepsHaveNoNumbers();
  });

  test("a name the server rejects says so and goes nowhere", async () => {
    server["/settings/link-account"] = { detail: "Chess.com username not found" };
    await toConnect();
    await connect();
    expect(el("connect-problem").textContent).toBe("Chess.com username not found");
    expect(calls("/import-games")).toHaveLength(0);
    expect(el("chesscom-input").disabled).toBe(false);
  });

  test("a saved name we know is dead is said plainly before anything is tried", async () => {
    // One real student sat with "p" saved: the form filled itself in, called
    // the name checked, skipped the check and failed at the import, which told
    // them nothing. Requirement 1 of ad's three.
    server["/auth/me"] = { user_id: "u1", chess_com_username: "p", dead_links: ["chess.com"] };
    await open(<Onboarding />);
    expect(el("connect-dead-name").textContent).toBe(
      "I couldn\u2019t find your Chess.com account. Please check the spelling and give me the right name.");
    // Nothing has run yet.
    expect(calls("/settings/link-account")).toHaveLength(0);
    expect(calls("/import-games")).toHaveLength(0);
  });

  test("a saved name we know is dead is checked again, not treated as linked", async () => {
    server["/auth/me"] = { user_id: "u1", chess_com_username: "p", dead_links: ["chess.com"] };
    await open(<Onboarding />);
    // Submitted as it comes back, without retyping: that is the case that
    // used to skip the check.
    await click("connect-submit");
    // The whole bug: a stored name used to skip the check entirely.
    expect(bodies("/settings/link-account")).toEqual([
      { platform: "chess.com", username: "p" },
    ]);
  });

  test("one site importing while the other name is dead is a success with a note", async () => {
    // Requirement 2. The student used to see only "I couldn't get any games
    // for u on Lichess", with no sign their Chess.com games had just arrived.
    server["/auth/me"] = {
      user_id: "u1", chess_com_username: "exampleplayer",
      lichess_username: "u", dead_links: ["lichess"],
    };
    server["/import-games"] = (o) =>
      JSON.parse(o.body).platform === "lichess"
        ? { detail: "Could not fetch Lichess games", status: 400 }
        : { imported: 4, total_found: 4 };
    await open(<Onboarding />);
    // Submitted as the form comes back, with both saved names already in it.
    await click("connect-submit");
    expect(el("connect-problem")).toBeNull();
    // Shown on the scene they land on, not on the form that just left.
    expect(el("connect-note").textContent).toBe(
      "I couldn\u2019t find your Lichess account, so I\u2019ve used your other games. You can fix that name in Settings.");
    expect(text()).toContain("I have your recent games.");
    stepsHaveNoNumbers();
  });

  test("both sites failing is still a failure", async () => {
    server["/import-games"] = { detail: "Could not fetch", status: 400 };
    await toConnect();
    await connect();
    expect(el("connect-problem").textContent).toContain("Check the spelling");
    expect(finished()).toHaveLength(0);
  });

  test("a name Chess.com does not have is refused in the server's own words", async () => {
    // What a real student sees now. The name is never saved, so no coaching
    // surface is left waiting on games that can never arrive.
    server["/settings/link-account"] = {
      detail: "We can't find that name on Chess.com. Please check the spelling and try again.",
      status: 404,
    };
    await toConnect();
    await connect();
    expect(el("connect-problem").textContent).toBe(
      "We can't find that name on Chess.com. Please check the spelling and try again.");
    expect(calls("/import-games")).toHaveLength(0);
    expect(el("chesscom-input").disabled).toBe(false);
  });

  test("when Chess.com is down the name is kept and nobody is told to check their spelling", async () => {
    // The server saved the name and said it could not confirm it. Going on to
    // the import would fail on the same outage and blame the spelling of a
    // name that is correct.
    server["/settings/link-account"] = {
      platform_unavailable: true,
      message: "Chess.com isn't answering right now. We've saved your name and we'll try again shortly.",
    };
    await toConnect();
    await connect();
    expect(el("connect-problem").textContent).toBe(
      "Chess.com isn't answering right now. We've saved your name and we'll try again shortly.");
    expect(el("connect-problem").textContent).not.toMatch(/spelling/);
    expect(calls("/import-games")).toHaveLength(0);
  });

  test("a failed import is shown, can be retried, and finishes nothing", async () => {
    server["/import-games"] = { detail: "Chess.com is temporarily unavailable" };
    await toConnect();
    await connect();
    expect(el("connect-problem").textContent).toBe(
      "I couldn’t get any games for “exampleplayer” on Chess.com. Check the spelling, then try again.");
    expect(mockTrack).not.toHaveBeenCalledWith("funnel_import_done", expect.anything());
    expect(finished()).toHaveLength(0);
    server["/import-games"] = { imported: 1, total_found: 1 };
    await click("connect-submit");
    expect(el("scene-reading")).not.toBeNull();
    expect(text()).toContain("I have your most recent game.");
    stepsHaveNoNumbers();
  });

  test("games already here count as a successful import", async () => {
    server["/import-games"] = { imported: 0, total_found: 20 };
    await toConnect();
    await connect();
    expect(mockTrack).toHaveBeenCalledWith("funnel_import_done", {
      source: "onboarding", status: "already_current", total_items: 0,
    });
    expect(el("scene-reading")).not.toBeNull();
  });

  test("never claims more games than the import keeps", async () => {
    server["/import-games"] = { imported: 30, total_found: 60 };
    await toConnect();
    await connect();
    expect(text()).toContain("I have your recent games.");
    stepsHaveNoNumbers();
  });

  test("an account with no games says so instead of pretending to read", async () => {
    server["/import-games"] = { imported: 0, total_found: 0 };
    await toConnect();
    await connect();
    expect(el("connect-problem").textContent).toMatch(/no games/);
    expect(el("scene-reading")).toBeNull();
  });

  test("a saved account comes back filled in and is not checked again", async () => {
    server["/auth/me"] = { user_id: "u1", chess_com_username: "SavedPlayer" };
    await open(<Onboarding />);
    expect(el("chesscom-input").value).toBe("SavedPlayer");
    await click("connect-submit");
    expect(calls("/settings/link-account")).toHaveLength(0);
    expect(bodies("/import-games")).toEqual([{ platform: "chess.com", username: "savedplayer" }]);
  });

  // ── connecting is never a wall ────────────────────────────────────────

  test("the account step can always be passed, and both doors open without one", async () => {
    await toConnect();
    await click("hub-no-account");
    await click("hub-self-level-plays_regularly");
    await click("hub-diagnostic");
    expect(mockNavigate).toHaveBeenCalledWith("/diagnostic", { state: { fromActivationHub: true } });
    expect(finishedWith()).toEqual(expect.objectContaining({
      player_motivation: "get_stronger", self_assessed_level: "plays_regularly",
    }));
    expect(calls("/import-games")).toHaveLength(0);
  });

  test("the level question is optional, and no door waits for the save", async () => {
    server["/settings/profile"] = { hang: true };
    await toConnect();
    await click("hub-no-account");
    await click("hub-play");
    expect(mockNavigate).toHaveBeenCalledWith("/play-with-coach", { state: { fromActivationHub: true } });
    expect(finishedWith().self_assessed_level).toBeNull();
    expect(finished()[0][1].keepalive).toBe(true);
  });

  test("skipping gives a student the game they asked for", async () => {
    mockCameFrom = "/play-with-coach?color=black";
    await open();
    await click("hub-skip");
    expect(mockNavigate).toHaveBeenCalledWith("/play-with-coach?color=black", { state: { fromActivationHub: true } });
  });

  test("any other page they were on its way to still becomes home", async () => {
    mockCameFrom = "/progress";
    await open();
    await click("hub-skip");
    expect(mockNavigate).toHaveBeenCalledWith("/home", { state: { fromActivationHub: true } });
  });

  test("skipping goes home and is not asked again", async () => {
    await open();
    await click("hub-skip");
    expect(mockNavigate).toHaveBeenCalledWith("/home", { state: { fromActivationHub: true } });
    expect(finished()).toHaveLength(1);
    expect(mockTrack).toHaveBeenCalledWith("onboarding_intro_skipped", { state: "meet" });
  });

  // ── reading, in the queue's own words ─────────────────────────────────

  test("never shows a percentage, and offers the game only once it is read", async () => {
    await toConnect();
    await connect();
    expect(text()).toContain("It’s waiting its turn.");
    expect(text()).not.toMatch(/%/);
    expect(el("open-first-game")).toBeNull();

    server["/games/game_123/analysis-status"] = { status: "analyzed" };
    await reopen(<ActivationHub />);
    expect(text()).toContain("I’ve read your first game.");
    await click("open-first-game");
    await click("idea-forgot");
    await click("idea-next");
    await click("board");
    await click("discovery-next");
    await click("objective-game");
    expect(mockNavigate).toHaveBeenCalledWith("/game/game_123", { state: { fromActivationHub: true } });
    expect(finishedWith()).toEqual(expect.objectContaining({
      player_motivation: "get_stronger", detected_rating: 1210, detected_platform: "chess.com",
    }));
  });

  test("a game that could not be read says so and offers another way", async () => {
    server["/games/game_123/analysis-status"] = { status: "failed" };
    await toConnect();
    await connect();
    expect(text()).toContain("I couldn’t read that game.");
    await click("reading-start");
    expect(el("scene-start")).not.toBeNull();
  });

  // ── the first discovery ───────────────────────────────────────────────

  const toDiscovery = async () => {
    server["/games/game_123/analysis-status"] = { status: "analyzed" };
    await toConnect();
    await connect();
    await click("open-first-game");
  };
  const toLookAgain = async (idea = "idea-attack:f7") => {
    await toDiscovery();
    await click(idea);
    await click("idea-next");
  };

  test("asks what they meant before showing anything", async () => {
    await toDiscovery();
    expect(text()).toContain("What were you going for?");
    expect(text()).toContain("On move 4, you played Ng5.");
    expect(el("idea-next")).toBeNull();
    expect(text()).not.toContain("PROVED MOMENT");
    await click("idea-attack:f7");
    expect(el("idea-reply").textContent).toBe("Right, it does.");
  });

  test("then they look again, and are told only after they answer", async () => {
    await toLookAgain();
    expect(el("board").dataset.side).toBe("white");            // still their side of the board
    expect(el("board").dataset.arrows).toBe('[["f3","g5","blue"]]');
    expect(text()).not.toContain("PROVED MOMENT");
    await click("board");
    expect(text()).toContain("PROVED MOMENT.");
    expect(bodies("/answer").pop()).toEqual({ idea: "attack:f7", answer: "exf4" });
  });

  test("not knowing is an answer", async () => {
    await toLookAgain("idea-forgot");
    await click("moment-unsure");
    expect(bodies("/answer").pop()).toEqual({ idea: "forgot", answer: "" });
    expect(el("discovery-next")).not.toBeNull();
  });

  test("an answer that is lost can be given again", async () => {
    await toLookAgain();
    const good = server["/onboarding/first-discovery/game_123/answer"];
    server["/onboarding/first-discovery/game_123/answer"] = { detail: "down" };
    await click("board");
    expect(text()).toContain("I didn’t catch that");
    server["/onboarding/first-discovery/game_123/answer"] = good;
    await click("board");
    expect(text()).toContain("PROVED MOMENT.");
  });

  test("praise is shown only when there is some", async () => {
    await toDiscovery();
    expect(el("discovery-praise")).toBeNull();
    server["/onboarding/first-discovery/game_123"] = { ...DISCOVERY, praise: "You found Qe2." };
    await reopen(<ActivationHub />);
    expect(el("discovery-praise").textContent).toContain("You found Qe2.");
  });

  test("a game with nothing proved says so, and never that it was clean", async () => {
    server["/onboarding/first-discovery/game_123"] = { praise: null, moment: null, objective: null };
    await toDiscovery();
    expect(text()).toContain("I only show you what I’m sure of");
    expect(text()).not.toMatch(/no mistake|well played|clean|perfect/i);
    await click("discovery-next");
    expect(text()).toContain("One game isn’t enough for me to say");
    expect(el("objective-card")).toBeNull();
  });

  test("if it cannot be loaded, they still get their game", async () => {
    server["/onboarding/first-discovery/game_123"] = { detail: "down" };
    await toDiscovery();
    expect(mockNavigate).toHaveBeenCalledWith("/game/game_123", { state: { fromActivationHub: true } });
  });

  // ── the first objective ───────────────────────────────────────────────

  const toObjective = async () => {
    await toLookAgain();
    await click("board");
    await click("discovery-next");
  };

  test("one thing, called a guess, with what they said they want", async () => {
    await toObjective();
    expect(el("objective-card").textContent).toContain("Keeping your pieces safe");
    expect(el("objective-why").textContent).toContain("my first guess, not a verdict");
    expect(el("objective-wanted").textContent).toContain("I want to become a stronger player.");
    expect(el("objective-practise")).toBeNull();               // nothing to practise, no button
  });

  test("an objective from their games is not called a guess", async () => {
    server["/onboarding/first-discovery/game_123"] = { ...DISCOVERY, objective: { ...GUESS, first_guess: false } };
    await toObjective();
    expect(el("objective-why").textContent).not.toContain("guess");
  });

  test("practice opens the practice for that objective", async () => {
    server["/onboarding/first-discovery/game_123"] = {
      ...DISCOVERY, objective: { ...GUESS, practice: { href: "/training/pattern/piece_safety", label: "Practise this" } },
    };
    await toObjective();
    await click("objective-practise");
    expect(mockNavigate).toHaveBeenCalledWith("/training/pattern/piece_safety", { state: { fromActivationHub: true } });
    expect(finished()).toHaveLength(1);
  });

  test("a student who said nothing is not told they did", async () => {
    await open();
    await click("meet-games");
    await connect();
    server["/games/game_123/analysis-status"] = { status: "analyzed" };
    await reopen(<ActivationHub />);
    await click("open-first-game");
    await click("idea-forgot");
    await click("idea-next");
    await click("board");
    await click("discovery-next");
    expect(el("objective-wanted")).toBeNull();
  });

  test("what they want is kept at once, without finishing onboarding", async () => {
    await toMoments();
    const last = bodies("/settings/profile").pop();
    expect(last).toMatchObject({ player_motivation: "get_stronger", still_in_lesson: true });
    expect(finished()).toEqual([]);
  });

  // ── leaving and coming back ───────────────────────────────────────────

  test("comes back to the same scene with the same answer", async () => {
    await toConnect();
    await reopen(<ActivationHub />);
    expect(el("scene-connect")).not.toBeNull();
    expect(mockTrack).toHaveBeenCalledWith("onboarding_started", { source: "welcome", resumed: true });
  });

  const readAlready = { needs_onboarding: true, reason: "lesson_in_progress",
    lesson: { scene: "reading", game_id: "game_123", was_loss: true, found: 12, motivation: "get_stronger" } };

  test("another device carries on at the same scene", async () => {
    await toConnect();
    await connect();
    const kept = bodies("/settings/profile").pop();
    expect(kept.still_in_lesson).toBe(true);
    expect(kept.first_lesson).toMatchObject({ scene: "reading", game_id: "game_123", was_loss: true, found: 12 });

    window.localStorage.clear();   // the other device has none of this
    window.sessionStorage.clear();
    mockTrack.mockReset();
    server["/onboarding/status"] = { ...readAlready, lesson: { ...kept.first_lesson, motivation: "get_stronger" } };
    server["/games/game_123/analysis-status"] = { status: "analyzed" };
    await reopen(<ActivationHub />);
    expect(text()).toContain("I’ve read your first game");
    expect(mockTrack).toHaveBeenCalledWith("onboarding_return_visit", { state: "reading" });
    await click("open-first-game");
    await click("idea-forgot");
    await click("idea-next");
    await click("moment-unsure");
    await click("discovery-next");
    expect(text()).toContain("I want to become a stronger player");
  });

  test("the account knows better than a device that was left behind", async () => {
    await toMoments();             // this phone stopped at the positions
    server["/onboarding/status"] = {                 // and they went on, on a laptop
      ...readAlready, lesson: { ...readAlready.lesson, at: Date.now() + 1000 },
    };
    await reopen(<ActivationHub />);
    expect(el("scene-reading")).not.toBeNull();
  });

  test("a device that got further than the account was told is believed", async () => {
    await toConnect();             // the last save never arrived
    server["/onboarding/status"] = { needs_onboarding: true, lesson: { scene: "moments", at: 1000 } };
    await reopen(<ActivationHub />);
    expect(el("scene-connect")).not.toBeNull();
  });

  test("a reload is not a return visit; a new sitting is", async () => {
    const visits = () => mockTrack.mock.calls.filter(([e]) => e === "onboarding_return_visit").length;
    await toConnect();
    await reopen(<ActivationHub />);
    expect(visits()).toBe(0);
    window.sessionStorage.clear();
    await reopen(<ActivationHub />);
    expect(visits()).toBe(1);
  });

  test("a brand-new student is not a return visit", async () => {
    await open();
    expect(mockTrack).not.toHaveBeenCalledWith("onboarding_return_visit", expect.anything());
  });

  test("waiting started from /onboarding carries on at /welcome", async () => {
    server["/onboarding/status"] = { needs_onboarding: false };
    await open(<Onboarding />);
    await connect();
    expect(mockNavigate).toHaveBeenCalledWith("/welcome", { replace: true });
    await reopen(<ActivationHub />);
    expect(el("scene-reading")).not.toBeNull();
  });

  test("a look at /onboarding does not lose a game being read", async () => {
    await toConnect();
    await connect();
    const saves = calls("/settings/profile").length;
    await reopen(<Onboarding />);
    expect(el("scene-connect")).not.toBeNull();
    expect(calls("/settings/profile").length).toBe(saves);
    await reopen(<ActivationHub />);
    expect(el("scene-reading")).not.toBeNull();
  });

  // ── a long wait on a phone ────────────────────────────────────────────

  const wake = async () => { act(() => { document.dispatchEvent(new Event("visibilitychange")); }); await flush(); };
  const asked = () => calls("/analysis-status").length;

  test("unlocking the phone asks at once, even if the last question froze", async () => {
    await toConnect();
    server["/games/game_123/analysis-status"] = { hang: true };
    await connect();
    expect(asked()).toBe(1);
    server["/games/game_123/analysis-status"] = { status: "analyzed" };
    await wake();
    expect(asked()).toBe(2);
    expect(text()).toContain("I’ve read your first game");
  });

  test("a question that never ends is given up on", async () => {
    await toConnect();
    const timers = jest.spyOn(global, "setTimeout");
    server["/games/game_123/analysis-status"] = { hang: true };
    await connect();
    const giveUp = timers.mock.calls.find(([, ms]) => ms === 12000)[0];
    const polls = () => timers.mock.calls.filter(([, ms]) => ms === 2000).length;
    expect(polls()).toBe(0);
    act(() => giveUp());
    await flush();
    expect(polls()).toBe(1);       // it will ask again
    timers.mockRestore();
  });

  test("a sign-in that ran out while waiting is asked for again", async () => {
    await toConnect();
    await connect();
    mockNavigate.mockReset();
    server["/games/game_123/analysis-status"] = { detail: "Not authenticated", status: 401 };
    await wake();
    expect(mockNavigate).toHaveBeenCalledWith("/login?redirect_to=%2Fwelcome", { replace: true });
    expect(window.sessionStorage.getItem("post_auth_redirect")).toBe("/welcome");
  });

  test("signed out by another device while connecting, they are asked to sign in", async () => {
    await toConnect();
    server["/settings/link-account"] = { detail: "Not authenticated", status: 401 };
    await connect();
    expect(mockNavigate).toHaveBeenCalledWith("/login?redirect_to=%2Fwelcome", { replace: true });
    expect(window.sessionStorage.getItem("post_auth_redirect")).toBe("/welcome");
    expect(text()).not.toContain("Not authenticated");
  });

  test("a dropped connection changes nothing on the page", async () => {
    await toConnect();
    await connect();
    server["/games/game_123/analysis-status"] = { status: "processing" };
    await wake();
    server["/games/game_123/analysis-status"] = { detail: "bad gateway", status: 502 };
    await wake();
    expect(text()).toContain("I’m reading it move by move now.");
  });

  // ── both ends of the wait on the button ──────────────────────

  const said = (name) => mockTrack.mock.calls.filter(([e]) => e === name);

  test("the button appearing and the button being pressed are both recorded", async () => {
    await toConnect();
    await connect();
    expect(said("onboarding_first_game_offered")).toHaveLength(0);
    server["/games/game_123/analysis-status"] = { status: "analyzed" };
    await wake();
    const [[, offered]] = said("onboarding_first_game_offered");
    expect(offered.state).toBe("waited");
    expect(typeof offered.waited_ms).toBe("number");
    expect(offered.waited_ms).toBeGreaterThanOrEqual(0);

    expect(said("onboarding_first_game_opened")).toHaveLength(0);
    await click("open-first-game");
    const [[, opened]] = said("onboarding_first_game_opened");
    expect(typeof opened.waited_ms).toBe("number");
    expect(opened.waited_ms).toBeGreaterThanOrEqual(0);
    expect(el("scene-discovery")).not.toBeNull();     // still opens the game
  });

  test("a student who sat through the read is told apart from one who did not", async () => {
    await toConnect();
    await connect();                                   // first reply: pending
    server["/games/game_123/analysis-status"] = { status: "analyzed" };
    await wake();
    expect(said("onboarding_first_game_offered")[0][1].state).toBe("waited");

    mockTrack.mockReset();
    server["/onboarding/status"] = { needs_onboarding: false };
    await reopen(<ActivationHub />);                    // comes back to a read game
    expect(said("onboarding_first_game_offered")[0][1].state).toBe("already_read");
  });

  test("nothing is said while the game is still being read", async () => {
    await toConnect();
    await connect();
    server["/games/game_123/analysis-status"] = { status: "processing" };
    await wake();
    expect(said("onboarding_first_game_offered")).toHaveLength(0);
    expect(said("onboarding_first_game_opened")).toHaveLength(0);
  });

  // ── the moment checked by the quick look, shown before the rest is read ───
  // Brought back 18 Dec (scope FAST_FIRST_WORDS, change 2, Mohit: "Show only").
  // It was dropped on 15 Dec because the full review followed it by about four
  // seconds; the quick look now proves it well before the full read ends.

  const EARLY = {
    item_id: "fd_early", moment: "reply", you_are: "black", move_number: 10,
    san: "Nb4", played: { fen: "after-nb4", uci: "c6b4" },
    ideas: [], prompt: "Now sit on the other side of the board. What can they play?",
    fen: "after-nb4", side_to_move: "white", context_move: "c6b4",
  };

  test("a moment proved before the review is ready is shown, with no move name or number", async () => {
    await toConnect();
    await connect();
    server["/games/game_123/analysis-status"] = { status: "processing", first_moment: EARLY };
    await wake();
    expect(el("reading-first-moment")).not.toBeNull();
    expect(text()).toContain("I’ve already found the moment I want to show you.");
    // No numbers in a student's text: no move name, no move number.
    expect(text()).not.toContain("Nb4");
    expect(text()).not.toContain("move 10");
    // The moment is proved before the full read starts, so the rest really
    // is still being read; the old card said "writing up" because it came
    // after the full read.
    expect(text()).toContain("I’m still reading the rest of this game.");
    expect(text()).not.toContain("writing up the rest");
    const board = el("reading-first-moment").querySelector('[data-testid="board"]');
    expect(board.getAttribute("data-fen")).toBe("after-nb4");
    expect(board.getAttribute("data-side")).toBe("black");
  });

  test("it asks nothing: no question and nothing to answer until the game is read", async () => {
    await toConnect();
    await connect();
    server["/games/game_123/analysis-status"] = { status: "processing", first_moment: EARLY };
    await wake();
    // The prompt the server sent with the moment belongs to the next scene.
    expect(text()).not.toContain("What can they play?");
    expect(el("reading-first-moment").querySelectorAll("button").length).toBe(1);
    expect(el("scene-discovery")).toBeNull();
  });

  test("with nothing proved yet the page says only what the queue says", async () => {
    await toConnect();
    await connect();
    server["/games/game_123/analysis-status"] = { status: "processing" };
    await wake();
    expect(el("reading-first-moment")).toBeNull();
    expect(text()).toContain("I’m reading it move by move now.");
  });

  test("once the whole game is read the waiting moment gives way to the question", async () => {
    await toConnect();
    await connect();
    server["/games/game_123/analysis-status"] = { status: "processing", first_moment: EARLY };
    await wake();
    expect(el("reading-first-moment")).not.toBeNull();
    server["/games/game_123/analysis-status"] = { status: "analyzed" };
    await wake();
    expect(el("reading-first-moment")).toBeNull();
    await click("open-first-game");
    expect(el("scene-discovery")).not.toBeNull();
  });

  test("a game that is gone offers another way to start", async () => {
    await toConnect();
    await connect();
    server["/games/game_123/analysis-status"] = { detail: "Game not found", status: 404 };
    await wake();
    expect(el("reading-start")).not.toBeNull();
  });

  test("five minutes is not called longer than usual; a quarter of an hour is, on any device", async () => {
    const minutes = (n) => ({ ...readAlready, lesson: { ...readAlready.lesson, reading_since: Date.now() - n * 60000 } });
    server["/onboarding/status"] = minutes(5);
    await open();
    expect(text()).not.toContain("longer than usual");
    server["/onboarding/status"] = minutes(15);
    await reopen(<ActivationHub />);
    expect(text()).toContain("longer than usual");
  });

  test("coming back after the game was read carries on, and ends once", async () => {
    await toConnect();
    await connect();
    server["/onboarding/status"] = { needs_onboarding: false };   // a game is analysed now
    server["/games/game_123/analysis-status"] = { status: "analyzed" };
    await reopen(<ActivationHub />);
    await click("open-first-game");
    await reopen(<ActivationHub />);
    expect(el("scene-discovery")).not.toBeNull();
    await click("idea-forgot");
    await click("idea-next");
    await click("moment-unsure");
    await click("discovery-next");
    await reopen(<ActivationHub />);
    expect(el("scene-objective")).not.toBeNull();
    await click("objective-home");
    mockNavigate.mockReset();
    await reopen(<ActivationHub />);
    expect(mockNavigate).toHaveBeenCalledWith("/home", { replace: true });
  });

  test("a student who has finished is sent home and shown nothing", async () => {
    server["/onboarding/status"] = { needs_onboarding: false };
    await open();
    expect(mockNavigate).toHaveBeenCalledWith("/home", { replace: true });
    expect(text()).toBe("");
  });

  test("another student on the same computer starts from the beginning", async () => {
    await toConnect();
    server["/auth/me"] = { user_id: "u2" };
    await reopen(<ActivationHub />);
    expect(el("scene-meet")).not.toBeNull();
  });

  test("a failed status check never leaves a blank page", async () => {
    server["/onboarding/status"] = undefined;
    server["/auth/me"] = undefined;
    await open();
    expect(el("scene-meet")).not.toBeNull();
  });

  // ── /onboarding ───────────────────────────────────────────────────────

  test("/onboarding opens on the games, even for a student who has finished", async () => {
    server["/onboarding/status"] = { needs_onboarding: false };
    await open(<Onboarding />);
    expect(el("scene-connect")).not.toBeNull();
    expect(mockNavigate).not.toHaveBeenCalled();
  });
  // ── where they are with chess decides what comes first ───────────────

  const ROOK_MEET = { id: "rook-meet", kind: "tap_piece", fen: "8/8/8/8/3R4/8/1B6/8 w - - 0 1",
    say: "Tap the rook.", sub: "It moves in straight lines.", part: "Meet the rook" };
  const stepsView = (current, extra = {}) => ({
    session_id: "cls_1", kind: "class", class_id: "rook", title: "The rook", index: 0, count: 7,
    current, ...extra,
  });

  test("the level is asked before any position, and saved before the first one is chosen", async () => {
    await toMoments("know_rules");
    const saves = bodies("/settings/profile");
    expect(saves.some((b) => b.self_assessed_level === "know_rules" && b.still_in_lesson)).toBe(true);
    const savedAt = global.fetch.mock.calls.findIndex(([url, o]) => String(url).includes("/settings/profile")
      && JSON.parse(o.body).self_assessed_level === "know_rules");
    const askedAt = global.fetch.mock.calls.findIndex(([url]) => String(url).includes("/diagnostic/probe/next"));
    expect(savedAt).toBeGreaterThan(-1);
    expect(savedAt).toBeLessThan(askedAt);
    expect(el("scene-moments")).not.toBeNull();
  });

  test("someone who wants to learn chess is taught the moves, never given a puzzle", async () => {
    server["/first-steps/start"] = stepsView(ROOK_MEET);
    server["/first-steps/answer"] = { result: { outcome: "right", say: "Yes, that’s the rook." },
      session: stepsView({ ...ROOK_MEET, finished: true }) };
    await open();
    await click("meet-start");
    await click("hub-motivation-enjoy_learning");
    await click("why-continue");
    await click("hub-level-learning_moves");
    expect(el("level-reply").textContent).toMatch(/how the pieces move/);
    expect(el("level-continue").textContent).toBe("Teach me the moves");
    await click("level-continue");
    expect(el("scene-steps")).not.toBeNull();
    expect(text()).toContain("Tap the rook.");
    expect(text()).toContain("Step 1 of 7");
    expect(calls("/diagnostic/probe")).toHaveLength(0);
    await click("board");
    expect(bodies("/first-steps/answer")[0]).toEqual({ session_id: "cls_1", item_id: "rook-meet", answer: { square: "d4" } });
    expect(el("steps-said").textContent).toContain("Yes, that’s the rook.");
    expect(el("steps-next")).not.toBeNull();
  });

  test("a finished class says what was learnt and offers the next one or home", async () => {
    server["/first-steps/start"] = stepsView(ROOK_MEET);
    server["/first-steps/answer"] = { result: { outcome: "right", say: "Yes." },
      session: stepsView({ ...ROOK_MEET, finished: true }) };
    server["/first-steps/next"] = stepsView(null, { index: 7, finished_at: "now", summary: {
      say: "You now know how the rook moves.", passed: true, steps: 7, first_try: 6,
      next: "The bishop", rule: "The rook goes in straight lines." } });
    await toMoments("learning_moves");
    await click("board");
    await click("steps-next");
    expect(el("scene-steps-done")).not.toBeNull();
    expect(text()).toContain("You now know how the rook moves.");
    expect(el("steps-rule").textContent).toContain("straight lines");
    expect(el("steps-next-class").textContent).toBe("Next: the bishop");
    await click("steps-home");
    expect(mockNavigate).toHaveBeenCalledWith("/home", { state: { fromActivationHub: true } });
    expect(finishedWith().self_assessed_level).toBe("learning_moves");
  });

  test("without an online account, a learner is offered the moves, not puzzles", async () => {
    server["/first-steps/start"] = stepsView(ROOK_MEET);
    await toConnect();
    await click("hub-no-account");
    await click("hub-self-level-learning_moves");
    expect(el("hub-diagnostic")).toBeNull();
    await click("hub-learn");
    expect(el("scene-steps")).not.toBeNull();
  });

  test("a level already given is not asked again", async () => {
    await toMoments("plays_regularly");
    await click("moment-enough");
    await click("hub-no-account");
    expect(el("hub-self-level-plays_regularly")).toBeNull();
    await click("hub-diagnostic");
    expect(finishedWith().self_assessed_level).toBe("plays_regularly");
  });

  test("/learn-the-moves opens the classes even after onboarding is over", async () => {
    server["/onboarding/status"] = { needs_onboarding: false };
    server["/first-steps/start"] = stepsView(ROOK_MEET);
    await open(<ActivationHub startAt="steps" />);
    expect(mockNavigate).not.toHaveBeenCalled();
    expect(el("scene-steps")).not.toBeNull();
  });

  test("from the day card, the class it names opens, and leaving never says they are new", async () => {
    mockSearch = "?class=captures";
    server["/onboarding/status"] = { needs_onboarding: false };
    server["/first-steps/start"] = stepsView(ROOK_MEET, { class_id: "captures" });
    server["/first-steps/answer"] = { result: { outcome: "right", say: "Yes." },
      session: stepsView({ ...ROOK_MEET, finished: true }) };
    server["/first-steps/next"] = stepsView(null, { index: 7, finished_at: "now", summary: {
      say: "You now know how to spot every capture.", passed: true, steps: 9, first_try: 9,
      next: "What is attacked?", next_id: "threats", rule: "Before every move, look at everything you can take." } });
    await open(<ActivationHub startAt="steps" />);
    expect(bodies("/first-steps/start")).toEqual([{ class_id: "captures", recall: false }]);
    await click("board");
    await click("steps-next");
    // "Next" opens the next class in the order, never the rook again.
    await click("steps-next-class");
    expect(bodies("/first-steps/start").pop()).toEqual({ class_id: "threats", recall: false });
    await click("board");
    await click("steps-next");
    await click("steps-home");
    expect(mockNavigate).toHaveBeenCalledWith("/home");
    expect(calls("/settings/profile").filter(([, o]) => "self_assessed_level" in JSON.parse(o.body))).toEqual([]);
  });

  test("a look back from the day card asks for the recall item only", async () => {
    mockSearch = "?class=captures&recall=1";
    server["/onboarding/status"] = { needs_onboarding: false };
    server["/first-steps/start"] = stepsView(ROOK_MEET, { kind: "recall", count: 1 });
    await open(<ActivationHub startAt="steps" />);
    expect(bodies("/first-steps/start")).toEqual([{ class_id: "captures", recall: true }]);
  });

  test("a habit look back asks for the real-game position the day card picked", async () => {
    mockSearch = "?class=captures&recall=1&item=real-win_free-00d6g";
    server["/onboarding/status"] = { needs_onboarding: false };
    server["/first-steps/start"] = stepsView(ROOK_MEET, { kind: "recall", count: 1 });
    await open(<ActivationHub startAt="steps" />);
    expect(bodies("/first-steps/start")).toEqual([{ class_id: "captures", recall: true, item: "real-win_free-00d6g" }]);
  });

  test("a habit's practice asks for the three real-game positions the day card picked", async () => {
    mockSearch = "?class=captures&practice=1&items=real-win_free-00d6g,real-win_free-007OE,real-save-0AaC0";
    server["/onboarding/status"] = { needs_onboarding: false };
    server["/first-steps/start"] = stepsView(ROOK_MEET, { kind: "practice", count: 3 });
    await open(<ActivationHub startAt="steps" />);
    expect(bodies("/first-steps/start")).toEqual([{
      class_id: "captures", recall: false, practice: true,
      items: ["real-win_free-00d6g", "real-win_free-007OE", "real-save-0AaC0"],
    }]);
  });
});
