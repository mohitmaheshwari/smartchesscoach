import { act } from "react";
import { createRoot } from "react-dom/client";

import PersonalizedReviewCoach, {
  boardArrowsForReviewVisual,
} from "./PersonalizedReviewCoach";
import { ne2Moment } from "../coachplan/__fixtures__/reviewMoments";


jest.mock("framer-motion", () => {
  const React = require("react");
  const motionProps = new Set(["initial", "animate", "exit", "transition", "layout"]);
  return {
    AnimatePresence: ({ children }) => children,
    motion: new Proxy({}, {
      get: (_target, tag) => React.forwardRef(({ children, ...props }, ref) => {
        const domProps = Object.fromEntries(
          Object.entries(props).filter(([key]) => !motionProps.has(key))
        );
        return React.createElement(tag, { ...domProps, ref }, children);
      }),
    }),
  };
});
jest.mock("../../App", () => ({ API: "/api" }));
jest.mock("@/components/LichessBoard", () => require("../coachplan/__fixtures__/fakeLichessBoard"));
jest.mock("../../lib/analytics", () => ({
  ANALYTICS_EVENTS: {
    REVIEW_COACH_STARTED: "review_coach_started",
    REVIEW_COACH_REFLECTION_SUBMITTED: "review_coach_reflection_submitted",
    REVIEW_COACH_VISUAL_SHOWN: "review_coach_visual_shown",
    REVIEW_COACH_COMPLETED: "review_coach_completed",
    REVIEW_COACH_NEXT_ACTION_STARTED: "review_coach_next_action_started",
  },
  track: jest.fn(),
}));


const EVENT_ID = "game:23:piece_safety.simple_hang:allowed";
const plan = {
  plan_id: "plan",
  opening: "I watched how this game unfolded.",
  game_arc: "I found one moment worth studying in this game.",
  chapters: [{ event_id: EVENT_ID, role: "turning_point" }],
  takeaway: "Before you move, check whether every piece is safe.",
  next_action: {
    href: "/training/pattern/piece_safety",
    action_kind: "practice",
    content_kind: "concept",
  },
};
const event = {
  event_id: EVENT_ID,
  move: { ply: 23, number: 12, san: "Bg5", actor: "user" },
  teaching: {
    caption: "Your bishop could be taken because its defender could not move.",
    principle: "Check whether a defender can actually move before relying on it.",
    visual: { arrows: [["c6", "g2"]], highlights: ["g2"] },
  },
};
const prompt = {
  prompt_id: "prompt",
  event_id: EVENT_ID,
  question: "What were you thinking before this move?",
  options: [
    { id: "thought_piece_safe", label: "I thought my piece was safe" },
    { id: "not_sure", label: "Not sure what to do" },
    { id: "none_of_these", label: "None of these" },
  ],
};


describe("PersonalizedReviewCoach", () => {
  let container;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    global.fetch = jest.fn();
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    jest.restoreAllMocks();
  });

  const renderCoach = (overrides = {}) => {
    const props = {
      gameId: "game",
      plan,
      events: [event],
      prompts: [prompt],
      reflectionResponses: [],
      onChapterSelect: jest.fn(),
      onShowVisual: jest.fn(),
      onNavigate: jest.fn(),
      onReplay: jest.fn(),
      ...overrides,
    };
    act(() => root.render(<PersonalizedReviewCoach {...props} />));
    return props;
  };

  test("starts with the server story and hides teaching until reflection", () => {
    const props = renderCoach();
    expect(container.textContent).toContain("I watched how this game unfolded.");
    expect(container.textContent).toContain("one moment worth studying");

    act(() => {
      container.querySelector("[data-testid='personalized-review-start']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    expect(props.onChapterSelect).toHaveBeenCalledWith(event, 0);
    expect(container.textContent).toContain("What were you thinking before this move?");
    expect(container.textContent).not.toContain("Your bishop could be taken");
    expect(
      container.querySelector("[data-testid='personalized-reflection-option-not_sure']").tagName
    ).toBe("BUTTON");
  });

  test("shows practical framing before reflection and maps cause roles to board colors", () => {
    const v2Event = {
      ...event,
      teaching: {
        ...event.teaching,
        headline: "You kept control — but left one piece behind",
        practical_lead: "You were already winning and Bh6 did not throw the game away.",
        visual: {
          arrows: [["c2", "a1"], ["a1", "d1"]],
          highlights: ["a1"],
          relationship_arrows: [
            { from: "c2", to: "a1", role: "threat" },
            { from: "a1", to: "d1", role: "safe_move" },
            { from: "d5", to: "f6", role: "opportunity" },
          ],
        },
      },
    };
    renderCoach({ events: [v2Event] });
    act(() => {
      container.querySelector("[data-testid='personalized-review-start']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(container.textContent).toContain("You kept control");
    expect(container.textContent).toContain("did not throw the game away");
    expect(container.textContent).not.toContain(v2Event.teaching.caption);
    expect(boardArrowsForReviewVisual(v2Event.teaching.visual)).toEqual([
      ["c2", "a1", "amber"],
      ["a1", "d1", "green"],
      ["d5", "f6", "blue"],
    ]);
  });

  test("submits exact server option IDs before revealing and shows visuals", async () => {
    global.fetch.mockResolvedValue({
      ok: true,
      json: async () => ({ selected_option_id: "thought_piece_safe" }),
    });
    const props = renderCoach();
    act(() => {
      container.querySelector("[data-testid='personalized-review-start']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    await act(async () => {
      container.querySelector(
        "[data-testid='personalized-reflection-option-thought_piece_safe']"
      ).dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });

    const request = JSON.parse(global.fetch.mock.calls[0][1].body);
    expect(request.event_id).toBe(EVENT_ID);
    expect(request.prompt_id).toBe("prompt");
    expect(request.shown_option_ids).toEqual([
      "thought_piece_safe",
      "not_sure",
      "none_of_these",
    ]);
    expect(request.answered_before_reveal).toBe(true);
    expect(container.textContent).toContain("Your bishop could be taken");
    expect(container.textContent).toContain("Check whether a defender can actually move");

    act(() => {
      container.querySelector("[data-testid='personalized-review-show-visual']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(props.onShowVisual).toHaveBeenCalledWith(event.teaching.visual);
  });

  test("restores an existing answer on refresh without resubmitting", () => {
    renderCoach({
      reflectionResponses: [{
        event_id: EVENT_ID,
        prompt_id: "prompt",
        selected_option_id: "not_sure",
        answered_before_reveal: true,
      }],
    });
    act(() => {
      container.querySelector("[data-testid='personalized-review-start']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(container.textContent).toContain("Not sure what to do");
    expect(container.textContent).toContain("Your bishop could be taken");
    expect(global.fetch).not.toHaveBeenCalled();
  });

  test("a trap's bait moment says what it is and answers the student's reason", () => {
    const trapEvent = {
      ...event,
      teaching: {
        ...event.teaching,
        moment_label: "A trap you walked into",
        principle: "Next time, take the knight with Nxd4 or castle instead of taking the pawn.",
      },
    };
    const trapPrompt = {
      ...prompt,
      options: [
        {
          id: "took_free_material",
          label: "I saw a free pawn and took it",
          reply: "That is what the trap counts on: the pawn was left there for you to take.",
        },
        ...prompt.options.slice(1),
      ],
    };
    renderCoach({
      events: [trapEvent],
      prompts: [trapPrompt],
      reflectionResponses: [{
        event_id: EVENT_ID,
        prompt_id: "prompt",
        selected_option_id: "took_free_material",
        answered_before_reveal: true,
      }],
    });
    act(() => {
      container.querySelector("[data-testid='personalized-review-start']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(container.textContent).toContain("A trap you walked into");
    expect(container.textContent).not.toContain("The moment that changed the game");
    expect(
      container.querySelector("[data-testid='personalized-answer-reply']").textContent
    ).toBe("That is what the trap counts on: the pawn was left there for you to take.");
    expect(
      container.querySelector("[data-testid='personalized-keep-line']").textContent
    ).toContain("Next time, take the knight with Nxd4 or castle");
  });

  test("an answer without a reply shows no reply line", () => {
    renderCoach({
      reflectionResponses: [{
        event_id: EVENT_ID,
        prompt_id: "prompt",
        selected_option_id: "not_sure",
        answered_before_reveal: true,
      }],
    });
    act(() => {
      container.querySelector("[data-testid='personalized-review-start']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(container.querySelector("[data-testid='personalized-answer-reply']")).toBeNull();
  });

  test("reveals the exact candidate comparison and delegates one board replay", () => {
    const comparison = {
      headline: "Count both sides of the trade",
      played: { summary: "Qxd5 loses the queen after Rxd5.", moves: ["Qxd5", "Rxd5"] },
      stronger: { summary: "Qa1 keeps the queen safe.", moves: ["Qa1", "Kf7"] },
      memory_cue: "Count what comes back before starting a capture.",
    };
    const onCompareCandidate = jest.fn();
    renderCoach({
      moves: Array.from({ length: 23 }, (_, index) => (
        index === 22
          ? { fen_before: "fen-before", candidate_comparison: comparison }
          : {}
      )),
      onCompareCandidate,
      reflectionResponses: [{
        event_id: EVENT_ID,
        prompt_id: "prompt",
        selected_option_id: "not_sure",
      }],
    });
    act(() => {
      container.querySelector("[data-testid='personalized-review-start']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(container.textContent).toContain(comparison.headline);
    act(() => {
      container.querySelector("[data-testid='candidate-comparison-play']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(onCompareCandidate).toHaveBeenCalledWith(comparison, "fen-before", 22);
  });

  test("finishes with one takeaway and routes the canonical next action", () => {
    const props = renderCoach({
      reflectionResponses: [{
        event_id: EVENT_ID,
        prompt_id: "prompt",
        selected_option_id: "not_sure",
      }],
    });
    act(() => {
      container.querySelector("[data-testid='personalized-review-start']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    act(() => {
      container.querySelector("[data-testid='personalized-review-continue']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(container.textContent).toContain("What I want you to take forward");
    expect(container.textContent).toContain("check whether every piece is safe");

    act(() => {
      container.querySelector("[data-testid='personalized-review-next-action']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(props.onNavigate).toHaveBeenCalledWith(
      "/training/pattern/piece_safety"
    );
  });

  test("keeps the explanation hidden and offers retry when save fails", async () => {
    global.fetch.mockResolvedValue({ ok: false });
    renderCoach();
    act(() => {
      container.querySelector("[data-testid='personalized-review-start']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    await act(async () => {
      container.querySelector("[data-testid='personalized-reflection-option-not_sure']")
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(container.querySelector("[role='alert']").textContent).toContain(
      "couldn't save"
    );
    expect(container.textContent).not.toContain("Your bishop could be taken");
  });
});

// docs/review_tap_reflection_scope.md
describe("PersonalizedReviewCoach — tap reflection", () => {
  const tapMoment = { ...ne2Moment, key: EVENT_ID };
  let container;
  let root;
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    global.fetch = jest.fn();
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); });
  const btn = (name) => [...container.querySelectorAll("button")].find((b) => b.textContent.trim() === name);
  const sq = (label) => container.querySelector(`button[aria-label="${label}"]`);
  const click = (el) => act(() => { el.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
  const renderCoach = (tapResponses = []) => act(() => root.render(
    <PersonalizedReviewCoach gameId="game" plan={plan} events={[event]} prompts={[prompt]}
      reflectionResponses={[]} tapMoments={[tapMoment]} tapResponses={tapResponses} />
  ));

  test("a moment the board can grade shows the tap flow instead of the option buttons", () => {
    renderCoach();
    click(container.querySelector('[data-testid="personalized-review-start"]'));
    expect(container.querySelector('[data-testid="personalized-tap-reflection"]')).toBeTruthy();
    expect(container.querySelector('[data-testid="personalized-reflection-option-not_sure"]')).toBeNull();
    expect(container.textContent).toContain("What was Ne2 for?");
  });

  test("answers go to the server, and the reveal shows the summary and the cause's line", async () => {
    global.fetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        success: true, event_id: EVENT_ID, cause: "not_looking",
        keep_line: "Before any piece lands, look from that square: pieces close by, knight jumps, and long lines.",
        summary: ["You found his knight on e5 when you looked.", "In the game you didn't see it."],
      }),
    });
    renderCoach();
    click(container.querySelector('[data-testid="personalized-review-start"]'));
    click(btn("Not sure"));
    click(sq("e5 black knight"));
    click(btn("Done"));
    click(btn("No, I didn't see it"));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); });
    const [url, init] = global.fetch.mock.calls[0];
    expect(url).toBe("/api/reflect/v2/game-review-tap");
    expect(JSON.parse(init.body)).toEqual({
      game_id: "game", event_id: EVENT_ID, picks: [], tapped: ["e5"], seen_in_game: "no", better: [],
    });
    click(btn("See the explanation"));
    expect(container.querySelector('[data-testid="personalized-tap-summary"]').textContent)
      .toContain("You found his knight on e5 when you looked.");
    expect(container.querySelector('[data-testid="personalized-keep-line"]').textContent)
      .toContain("Before any piece lands, look from that square");
    expect(container.textContent).toContain(event.teaching.caption);
  });

  test("an earlier tap answer goes straight to the reveal, and an unclear answer keeps the principle", () => {
    renderCoach([{
      event_id: EVENT_ID, cause: null, keep_line: null,
      summary: ["When you looked, you didn't find his knight on e5.", "You weren't sure if you saw it in the game."],
    }]);
    click(container.querySelector('[data-testid="personalized-review-start"]'));
    expect(container.querySelector('[data-testid="personalized-tap-reflection"]')).toBeNull();
    expect(container.querySelector('[data-testid="personalized-keep-line"]').textContent)
      .toContain(event.teaching.principle);
  });
});


describe("PersonalizedReviewCoach — a card that reads out a stored engine line", () => {
let container;
let root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  global.fetch = jest.fn();
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  jest.restoreAllMocks();
});
const renderCoach = (overrides = {}) => {
  const props = {
    gameId: "game", plan, events: [event], prompts: [prompt], reflectionResponses: [],
    onChapterSelect: jest.fn(), onShowVisual: jest.fn(), onNavigate: jest.fn(), onReplay: jest.fn(),
    ...overrides,
  };
  act(() => root.render(<PersonalizedReviewCoach {...props} />));
  return props;
};
  const lineEvent = {
    ...event,
    move: { ply: 35, number: 18, san: "Qd2", actor: "user" },
    teaching: {
      caption: "After Qd2, the line is Qd2, Nc4, Qc1, Ba3, Rd2. When every recapture is counted, you give up a rook.",
      principle: "Before starting a capture sequence, count every recapture to the end.",
      visual: { arrows: [["a5", "c4"]], highlights: ["c4"] },
      explain_from_engine: true,
    },
  };
  const answered = [{
    event_id: EVENT_ID, prompt_id: "prompt", selected_option_id: "not_sure", answered_before_reveal: true,
  }];
  const flush = async () => {
    await act(async () => { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); });
  };
  const start = () => act(() => {
    container.querySelector("[data-testid='personalized-review-start']")
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });

  test("shows the engine's reason, draws its arrows, and never the stored line", async () => {
    global.fetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        found: true,
        direction: "missed",
        text: "d6 was the move. Both moves allow Nc4, but after d6 you answer it with Qb3 and trade queens.",
        arrows: [{ from: "d5", to: "d6" }, { from: "a5", to: "c4" }, { from: "c2", to: "b3" }],
      }),
    });
    const props = renderCoach({ events: [lineEvent], reflectionResponses: answered });
    start();
    await flush();
    expect(global.fetch.mock.calls[0][0]).toBe("/api/coach/why/game/18?san=Qd2&opponent=false");
    expect(container.querySelector("[data-testid='engine-reason-text']").textContent)
      .toContain("after d6 you answer it with Qb3");
    expect(container.textContent).not.toContain("the line is");
    expect(container.textContent).not.toContain("count every recapture");
    expect(container.querySelector("[data-testid='personalized-review-show-visual']")).toBeNull();
    const drawn = props.onShowVisual.mock.calls.at(-1)[0];
    expect(boardArrowsForReviewVisual(drawn)).toEqual([
      ["d5", "d6", "green"], ["a5", "c4", "amber"], ["c2", "b3", "blue"],
    ]);
  });

  test("when the engine has no reason, names the better move and invents nothing", async () => {
    global.fetch.mockResolvedValue({
      ok: true,
      json: async () => ({ found: false, reason: "no_mechanism", better_move: "d6" }),
    });
    const props = renderCoach({ events: [lineEvent], reflectionResponses: answered });
    start();
    await flush();
    expect(container.querySelector("[data-testid='engine-reason-none']").textContent)
      .toBe("d6 was the stronger move here. I can't put the reason into words yet.");
    expect(container.textContent).not.toContain("the line is");
    expect(props.onShowVisual).not.toHaveBeenCalled();
  });

  test("an opponent's card asks about the opponent's move", async () => {
    global.fetch.mockResolvedValue({ ok: false, status: 404, json: async () => ({}) });
    renderCoach({
      events: [{ ...lineEvent, move: { ...lineEvent.move, actor: "opponent" } }],
      reflectionResponses: answered,
    });
    start();
    await flush();
    expect(global.fetch.mock.calls[0][0]).toContain("&opponent=true");
    expect(container.querySelector("[data-testid='engine-reason-none']")).not.toBeNull();
  });
});
