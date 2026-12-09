import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { Chessground as mockedChessground } from "chessground";

import LichessBoard from "./LichessBoard";

const mockGround = {
  set: jest.fn(),
  destroy: jest.fn(),
  setAutoShapes: jest.fn(),
};
jest.mock("chessground", () => ({ Chessground: jest.fn() }));
jest.mock("framer-motion", () => ({
  motion: { div: ({ children, ...props }) => <div {...props}>{children}</div> },
}));
jest.mock("./BoardCoordinates", () => () => null);

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";

describe("LichessBoard dynamic controls", () => {
  let container;
  let root;
  let boardApi;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    boardApi = React.createRef();
    mockGround.set.mockReset();
    mockGround.destroy.mockReset();
    mockGround.setAutoShapes.mockReset();
    mockedChessground.mockReset();
    mockedChessground.mockReturnValue(mockGround);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  test("a FEN update preserves the requested movable color", async () => {
    await act(async () => root.render(
      <LichessBoard ref={boardApi} fen={START} movableColor="black" showDests />
    ));
    expect(boardApi.current.getGround()).toBe(mockGround);
    mockGround.set.mockClear();

    await act(async () => root.render(
      <LichessBoard ref={boardApi} fen={AFTER_E4} movableColor="black" showDests />
    ));
    expect(boardApi.current.getGround()).toBe(mockGround);

    expect(mockGround.set).toHaveBeenCalled();
    const update = mockGround.set.mock.calls.at(-1)[0];
    expect(update.fen).toBe(AFTER_E4);
    expect(update.movable.color).toBe("black");
    expect(update.movable.dests.size).toBeGreaterThan(0);
  });

  test("changing showDests updates controls without recreating the board", async () => {
    await act(async () => root.render(
      <LichessBoard ref={boardApi} fen={AFTER_E4} movableColor="black" showDests />
    ));
    mockGround.set.mockClear();
    mockedChessground.mockClear();

    await act(async () => root.render(
      <LichessBoard ref={boardApi} fen={AFTER_E4} movableColor="black" showDests={false} />
    ));

    expect(mockedChessground).not.toHaveBeenCalled();
    const update = mockGround.set.mock.calls.at(-1)[0];
    expect(update.movable.showDests).toBe(false);
    expect(update.movable.dests.size).toBe(10);
  });

  // "Just play" hides the dots; until 2026-12-09 it also emptied the legal
  // moves, so every piece snapped back.
  test("hiding the dots still lets the player move", async () => {
    await act(async () => root.render(
      <LichessBoard fen={START} interactive viewOnly={false} showDests={false} />
    ));
    const start = mockedChessground.mock.calls.at(-1)[1];
    expect(start.movable.showDests).toBe(false);
    expect(start.movable.dests.get("e2")).toEqual(expect.arrayContaining(["e3", "e4"]));

    await act(async () => root.render(
      <LichessBoard fen={AFTER_E4} interactive viewOnly={false} showDests={false} />
    ));
    const update = mockGround.set.mock.calls.at(-1)[0];
    expect(update.movable.showDests).toBe(false);
    expect(update.movable.dests.get("e7")).toEqual(expect.arrayContaining(["e6", "e5"]));
  });

  // Every read-only board in the app passes one of these sets of props.
  test.each([
    ["a picture of a position", { viewOnly: true, interactive: false }],
    ["a locked board", { viewOnly: false, interactive: false }],
    ["a tap-only board", { selectionOnly: true }],
  ])("%s stays unmovable", async (_, props) => {
    await act(async () => root.render(
      <LichessBoard fen={START} showDests={false} {...props} />
    ));
    await act(async () => root.render(
      <LichessBoard fen={AFTER_E4} showDests={false} {...props} />
    ));
    const configs = [
      ...mockedChessground.mock.calls.map((call) => call[1]),
      ...mockGround.set.mock.calls.map((call) => call[0]),
    ].filter((config) => config.movable);
    expect(configs.length).toBeGreaterThan(0);
    configs.forEach((config) => {
      expect(config.movable.color).toBeUndefined();
      expect(config.movable.dests.size).toBe(0);
    });
  });

  test("variation playback reports completion after its final legal move", async () => {
    jest.useFakeTimers();
    const onStep = jest.fn();
    const onComplete = jest.fn();
    await act(async () => root.render(
      <LichessBoard ref={boardApi} fen={START} />
    ));

    act(() => {
      boardApi.current.playVariation(START, ["e4", "e5"], {
        stepDelayMs: 10,
        onStep,
        onComplete,
      });
      jest.advanceTimersByTime(420);
    });

    expect(onStep).toHaveBeenCalledWith(-1, null);
    expect(onStep).toHaveBeenCalledTimes(3);
    expect(onComplete).toHaveBeenCalledTimes(1);
    jest.useRealTimers();
  });
});
