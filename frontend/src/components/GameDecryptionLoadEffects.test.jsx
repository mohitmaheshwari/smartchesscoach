import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { toast } from "sonner";

import GameDecryptionV5 from "./GameDecryptionV5";

let mockSearchParams = new URLSearchParams();
const mockSetSearchParams = jest.fn();
jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
  useSearchParams: () => [mockSearchParams, mockSetSearchParams],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/LichessBoard", () => {
  const ReactModule = require("react");
  return ReactModule.forwardRef(({ fen, moveClassification }, ref) => {
    ReactModule.useImperativeHandle(ref, () => ({
      cancelVariation: jest.fn(),
      playVariation: jest.fn(),
    }));
    return <div data-testid="review-board" data-badge={moveClassification?.type || ""}>{fen}</div>;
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

  const renderReview = async (gameId) => {
    await act(async () => root.render(
      <GameDecryptionV5 gameId={gameId} userColor="white" />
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

  // 2026-12-10: the captions are made when the game is opened, so the board and
  // the moves come first and the student is already somewhere in the game.
  const moves = (status, extra = {}) => ({
    status,
    decryption_data: [
      { move_number: 1, move_san: "e4", is_user_move: true, fen_before: START, fen_after: AFTER_E4,
        eval_before: 0, eval_after: 12 },
    ],
    ...extra,
  });
  const reviewServer = (answers) => {
    const queue = [...answers];
    global.fetch = jest.fn((url) => {
      if (url.includes("/coach/decryption/v5/")) {
        const next = queue.length > 1 ? queue.shift() : queue[0];
        return next instanceof Error ? Promise.reject(next) : Promise.resolve(response(next));
      }
      if (url.includes("/coach/decryption/gold/")) return Promise.resolve(response({ gold: {}, prefs: {} }));
      if (url.includes("/focus-badges")) return Promise.resolve(response({ badges: {} }));
      if (url.includes("/coach/decryption/per-move/")) return Promise.resolve(response({ captions: [] }));
      if (url.includes("/thoughts")) return Promise.resolve(response({ thoughts: [] }));
      throw new Error(`Unexpected request: ${url}`);
    });
  };
  const pending = () => container.querySelector("[data-testid='captions-pending']");
  const press = async (key) => {
    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true })));
    await flush();
  };
  const board = () => container.querySelector("[data-testid='review-board']").textContent;

  test("the moves can be stepped through while the captions are written, and the place is kept", async () => {
    jest.useFakeTimers();
    const ready = payload("READY");
    reviewServer([moves("generating", { poll_ms: 1000 }), moves("generating", { poll_ms: 1000 }), ready]);

    await renderReview("g");
    await flush();
    expect(container.querySelector("[data-testid='decryption-loading']")).toBeNull();
    expect(pending().textContent).toContain("writing up this game");
    await press("ArrowRight");
    expect(board()).toBe(AFTER_E4);
    const badge = () => container.querySelector("[data-testid='review-board']").dataset.badge;
    expect(badge()).toBe(""); // an ungraded move is not a good one

    act(() => jest.advanceTimersByTime(1000));
    await flush();
    expect(pending()).not.toBeNull();
    act(() => jest.advanceTimersByTime(1000));
    await flush();

    expect(pending()).toBeNull();
    expect(board()).toBe(AFTER_E4);
    expect(container.textContent).toContain("READY NARRATIVE");
    expect(badge()).not.toBe("");
    act(() => jest.advanceTimersByTime(10000));
    await flush();
    expect(global.fetch.mock.calls.filter(([url]) => url.includes("/decryption/v5/"))).toHaveLength(3);
  });

  test("captions that cannot be written leave the board, and can be asked for again", async () => {
    jest.useFakeTimers();
    reviewServer([moves("captions_failed"), payload("SECOND TRY")]);

    await renderReview("g");
    await flush();
    expect(board()).toBe(START);
    expect(pending().textContent).toContain("couldn't write");
    act(() => jest.advanceTimersByTime(30000));
    await flush();
    expect(global.fetch.mock.calls.filter(([url]) => url.includes("/decryption/v5/"))).toHaveLength(1);

    clickButton("Try again");
    await flush();
    expect(pending()).toBeNull();
    expect(container.textContent).toContain("SECOND TRY Opening");
  });

  test("losing the connection while waiting does not take the board away", async () => {
    jest.useFakeTimers();
    reviewServer([moves("generating", { poll_ms: 1000 }), new Error("offline")]);

    await renderReview("g");
    await flush();
    act(() => jest.advanceTimersByTime(1000));
    await flush();

    expect(container.querySelector("[data-testid='decryption-error']")).toBeNull();
    expect(board()).toBe(START);
    expect(pending().textContent).toContain("couldn't write");
  });

  test("a game the engine is still reading says so in the coach's words", async () => {
    jest.useFakeTimers();
    reviewServer([moves("generating", { message: "Your coach is reading this game." })]);

    await renderReview("g");
    await flush();
    expect(pending().textContent).toContain("Your coach is reading this game.");
    act(() => jest.advanceTimersByTime(4000));
    await flush();
    expect(global.fetch.mock.calls.filter(([url]) => url.includes("/decryption/v5/"))).toHaveLength(1);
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
});
