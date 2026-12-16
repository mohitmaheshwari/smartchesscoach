/**
 * The board must follow the position it is given, with the exact props the
 * live Lichess game screen passes (PlayVsHuman.jsx:589).
 *
 * Reported from a real game: tapping a move in the list, or the prev/next
 * buttons, left the pieces where they were. PlayVsHuman hands the board the
 * right FEN (PlayVsHumanMoveNav.test.jsx proves that), so the question this
 * asks is whether the board acts on it.
 */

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

const AFTER_NC6 = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 4 3";
const AFTER_NF3 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 3 2";
const AFTER_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 2 2";

// Exactly what the live game screen passes, including the two props that flip
// the moment the player steps off the live position.
const live = (fen, atLiveAndOurTurn) => (
  <LichessBoard
    fen={fen}
    orientation="white"
    onMove={() => {}}
    interactive={atLiveAndOurTurn}
    viewOnly={!atLiveAndOurTurn}
    movableColor="white"
    arrows={[]}
    circles={[]}
    highlights={[]}
    showCoordinates={false}
    edgeCoordinates
    disableArrows
  />
);

describe("the live Lichess board follows the move list", () => {
  let container;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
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

  const fenHandedToTheBoard = () => {
    const withFen = mockGround.set.mock.calls
      .map(([config]) => config)
      .filter((config) => config && config.fen);
    if (withFen.length) return withFen.at(-1).fen;
    const created = mockedChessground.mock.calls.at(-1);
    return created ? created[1].fen : null;
  };

  test("stepping back from the live position moves the pieces", async () => {
    await act(async () => root.render(live(AFTER_NC6, true)));
    expect(fenHandedToTheBoard()).toBe(AFTER_NC6);

    mockGround.set.mockClear();
    mockedChessground.mockClear();

    // The player taps the previous move: the FEN goes back one half-move and,
    // because they are no longer on the live position, the screen also turns
    // interactivity off in the same render.
    await act(async () => root.render(live(AFTER_NF3, false)));
    expect(fenHandedToTheBoard()).toBe(AFTER_NF3);

    mockGround.set.mockClear();
    mockedChessground.mockClear();

    await act(async () => root.render(live(AFTER_E5, false)));
    expect(fenHandedToTheBoard()).toBe(AFTER_E5);
  });

  test("the pieces are frozen while the player is looking at a past move",
    async () => {
      await act(async () => root.render(live(AFTER_NC6, true)));
      mockGround.set.mockClear();
      mockedChessground.mockClear();

      await act(async () => root.render(live(AFTER_NF3, false)));

      // Chronological order across both mocks: the board is re-created when
      // its interactivity changes, so the last word can come from either call.
      const settings = [
        ...mockedChessground.mock.calls.map(([, config], i) => ({
          config, at: mockedChessground.mock.invocationCallOrder[i],
        })),
        ...mockGround.set.mock.calls.map(([config], i) => ({
          config, at: mockGround.set.mock.invocationCallOrder[i],
        })),
      ].filter((entry) => entry.config).sort((a, b) => a.at - b.at);
      const last = settings
        .map((entry) => entry.config)
        .filter((config) => "viewOnly" in config)
        .at(-1);
      expect(last).toBeDefined();
      expect(last.viewOnly).toBe(true);
    });
});
