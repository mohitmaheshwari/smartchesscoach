import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { toast } from "sonner";

import GameDecryptionV5 from "./GameDecryptionV5";

let mockLine = null;   // the last line the page asked the board to play
let mockSearchParams = new URLSearchParams();
const mockSetSearchParams = jest.fn();
jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
  useSearchParams: () => [mockSearchParams, mockSetSearchParams],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/LichessBoard", () => {
  const ReactModule = require("react");
  return ReactModule.forwardRef(({ fen, arrows, lastMove, moveClassification }, ref) => {
    ReactModule.useImperativeHandle(ref, () => ({
      cancelVariation: jest.fn(),
      setPosition: jest.fn(),
      playVariation: (from, moves, options) => { mockLine = { from, moves, ...options }; },
    }));
    return (
      <div data-testid="review-board" data-badge={moveClassification?.type || ""}
           data-last={(lastMove || []).join("")} data-arrows={JSON.stringify(arrows || [])}>{fen}</div>
    );
  });
}, { virtual: true });
jest.mock("@/components/EvalBar", () => () => null, { virtual: true });
jest.mock("@/components/EvalGraph", () => () => null, { virtual: true });
jest.mock("@/components/ClickableLine", () => ({
  __esModule: true,
  default: ({ text }) => <span>{text}</span>,
  extractMovesFromText: () => [],
}), { virtual: true });
jest.mock("@/components/ClickableCaption", () => ({ children, text }) => <span>{children || text}</span>, { virtual: true });
jest.mock("@/components/TruthHeadline", () => () => null, { virtual: true });
jest.mock("@/components/PlayerDecryption", () => () => null, { virtual: true });
jest.mock("@/components/PatternEvidence", () => () => null, { virtual: true });
jest.mock("@/components/GameMoments", () => () => null, { virtual: true });
jest.mock("@/components/review/PersonalizedReviewCoach", () => ({
  __esModule: true,
  default: () => null,
  boardArrowsForReviewVisual: () => [],
}), { virtual: true });
jest.mock("@/components/review/ReviewValidationPanel", () => () => null, { virtual: true });
jest.mock("@/components/shared/FlagMoveDialog", () => ({ InlineFlag: () => null }), { virtual: true });
jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn() } }));

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";

const response = (body) => ({ ok: true, status: 200, json: () => Promise.resolve(body) });
const deferred = () => {
  let resolve;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
};
const payload = (label, { severity = "good", motifBlindspot = null } = {}) => ({
  decryption_data: [{
    move_number: 1,
    move_san: "e4",
    is_user_move: true,
    severity,
    opening_name: `${label} Opening`,
    narrative: `${label} NARRATIVE`,
    fen_before: START,
    fen_after: AFTER_E4,
    eval_before: 0,
    eval_after: 12,
  }],
  motif_blindspot: motifBlindspot,
});

describe("GameDecryptionV5 request and navigation ownership", () => {
  let container;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockSearchParams = new URLSearchParams();
    mockSetSearchParams.mockReset();
    window.history.replaceState({}, "", "/");
    toast.success.mockReset();
    toast.error.mockReset();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    delete global.fetch;
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  const renderReview = async (gameId, props = {}) => {
    await act(async () => root.render(
      <GameDecryptionV5 gameId={gameId} userColor="white" {...props} />
    ));
  };

  const flush = async () => {
    await act(async () => {
      for (let i = 0; i < 12; i += 1) await Promise.resolve();
    });
  };

  const clickButton = (label) => {
    const button = [...container.querySelectorAll("button")]
      .find((candidate) => candidate.textContent.includes(label));
    expect(button).toBeDefined();
    act(() => button.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  };

  const enterText = (element, value) => {
    const setter = Object.getOwnPropertyDescriptor(
      Object.getPrototypeOf(element),
      "value",
    ).set;
    act(() => {
      setter.call(element, value);
      element.dispatchEvent(new Event("input", { bubbles: true }));
    });
  };

  test("a late prior-game response cannot replace the current review", async () => {
    const oldLoad = deferred();
    const addListener = jest.spyOn(window, "addEventListener");
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/old-game")) return oldLoad.promise;
      if (url.includes("/coach/decryption/v5/new-game")) return Promise.resolve(response(payload("NEW")));
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      throw new Error(`Unexpected request: ${url}`);
    });

    await renderReview("old-game");
    await renderReview("new-game");
    await flush();
    expect(container.textContent).toContain("NEW Opening");

    oldLoad.resolve(response(payload("OLD")));
    await flush();

    expect(container.textContent).toContain("NEW Opening");
    expect(container.textContent).not.toContain("OLD Opening");
    expect(addListener.mock.calls.filter(([type]) => type === "keydown")).toHaveLength(1);

    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })));
    expect(container.textContent).toContain("NEW NARRATIVE");
    expect(container.textContent).not.toContain("OLD NARRATIVE");
  });

  // docs/why_study_on_card_scope.md, 2026-11-12: a published coach study is the
  // caption; the card says so and has no Why button (its answer would repeat).
  const studiedReview = async (captionSource) => {
    const body = payload("STUDIED", { severity: "mistake" });
    body.decryption_data[0].caption_source = captionSource;
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/g-study")) return Promise.resolve(response(body));
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      throw new Error(`Unexpected request: ${url}`);
    });
    await renderReview("g-study");
    await flush();
    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })));
    await flush();
    expect(container.textContent).toContain("STUDIED NARRATIVE");
  };

  test("a coach-studied card is labelled and has no Why button", async () => {
    await studiedReview("coach_study");
    expect(container.querySelector("[data-testid='coach-study-label']")?.textContent)
      .toBe("Studied by the coach");
    expect(container.textContent).not.toContain("Why was this bad?");
  });

  test("the same mistake card without a study keeps its Why button and no label", async () => {
    await studiedReview(null);
    expect(container.querySelector("[data-testid='coach-study-label']")).toBeNull();
    expect(container.textContent).toContain("Why was this bad?");
  });

  test.each([[0, 0], [1, 1]])("cards that had to be built tell the page once (%i waits)", async (waits, told) => {
    jest.useFakeTimers();
    let left = waits;
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/")) {
        left -= 1;
        return Promise.resolve(response(left >= 0 ? { status: "generating" } : payload("BUILT")));
      }
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      throw new Error(`Unexpected request: ${url}`);
    });
    const onCardsBuilt = jest.fn();
    await renderReview("g-old", { onCardsBuilt });
    await flush();
    if (waits) expect(onCardsBuilt).not.toHaveBeenCalled();
    await act(async () => { jest.advanceTimersByTime(30000); });
    await flush();
    expect(container.textContent).toContain("BUILT Opening");
    expect(onCardsBuilt).toHaveBeenCalledTimes(told);
  });

  test("a review that could not be built says so, and only the button tries again", async () => {
    jest.useFakeTimers();
    const asked = [];
    const answers = [
      { status: "generating" },
      { status: "failed", error: "I could not finish this review.", decryption_data: null },
      payload("BUILT"),
    ];
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/")) {
        asked.push(url.split("?")[1] || "");
        return Promise.resolve(response(answers[asked.length - 1]));
      }
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      throw new Error(`Unexpected request: ${url}`);
    });
    await renderReview("g-broken");
    await flush();
    await act(async () => { jest.advanceTimersByTime(60000); });
    await flush();
    expect(container.textContent).toContain("I could not finish this review.");
    expect(container.querySelector("[data-testid='decryption-loading']")).toBeNull();
    await act(async () => { jest.advanceTimersByTime(600000); });
    expect(asked).toEqual(["", ""]);
    clickButton("Try Again");
    await flush();
    expect(asked).toEqual(["", "", "try_again=true"]);
    expect(container.textContent).toContain("BUILT Opening");
  });

  test.each([
    ["survives a server restart", 3, "BUILT Opening"],
    ["gives up in plain words when the server stays away", 99, "I could not open this review."],
  ])("a waiting page %s", async (_name, missed, shows) => {
    jest.useFakeTimers();
    let ask = 0;
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/")) {
        ask += 1;
        if (ask === 1) return Promise.resolve(response({ status: "generating" }));
        if (ask <= 1 + missed) {
          return ask % 2 ? Promise.reject(new TypeError("Failed to fetch")) : Promise.resolve({ ok: false, status: 502 });
        }
        return Promise.resolve(response(payload("BUILT")));
      }
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      throw new Error(`Unexpected request: ${url}`);
    });
    await renderReview("g-restart");
    await flush();
    for (let i = 0; i < 2; i += 1) {
      await act(async () => { jest.advanceTimersByTime(5000); });
      await flush();
    }
    expect(container.querySelector("[data-testid='decryption-loading']")).not.toBeNull();
    for (let i = 0; i < 40; i += 1) {
      await act(async () => { jest.advanceTimersByTime(5000); });
      await flush();
    }
    expect(container.textContent).toContain(shows);
    expect(ask).toBe(missed === 99 ? 26 : 5);
  });

  test("a generating review stays loading and its retry is cancelled on game change", async () => {
    jest.useFakeTimers();
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/old-game")) {
        return Promise.resolve(response({ status: "generating" }));
      }
      if (url.includes("/coach/decryption/v5/new-game")) return Promise.resolve(response(payload("NEW")));
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      throw new Error(`Unexpected request: ${url}`);
    });

    await renderReview("old-game");
    await flush();
    expect(container.querySelector("[data-testid='decryption-loading']")).not.toBeNull();

    await renderReview("new-game");
    await flush();
    act(() => jest.advanceTimersByTime(5000));
    await flush();

    expect(global.fetch.mock.calls.filter(([url]) => url.includes("/coach/decryption/v5/old-game"))).toHaveLength(1);
    expect(container.textContent).toContain("NEW Opening");
  });

  test("a late show-facts failure cannot write the prior game's coaching fields", async () => {
    window.history.replaceState({}, "", "/?show_facts=1");
    const oldFacts = deferred();
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/old-game")) {
        return Promise.resolve(response(payload("OLD", { motifBlindspot: "OLD MOTIF" })));
      }
      if (url.includes("/coach/decryption/v5/new-game")) {
        return Promise.resolve(response(payload("NEW", { motifBlindspot: "NEW MOTIF" })));
      }
      if (url.includes("/coach/decryption/facts/old-game")) return oldFacts.promise;
      if (url.includes("/coach/decryption/facts/new-game")) {
        return Promise.resolve({ ok: false, status: 503 });
      }
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      throw new Error(`Unexpected request: ${url}`);
    });

    await renderReview("old-game");
    await flush();
    await renderReview("new-game");
    await flush();
    expect(container.textContent).toContain("NEW MOTIF");

    oldFacts.resolve({ ok: false, status: 503 });
    await flush();

    expect(container.textContent).toContain("NEW MOTIF");
    expect(container.textContent).not.toContain("OLD MOTIF");
  });

  test("an unsaved thought survives a validation variant reload of the same game", async () => {
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/same-game")) {
        return Promise.resolve(response(payload("SAME", { severity: "mistake" })));
      }
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      if (url.includes("/coach/play/position/read")) return Promise.resolve(response({}));
      throw new Error(`Unexpected request: ${url}`);
    });

    await renderReview("same-game");
    await flush();
    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })));
    await flush();
    clickButton("Why did you play e4?");
    clickButton("Other...");
    const textarea = container.querySelector("textarea[placeholder='What were you thinking...']");
    expect(textarea).not.toBeNull();
    enterText(textarea, "I thought the center was safe.");

    mockSearchParams = new URLSearchParams("review_variant=b");
    await renderReview("same-game");
    await flush();
    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })));
    await flush();

    const preserved = container.querySelector("textarea[placeholder='What were you thinking...']");
    expect(preserved).not.toBeNull();
    expect(preserved.value).toBe("I thought the center was safe.");
  });

  test("a late thought save cannot mutate or toast inside the replacement game", async () => {
    const oldSave = deferred();
    global.fetch = jest.fn((url, options = {}) => {
      if (url.includes("/coach/decryption/v5/old-game")) {
        return Promise.resolve(response(payload("OLD", { severity: "mistake" })));
      }
      if (url.includes("/coach/decryption/v5/new-game")) {
        return Promise.resolve(response(payload("NEW", { severity: "mistake" })));
      }
      if (url.includes("/games/old-game/thought") && options.method === "POST") return oldSave.promise;
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      if (url.includes("/coach/play/position/read")) return Promise.resolve(response({}));
      throw new Error(`Unexpected request: ${url}`);
    });

    await renderReview("old-game");
    await flush();
    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })));
    await flush();
    clickButton("Why did you play e4?");
    clickButton("Other...");
    enterText(
      container.querySelector("textarea[placeholder='What were you thinking...']"),
      "I missed the reply.",
    );
    clickButton("Save");

    await renderReview("new-game");
    await flush();
    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })));
    await flush();
    expect(container.textContent).toContain("Why did you play e4?");

    oldSave.resolve({ ok: true, status: 200 });
    await flush();

    expect(toast.success).not.toHaveBeenCalled();
    expect(container.textContent).not.toContain("Your thinking");
    expect(container.textContent).toContain("Why did you play e4?");
  });

  // 2026-12-10, game 93caa134: the coach's question at move 13 left its position on
  // the board while the list, the graph and the highlight were on 1...d6.
  test("the coach's question is on the board only at its own move", async () => {
    const AFTER_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2";
    const card = payload("Game").decryption_data[0];
    const open = deferred();
    global.fetch = jest.fn((url) => {
      if (url.includes("/conversation/game-1/moments")) {
        return Promise.resolve(response({ enabled: true, moments: [{ move_number: 1 }] }));
      }
      if (url.includes("/conversation/open")) return open.promise;
      if (url.includes("/coach/decryption/v5/")) {
        return Promise.resolve(response({ decryption_data: [card, {
          ...card, move_san: "e5", is_user_move: false, fen_before: AFTER_E4, fen_after: AFTER_E5,
        }] }));
      }
      return Promise.resolve(response({}));
    });
    const board = () => container.querySelector('[data-testid="review-board"]').textContent;
    const step = (id) => act(() => container.querySelector(`[data-testid="${id}"]`)
      .dispatchEvent(new MouseEvent("click", { bubbles: true })));
    await renderReview("game-1");
    await flush();
    step("btn-go-forward");           // 1.e4: the coach is asked
    step("btn-go-forward");           // 1...e5, before it has answered
    expect(board()).toBe(AFTER_E5);
    open.resolve(response({
      act: { kind: "ask", input_mode: "board", text: "What did you expect?" },
      facts: { fen_before: START },
    }));
    await flush();
    expect(board()).toBe(AFTER_E5);
    step("btn-go-back");
    await flush();
    expect(board()).toBe(START);      // the question, on its own move
    step("btn-go-forward");
    expect(board()).toBe(AFTER_E5);
  });

  test("on the new phone review, what was wrong waits until the question is answered or skipped", async () => {
    const card = { ...payload("Game", { severity: "mistake" }).decryption_data[0],
      narrative: "d4 was better.", caption: "d4 was better.",
      caption_arrows: [{ from: "d2", to: "d4", color: "green" }] };
    let question = { kind: "ask", input_mode: "text", text: "What were you after?", if_skipped: "The middle." };
    global.fetch = jest.fn((url) => {
      if (url.includes("/conversation/game-1/moments")) {
        return Promise.resolve(response({ enabled: true, moments: [{ move_number: 1 }] }));
      }
      if (url.includes("/conversation/open")) {
        return Promise.resolve(response({ outcome: "spoke", act: question, facts: { fen_before: START } }));
      }
      if (url.includes("/conversation/reply")) return Promise.resolve(response({ act: { kind: "silent" } }));
      if (url.includes("/coach/decryption/v5/")) return Promise.resolve(response({ decryption_data: [card] }));
      return Promise.resolve(response({}));
    });
    const el = (id) => container.querySelector(`[data-testid="${id}"]`);
    const click = (id) => act(() => el(id).dispatchEvent(new MouseEvent("click", { bubbles: true })));
    const start = async (props) => {
      act(() => root.unmount());
      root = createRoot(container);
      await renderReview("game-1", props);
      await flush();
      click(props.phoneTwo ? "phone-next-wide" : "btn-go-forward");
      await flush();
    };
    await start({ phoneTwo: true });
    expect(el("answer-waiting")).not.toBeNull();
    expect(container.textContent).not.toContain("d4 was better.");
    expect(el("review-board").dataset.arrows).toBe("[]");
    click("coaching-conversation-skip");
    await flush();
    expect(el("answer-waiting")).toBeNull();
    expect(container.textContent).toContain("d4 was better.");

    // Nothing asked of him: nothing to wait for.
    question = { kind: "explain", input_mode: "none", text: "Here is why." };
    await start({ phoneTwo: true });
    expect(container.textContent).toContain("d4 was better.");

    // Everyone else's review is as it was.
    question = { kind: "ask", input_mode: "text", text: "What were you after?" };
    await start({});
    expect(el("coaching-conversation")).not.toBeNull();
    expect(container.textContent).toContain("d4 was better.");
  });

  test("a game with a plan of chapters still opens the new phone review", async () => {
    const plan = { ...payload("Game"), teachable_events: [{ event_id: "e1" }],
      game_teaching_plan: { plan_id: "p", chapters: [{ event_id: "e1" }] } };
    global.fetch = jest.fn((url) => Promise.resolve(response(
      url.includes("/coach/decryption/v5/") ? plan : {})));
    const el = (id) => container.querySelector(`[data-testid="${id}"]`);
    await renderReview("game-1");
    await flush();
    expect(el("game-decryption-v5").dataset.layout).toBeUndefined();
    expect(el("btn-go-forward")).toBeNull();          // the chapters have the page
    await renderReview("game-1", { phoneTwo: true });
    await flush();
    expect(el("game-decryption-v5").dataset.layout).toBe("phone");
    const phoneBoard = el("review-board");
    await renderReview("game-1", { phoneTwo: true, wide: true });
    expect(el("game-decryption-v5").dataset.layout).toBe("wide");
    expect(el("review-board")).toBe(phoneBoard);   // turned, not started again
    act(() => el("phone-next-wide").dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(el("move-coaching-card-v5")).not.toBeNull();
  });

  describe("one move's answer stays with that move", () => {
    const AFTER_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2";
    const mistake = {
      ...payload("Game", { severity: "mistake" }).decryption_data[0],
      coach_line_moves: ["e4", "e5"], coach_line_length_hint: 2,
    };
    const el = (id) => container.querySelector(`[data-testid="${id}"]`);
    const click = (id) => act(() => el(id).dispatchEvent(new MouseEvent("click", { bubbles: true })));
    const open = async (why) => {
      global.fetch = jest.fn((url) => {
        if (url.includes("/coach/why/")) return why;
        if (url.includes("/coach/decryption/v5/")) {
          return Promise.resolve(response({ decryption_data: [mistake, {
            ...mistake, move_san: "e5", is_user_move: false, severity: "opp_mistake",
            fen_before: AFTER_E4, fen_after: AFTER_E5, coach_line_moves: null,
          }] }));
        }
        return Promise.resolve(response({}));
      });
      await renderReview("game-1");
      await flush();
      click("btn-go-forward");
    };
    const answer = response({ found: true, text: "It leaves the king alone.", arrows: [{ from: "e2", to: "e4" }] });

    test("the next mistake asks again instead of showing the last answer", async () => {
      await open(Promise.resolve(answer));
      click("why-btn");
      await flush();
      expect(container.textContent).toContain("It leaves the king alone.");
      click("btn-go-forward");
      expect(container.textContent).not.toContain("It leaves the king alone.");
      expect(el("why-btn")).not.toBeNull();
    });

    test("an answer that comes after he has moved on draws nothing", async () => {
      const slow = deferred();
      await open(slow.promise);
      click("why-btn");
      click("btn-go-forward");
      slow.resolve(answer);
      await flush();
      expect(el("review-board").dataset.arrows).toBe("[]");
      expect(container.textContent).not.toContain("It leaves the king alone.");
    });

    test("while a line plays, the grade and the squares are not the played move's", async () => {
      await open(Promise.resolve(answer));
      expect(el("review-board").dataset).toMatchObject({ badge: "mistake", last: "e2e4" });
      click("play-this-line-btn");
      expect(el("review-board").dataset).toMatchObject({ badge: "", last: "" });
      act(() => mockLine.onStep(1, { from: "e7", to: "e5" }));
      expect(el("review-board").dataset).toMatchObject({ badge: "", last: "e7e5" });
      click("btn-go-forward");
      expect(el("review-board").dataset).toMatchObject({ badge: "mistake", last: "e7e5" });
    });

    test("both lines: the first one's last move stays up, then the second plays, then the game is back", async () => {
      mistake.candidate_comparison = {
        headline: "Two ways", played: { summary: "What happened", moves: ["e4", "e5"] },
        stronger: { summary: "What was better", moves: ["d4"] },
      };
      await open(Promise.resolve(answer));
      jest.useFakeTimers();
      try {
        click("candidate-comparison-play");
        expect(mockLine.moves).toEqual(["e4", "e5"]);
        act(() => mockLine.onComplete());
        expect(mockLine.moves).toEqual(["e4", "e5"]);   // still looking at e5
        act(() => jest.advanceTimersByTime(2000));
        expect(mockLine.moves).toEqual(["d4"]);
        act(() => mockLine.onComplete());
        act(() => jest.advanceTimersByTime(2000));
        expect(el("review-board").dataset).toMatchObject({ badge: "mistake", last: "e2e4" });
        // Leaving during the pause leaves the second line unplayed.
        click("candidate-comparison-play");
        act(() => mockLine.onComplete());
        click("btn-go-forward");
        act(() => jest.advanceTimersByTime(4000));
        expect(mockLine.moves).toEqual(["e4", "e5"]);
      } finally {
        jest.useRealTimers();
        delete mistake.candidate_comparison;
      }
    });
  });
});
