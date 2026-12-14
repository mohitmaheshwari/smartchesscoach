import React, { act } from "react";
import { createRoot } from "react-dom/client";

import UnifiedCoachPanel from "./UnifiedCoachPanel";

jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
}), { virtual: true });
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, ...props }) => <button {...props}>{children}</button>,
}), { virtual: true });
jest.mock("lucide-react", () => new Proxy({}, {
  get: () => (props) => <span {...props} />,
}));


describe("UnifiedCoachPanel", () => {
  let container;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  const renderPanel = (overrides = {}) => {
    const props = {
      gameMode: "coach",
      coachingContext: {
        primary_focus: {
          label: "Piece safety",
          instruction_text: "Before moving, check what can take your piece.",
        },
      },
      activeMoment: null,
      stripMoment: null,
      pendingMove: null,
      isPlayerTurn: true,
      isCoachThinking: false,
      gameOver: false,
      gameResult: null,
      summary: null,
      canExplainLastMove: true,
      helpAnswer: null,
      helpLoading: false,
      onAskCoach: jest.fn(),
      onDismissHelp: jest.fn(),
      onTryAnother: jest.fn(),
      onPlayAnyway: jest.fn(),
      onNewGame: jest.fn(),
      ...overrides,
    };
    act(() => root.render(<UnifiedCoachPanel {...props} />));
    return props;
  };

  test("a critical moment has two immediate, explicit exits", () => {
    const props = renderPanel({
      activeMoment: {
        text: "Qh5 leaves your queen open to Nxh5.",
        instruction: "Check every reply before you commit.",
      },
      pendingMove: { san: "Qh5" },
    });

    act(() => {
      container.querySelector('[data-testid="unified-try-another"]').click();
      container.querySelector('[data-testid="unified-play-anyway"]').click();
    });

    expect(props.onTryAnother).toHaveBeenCalledTimes(1);
    expect(props.onPlayAnyway).toHaveBeenCalledTimes(1);
    expect(container.textContent).not.toMatch(/tap clock/i);
  });

  test("the first words of a game are true on move one", () => {
    const spoken = () => container.querySelector('[data-testid="unified-speech"]')?.textContent;
    renderPanel({ userColor: "white", moveHistory: [] });
    expect(spoken()).toMatch(/^You start\./);
    expect(container.textContent).not.toContain("check what can take your piece");
    expect(container.textContent).toContain("Today we’re working on piece safety");
    renderPanel({ userColor: "black", moveHistory: [], isPlayerTurn: false });
    expect(spoken()).toBe("I’ll start.");
    renderPanel({ userColor: "black", moveHistory: [{ move: "e4", by: "coach" }] });
    expect(spoken()).toMatch(/^I’ve made the first move\./);
    renderPanel({ userColor: "black", moveHistory: [{ move: "e4", by: "coach" }, { move: "e5", by: "player" }] });
    expect(spoken()).toBeUndefined();
  });

  test("waits while the opening card is speaking, but still stops a blunder", () => {
    const openingVoice = { practising: true, speaking: true, judging: false };
    renderPanel({ openingVoice, stripMoment: { text: "A second voice." }, threat: "A third voice." });
    expect(container.textContent).not.toMatch(/Today we|A second voice|A third voice/);
    renderPanel({ openingVoice, activeMoment: { text: "Your queen is open." }, pendingMove: { san: "Qh5" } });
    expect(container.textContent).toContain("Before you play Qh5");
    renderPanel({ openingVoice: { practising: true, speaking: false } });
    expect(container.textContent).toContain("Your move");
  });

  test("a real loss names what took it and offers the move back", () => {
    const onTakeBack = jest.fn();
    const onPlayOn = jest.fn();
    renderPanel({
      takeBack: { text: "My pawn took your bishop on c4." }, onTakeBack, onPlayOn,
      threat: "I'm attacking your knight on f3 now.",
    });
    expect(container.textContent).toContain("My pawn took your bishop on c4.");
    expect(container.textContent).not.toContain("attacking your knight");
    act(() => {
      container.querySelector('[data-testid="unified-take-back"]').click();
      container.querySelector('[data-testid="unified-play-on"]').click();
    });
    expect(onTakeBack).toHaveBeenCalledTimes(1);
    expect(onPlayOn).toHaveBeenCalledTimes(1);
  });

  test("what I could do is put right once I have moved", () => {
    const stripMoment = { text: "That lets me take your pawn on e4." };
    const mine = { move: "Nf3", uci: "g1f3", by: "player" };
    renderPanel({ stripMoment, moveHistory: [mine] });
    expect(container.textContent).toContain("That lets me take your pawn on e4.");
    renderPanel({ stripMoment, moveHistory: [{ move: "d5", uci: "d7d5", by: "coach" }], coachHasAnswered: false });
    expect(container.textContent).toContain("That lets me take your pawn on e4.");
    renderPanel({ stripMoment, coachHasAnswered: true, moveHistory: [mine, { move: "Nf6", uci: "g8f6", by: "coach" }] });
    expect(container.textContent).toContain("I could have taken your pawn on e4.");
    renderPanel({ stripMoment, coachHasAnswered: true, moveHistory: [mine, { move: "dxe4", uci: "d5e4", by: "coach" }] });
    expect(container.textContent).toContain("That let me take your pawn on e4.");
  });

  test("a pawn I could take next is spoken of in the past once I have moved", () => {
    const stripMoment = { text: "Your king was guarding the pawn on d2. Now I can take it." };
    const after = (uci) => [{ move: "Kf2", uci: "e1f2", by: "player" }, { move: "Q", uci, by: "coach" }];
    renderPanel({ stripMoment, coachHasAnswered: true, moveHistory: after("b4d2") });
    expect(container.textContent).toContain("pawn on d2. Then I took it.");
    renderPanel({ stripMoment, coachHasAnswered: true, moveHistory: after("b4c5") });
    expect(container.textContent).toContain("pawn on d2. I could have taken it.");
  });

  test("a good move is explained, and gives way to anything more pressing", () => {
    const goodMove = "Your knight comes out and looks at my pawn on e5.";
    const moveHistory = [{ move: "Nf3", by: "player" }];
    renderPanel({ goodMove, moveHistory });
    expect(container.textContent).toContain(goodMove);
    renderPanel({ goodMove, moveHistory, threat: "I'm attacking your bishop on g4 now." });
    expect(container.textContent).not.toContain(goodMove);
    renderPanel({ goodMove, moveHistory, stripMoment: { text: "Bg4 was a small mistake." } });
    expect(container.textContent).not.toContain(goodMove);
    renderPanel({ goodMove, moveHistory, openingVoice: { practising: true, speaking: false } });
    expect(container.textContent).not.toContain(goodMove);
  });

  test("what the coach now threatens comes before talk about the student's move", () => {
    const props = {
      threat: "I'm attacking your bishop on g4 now.",
      stripMoment: { text: "Bg4 was a small mistake." },
    };
    renderPanel(props);
    expect(container.textContent).toContain("attacking your bishop on g4");
    expect(container.textContent).not.toContain("small mistake");
    // A move being stopped still comes first.
    renderPanel({ ...props, activeMoment: { text: "Are you sure?" }, pendingMove: { san: "Qh5" } });
    expect(container.textContent).toContain("Are you sure?");
    expect(container.textContent).not.toContain("bishop on g4");
  });

  describe("a position from the student's own games", () => {
    const practiceObjective = {
      objectiveKey: "missed_tactic",
      question: "What can you win here?",
      recall: "You had this against a friend last week.",
    };
    const practiceVerdict = { verdict: "met", coaching: "Yes, you saw the free rook." };

    test("asks its question until the student has moved", () => {
      renderPanel({ practiceObjective });
      expect(container.textContent).toContain("What can you win here?");
      expect(container.textContent).toContain("against a friend last week");
      renderPanel({ practiceObjective, moveHistory: [{ by: "player", move: "Rxe8" }] });
      expect(container.textContent).not.toContain("What can you win here?");
    });

    test("answers that one move, then lets the game go on", () => {
      const mine = { by: "player", move: "Rxe8" };
      const props = { practiceObjective, practiceVerdict, threat: "I'm attacking your rook on a1 now." };
      renderPanel({ ...props, moveHistory: [mine] });
      expect(container.textContent).toContain("you saw the free rook");
      renderPanel({ ...props, moveHistory: [mine, { by: "coach", move: "Nf6" }, mine] });
      expect(container.textContent).not.toContain("you saw the free rook");
      expect(container.textContent).toContain("rook on a1");
    });
  });

  test("play mode stays explicitly silent even if a moment is supplied", () => {
    renderPanel({
      gameMode: "play",
      activeMoment: { text: "This must not leak." },
      pendingMove: { san: "Qh5" },
    });

    expect(container.textContent).toContain("Your game. No hints.");
    expect(container.textContent).not.toContain("This must not leak.");
    expect(
      container.querySelector('[data-testid="unified-play-anyway"]')
    ).toBeNull();
  });

  test("postgame shows one story and one next action", () => {
    renderPanel({
      gameOver: true,
      gameResult: "loss",
      summary: {
        has_data: true,
        pattern_verdict: {
          message: "You protected your pieces more often, but missed one late check.",
          detail: "Keep the same scan for the full game.",
          cta_label: "Practise this check",
        },
      },
    });

    expect(container.textContent).toMatch(/protected your pieces/i);
    const buttons = container.querySelectorAll("button");
    expect(buttons).toHaveLength(1);
    expect(buttons[0].textContent).toContain("Practise this check");
  });

  test("postgame prefers the unified focus story and canonical next action", () => {
    renderPanel({
      gameOver: true,
      summary: {
        has_data: true,
        coach_summary: "Legacy summary that should not win.",
        unified_summary: {
          focus_label: "Piece safety",
          story: "Your piece safety work showed up in 1 verified moment today.",
          detail: "Moving the bishop leaves your knight on e5 undefended.",
          next_action: {
            label: "Practise this check",
            href: "/training/pattern/piece_safety",
          },
        },
      },
    });

    expect(container.textContent).toContain("Today’s work: Piece safety");
    expect(container.textContent).toContain("1 verified moment");
    expect(container.textContent).not.toContain("Legacy summary");
    const buttons = [...container.querySelectorAll("button")].map((b) => b.textContent);
    expect(buttons).toEqual(["Practise this check", "Play again"]);
  });

  test("every finished game ends on one idea, said as a principle", () => {
    renderPanel({
      gameOver: true,
      gameResult: "loss",
      summary: {
        has_data: true,
        unified_summary: {
          focus_label: "Piece safety",
          story: "The move that cost you most was Ng5.",
          idea: {
            case: "new",
            lead: null,
            headline: "Today's idea: Find unprotected pieces.",
            principle: "A piece with no protector is loose. Keep yours protected and hunt theirs.",
            proof: "On move 3 you played Ng5. After it, I could take your knight on g5.",
            action: { label: "Learn it now", href: "/learn-the-moves?class=loose_pieces" },
          },
          next_action: { label: "Learn it now", href: "/learn-the-moves?class=loose_pieces" },
        },
      },
    });
    const idea = container.querySelector('[data-testid="unified-game-idea"]');
    expect(idea.getAttribute("data-case")).toBe("new");
    expect(idea.textContent).toContain("Today's idea: Find unprotected pieces.");
    expect(idea.textContent).toContain("A piece with no protector is loose.");
    expect(idea.textContent).toContain("On move 3 you played Ng5.");
    expect(container.textContent).toContain("Thanks for the game.");
    expect(container.textContent).not.toContain("Good game.");
    // The move alone and the plan's label are not said as well.
    expect(container.textContent).not.toContain("cost you most");
    expect(container.textContent).not.toContain("Today’s work");
    const buttons = [...container.querySelectorAll("button")].map((b) => b.textContent);
    expect(buttons).toEqual(["Learn it now", "Play again"]);
  });

  test("an answer the student asked for owns the panel", () => {
    const props = renderPanel({
      helpAnswer: { action: "explain_last_move", answer: "I moved my rook to e8." },
      stripMoment: { text: "Qh5 was a small mistake." },
      threat: "I'm attacking your pawn now.",
    });
    expect(container.textContent).toContain("About my last move:");
    expect(container.textContent).toContain("I moved my rook to e8.");
    expect(container.textContent).not.toMatch(/small mistake|attacking your pawn/);
    act(() => Array.from(container.querySelectorAll("button"))
      .find((button) => button.textContent === "Got it").click());
    expect(props.onDismissHelp).toHaveBeenCalledTimes(1);
  });
});
