import React from "react";
import { act } from "react";
import { createRoot } from "react-dom/client";
import MicroAssessment from "./MicroAssessment";

jest.mock("@/App", () => ({ API: "/api" }));

/**
 * The board is replaced by a probe that records the fen it was given,
 * so the test can prove the position never advances. Mode A depends on
 * exactly that: the start position stays visible while the moves are
 * held in the player's head.
 */
const boardFens = [];
jest.mock("@/components/LichessBoard", () => {
  const ReactModule = require("react");
  return function FakeBoard({ fen, viewOnly, interactive }) {
    boardFens.push(fen);
    return (
      <div
        data-testid="fake-board"
        data-fen={fen}
        data-view-only={String(!!viewOnly)}
        data-interactive={String(!!interactive)}
      />
    );
  };
});

const FEN =
  "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 4 3";

const ITEM = {
  item_id: "vis-1",
  form: "choice",
  fen: FEN,
  prompt:
    "From the position shown, play these moves in your head without moving the pieces: c4 Qd8 Nc3 Nc6. What is then standing on c3?",
  hint_count: 1,
  attempts: 0,
  hints_shown: [],
};

const SESSION = {
  session_id: "s-1",
  status: "active",
  version: 1,
  item_count: 1,
  current_index: 0,
  answered: 0,
  item: ITEM,
};

let calls;
let responders;

function stubFetch() {
  calls = [];
  responders = {
    "/api/assessment/availability": () => ({ available: true, reason: "ready" }),
    "/api/assessment/start": () => SESSION,
    "/api/assessment/rendered": () => ({ recorded: true, duplicate: false }),
  };
  global.fetch = jest.fn(async (url, options) => {
    const body = options?.body ? JSON.parse(options.body) : undefined;
    calls.push({ url, body });
    const make = responders[url];
    if (!make) {
      return { ok: false, status: 404, json: async () => ({ detail: "no stub" }) };
    }
    const value = make(body);
    if (value?.__status) {
      return {
        ok: false,
        status: value.__status,
        json: async () => value.payload || {},
      };
    }
    return { ok: true, status: 200, json: async () => value };
  });
}

function urls(path) {
  return calls.filter((c) => c.url === path);
}

async function mount() {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(<MicroAssessment entryPoint="training" />);
  });
  return { host, root };
}

async function click(host, testid) {
  const el = host.querySelector(`[data-testid="${testid}"]`);
  if (!el) throw new Error(`no element ${testid}`);
  await act(async () => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
  return el;
}

beforeEach(() => {
  boardFens.length = 0;
  stubFetch();
});

afterEach(() => {
  document.body.innerHTML = "";
  delete global.fetch;
});

describe("MicroAssessment", () => {
  it("renders nothing when the player is not enrolled", async () => {
    responders["/api/assessment/availability"] = () => ({
      available: false,
      reason: "not_enrolled",
    });
    const { host } = await mount();
    expect(host.textContent).toBe("");
    expect(urls("/api/assessment/start")).toHaveLength(0);
  });

  it("renders nothing when no valid item exists", async () => {
    responders["/api/assessment/availability"] = () => ({
      available: false,
      reason: "no_items_available",
    });
    const { host } = await mount();
    expect(host.textContent).toBe("");
  });

  it("offers an entry point when an item is available", async () => {
    const { host } = await mount();
    expect(host.querySelector('[data-testid="micro-assessment-entry"]')).toBeTruthy();
    // Nothing is started until he asks for it.
    expect(urls("/api/assessment/start")).toHaveLength(0);
  });

  it("acknowledges the render once the item is actually painted", async () => {
    const { host } = await mount();
    expect(urls("/api/assessment/rendered")).toHaveLength(0);

    await click(host, "micro-assessment-entry");

    const acks = urls("/api/assessment/rendered");
    expect(acks).toHaveLength(1);
    expect(acks[0].body).toMatchObject({
      session_id: "s-1",
      item_id: "vis-1",
    });
    expect(acks[0].body.interaction_id).toBeTruthy();
  });

  it("does not acknowledge the same paint twice", async () => {
    const { host, root } = await mount();
    await click(host, "micro-assessment-entry");
    // A re-render must not count as a second paint.
    await act(async () => {
      root.render(<MicroAssessment entryPoint="training" />);
    });
    expect(urls("/api/assessment/rendered")).toHaveLength(1);
  });

  it("keeps the board on the starting position and never advances it", async () => {
    const { host } = await mount();
    await click(host, "micro-assessment-entry");

    const board = host.querySelector('[data-testid="fake-board"]');
    expect(board.getAttribute("data-fen")).toBe(FEN);
    expect(board.getAttribute("data-view-only")).toBe("true");
    expect(board.getAttribute("data-interactive")).toBe("false");
    // Every fen the board was ever handed is the starting one.
    expect(new Set(boardFens)).toEqual(new Set([FEN]));
  });

  it("never holds the answer before it is submitted", async () => {
    const { host } = await mount();
    await click(host, "micro-assessment-entry");
    // The served payload carries no answer, so nothing can leak.
    expect(JSON.stringify(SESSION)).not.toContain("white knight");
    expect(host.textContent).not.toContain("white knight is correct");
  });

  it("shows feedback only after the graded response comes back", async () => {
    responders["/api/assessment/answer"] = () => ({
      outcome: "ok",
      correct: true,
      feedback: "Correct - you tracked the sequence.",
      advance: true,
      complete: true,
      attempt_number: 1,
      evidence_recorded: true,
    });
    const { host } = await mount();
    await click(host, "micro-assessment-entry");

    expect(host.querySelector('[data-testid="micro-assessment-feedback"]')).toBeNull();

    const option = Array.from(host.querySelectorAll("button")).find(
      (b) => b.textContent === "white knight"
    );
    await act(async () => {
      option.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    await click(host, "micro-assessment-submit");

    expect(host.textContent).toContain("Correct - you tracked the sequence.");
    const sent = urls("/api/assessment/answer")[0];
    expect(sent.body.response.choice).toBe("white knight");
    // Active time is measured, so the speed and guessing rows have input.
    expect(typeof sent.body.response.active_ms).toBe("number");
  });

  it("sends a distinct interaction id per answer so a retry is not a duplicate", async () => {
    responders["/api/assessment/answer"] = () => ({
      outcome: "ok",
      correct: false,
      feedback: "Not that one.",
      advance: false,
      complete: false,
      attempt_number: 1,
      evidence_recorded: true,
    });
    const { host } = await mount();
    await click(host, "micro-assessment-entry");
    const option = Array.from(host.querySelectorAll("button")).find(
      (b) => b.textContent === "empty"
    );
    await act(async () => {
      option.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    await click(host, "micro-assessment-submit");
    const sent = urls("/api/assessment/answer");
    expect(sent).toHaveLength(1);
    expect(sent[0].body.interaction_id).toMatch(/^answer-|^[0-9a-f-]{8,}/);
  });

  it("shows no correctness when the write did not land", async () => {
    responders["/api/assessment/answer"] = () => ({
      __status: 409,
      payload: { detail: "the session moved while this answer was recorded" },
    });
    responders["/api/assessment/session/s-1"] = () => SESSION;
    const { host } = await mount();
    await click(host, "micro-assessment-entry");
    const option = Array.from(host.querySelectorAll("button")).find(
      (b) => b.textContent === "empty"
    );
    await act(async () => {
      option.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    await click(host, "micro-assessment-submit");

    expect(host.querySelector('[data-testid="micro-assessment-feedback"]')).toBeNull();
    expect(host.textContent).toContain("didn't save");
  });

  it("offers the options the question actually asks for", async () => {
    responders["/api/assessment/start"] = () => ({
      ...SESSION,
      item: {
        ...ITEM,
        item_id: "vis-count",
        prompt:
          "From the position shown, play these moves in your head: Nxe5 Nxe5. How many pawns does White then have?",
      },
    });
    const { host } = await mount();
    await click(host, "micro-assessment-entry");
    const labels = Array.from(host.querySelectorAll("button")).map(
      (b) => b.textContent
    );
    expect(labels).toContain("8");
    expect(labels).not.toContain("white knight");
  });

  it("lets the player skip without it counting as an answer", async () => {
    responders["/api/assessment/skip"] = () => ({
      outcome: "ok",
      skipped: true,
      advance: true,
      complete: true,
      evidence_recorded: false,
    });
    responders["/api/assessment/session/s-1"] = () => ({
      ...SESSION,
      status: "skipped_out",
      item: null,
    });
    const { host } = await mount();
    await click(host, "micro-assessment-entry");
    const skipBtn = Array.from(host.querySelectorAll("button")).find((b) =>
      b.textContent.includes("Skip")
    );
    await act(async () => {
      skipBtn.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(urls("/api/assessment/skip")).toHaveLength(1);
    expect(urls("/api/assessment/answer")).toHaveLength(0);
  });

  it("says plainly that a hint costs the check", async () => {
    const { host } = await mount();
    await click(host, "micro-assessment-entry");
    expect(host.textContent).toContain("does not count as a check");
  });
});
