/**
 * The setup screen must follow the backend's own answer about what is allowed.
 *
 * Measured on live prod 2026-12-09: a free student who had already used
 * today's coached game, arriving from "Play from here" with a position chosen
 * out of one of his own games, saw a primary button reading "See coaching
 * access" that navigated to /pricing — while the very same
 * /coach/play/experience payload said `access.play.allowed: true`. The product
 * refused something it allows, and the position went nowhere.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

// `mock`-prefixed: jest hoists the factory above this declaration.
const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({ useNavigate: () => mockNavigate }), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });

import UnifiedCoachPlaySetup from "./UnifiedCoachPlaySetup";

const experience = (coachAllowed, playAllowed) => ({
  experience_version: "unified_v1",
  access: {
    coach: coachAllowed
      ? { allowed: true, limit: 1, used_today: 0 }
      : {
          allowed: false,
          reason: "daily_pwc_limit_reached",
          message: "You've used today's free Play with Coach session.",
          upgrade_url: "/pricing",
        },
    play: { allowed: playAllowed, reason: null },
  },
  coaching_context: null,
});

const baseProps = {
  user: { user_id: "student-1" },
  loading: false,
  experienceLoading: false,
  upgradeInfo: null,
  practiceMode: true,
  practicePosition: { fen: "r4r2/ppp1b1pk/2n1Q1NB/8/3qn3/8/PPP2PPP/R4RK1 b - - 4 16" },
  selectedColor: "black",
  setSelectedColor: jest.fn(),
  selectedOpening: null,
  setSelectedOpening: jest.fn(),
  timeControl: "15+10",
  onModeSelected: jest.fn(),
};

describe("UnifiedCoachPlaySetup — the coach gate", () => {
  let container;
  let root;
  let startGame;
  let setGameMode;

  const render = (props) => {
    act(() => {
      root.render(<UnifiedCoachPlaySetup {...baseProps} {...props} />);
    });
  };
  const startButton = () => container.querySelector('[data-testid="unified-start-game"]');

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockNavigate.mockClear();
    startGame = jest.fn();
    setGameMode = jest.fn();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("plays the position without coaching when play is allowed", () => {
    render({
      gameMode: "coach",
      setGameMode,
      startGame,
      experienceConfig: experience(false, true),
    });

    const button = startButton();
    expect(button.textContent).toBe("Replay this position without coaching");

    act(() => button.click());

    expect(startGame).toHaveBeenCalledWith({ gameMode: "play" });
    expect(setGameMode).toHaveBeenCalledWith("play");
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it("says why the coach is quiet, and still offers the upgrade", () => {
    render({
      gameMode: "coach",
      setGameMode,
      startGame,
      experienceConfig: experience(false, true),
    });

    const note = container.querySelector('[data-testid="unified-coach-gated-note"]');
    expect(note).not.toBeNull();
    expect(note.textContent).toContain("You've used today's free Play with Coach session.");
    expect(note.textContent).toContain("won’t talk");

    act(() => container.querySelector('[data-testid="unified-coach-gated-upgrade"]').click());
    expect(mockNavigate).toHaveBeenCalledWith("/pricing");
    expect(startGame).not.toHaveBeenCalled();
  });

  it("goes to pricing only when the backend blocks playing too", () => {
    render({
      gameMode: "coach",
      setGameMode,
      startGame,
      experienceConfig: experience(false, false),
    });

    const button = startButton();
    expect(button.textContent).toBe("See coaching access");

    act(() => button.click());

    expect(mockNavigate).toHaveBeenCalledWith("/pricing");
    expect(startGame).not.toHaveBeenCalled();
  });

  it("is unchanged when coaching is allowed", () => {
    render({
      gameMode: "coach",
      setGameMode,
      startGame,
      experienceConfig: experience(true, true),
    });

    const button = startButton();
    expect(button.textContent).toBe("Replay this position");
    expect(container.querySelector('[data-testid="unified-coach-gated-note"]')).toBeNull();

    act(() => button.click());

    expect(startGame).toHaveBeenCalledWith();
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it("treats an absent play answer as allowed rather than blocked", () => {
    const config = experience(false, true);
    delete config.access.play;
    render({ gameMode: "coach", setGameMode, startGame, experienceConfig: config });

    act(() => startButton().click());

    expect(startGame).toHaveBeenCalledWith({ gameMode: "play" });
    expect(mockNavigate).not.toHaveBeenCalled();
  });
});
