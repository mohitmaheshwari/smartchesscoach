import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { Chessground as mockedChessground } from "chessground";
import { Chess } from "chess.js";

import * as sounds from "@/lib/chessSounds";
import LichessBoard from "./LichessBoard";

const mockGround = { set: jest.fn(), destroy: jest.fn(), setAutoShapes: jest.fn() };
jest.mock("chessground", () => ({ Chessground: jest.fn() }));
jest.mock("framer-motion", () => ({
  motion: { div: ({ children, ...props }) => <div {...props}>{children}</div> },
}));
jest.mock("./BoardCoordinates", () => () => null);

const at = (...moves) => { const c = new Chess(); moves.forEach((m) => c.move(m)); return c.fen(); };

describe("every board is heard", () => {
  let container, root, played, api;
  const show = (props) => act(async () => root.render(<LichessBoard ref={api} {...props} />));
  /** The player drops a piece, as chessground reports it. */
  const drop = (from, to) => act(async () => {
    mockedChessground.mock.calls.at(-1)[1].movable.events.after(from, to, {});
  });
  const kinds = () => played.mock.calls.map(([k]) => k);

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    jest.spyOn(console, "log").mockImplementation(() => {});
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    api = React.createRef();
    mockedChessground.mockReset();
    mockedChessground.mockReturnValue(mockGround);
    Object.values(mockGround).forEach((f) => f.mockReset());
    // Each test happens long after the one before: the "heard twice" guard is about one moment.
    const start = Date.now() + 1e6 * (1 + Math.floor(Math.random() * 1e3));
    jest.spyOn(Date, "now").mockImplementation(() => start);
    played = jest.spyOn(sounds, "playSound").mockImplementation(() => {});
  });
  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    jest.restoreAllMocks();
    window.localStorage.clear();
  });

  test("silent when it first appears, heard as the line plays forward and back", async () => {
    await show({ fen: at("e4") });
    expect(kinds()).toEqual([]);
    await show({ fen: at("e4", "d5") });
    await show({ fen: at("e4", "d5", "exd5") });
    await show({ fen: at("e4", "d5") });
    expect(kinds()).toEqual(["move", "capture", "back"]);
  });

  test("silent on a jump", async () => {
    await show({ fen: at() });
    await show({ fen: at("e4", "e5", "Nf3") });
    expect(kinds()).toEqual([]);
  });

  test("the player's move is heard at the drop, and not again when the page catches up", async () => {
    await show({ fen: at(), onMove: jest.fn() });
    await drop("e2", "e4");
    expect(kinds()).toEqual(["move"]);
    await show({ fen: at("e4"), onMove: jest.fn() });
    expect(kinds()).toEqual(["move"]);
  });

  test("the coach's reply is heard even when the page shows both moves at once", async () => {
    await show({ fen: at("e4"), movableColor: "black", onMove: jest.fn() });
    await drop("d7", "d5");
    await show({ fen: at("e4", "d5", "exd5"), movableColor: "black", onMove: jest.fn() });
    expect(kinds()).toEqual(["move", "capture"]);
  });

  test("a move the page refuses is heard going back", async () => {
    await show({ fen: at(), onMove: jest.fn() });
    await drop("e2", "e4");
    act(() => api.current.setPosition(at()));
    expect(kinds()).toEqual(["move", "snapback"]);
  });

  test("a judged answer is heard once, and not when the page opens on it", async () => {
    await show({ fen: at(), result: "correct" });
    expect(kinds()).toEqual([]);
    await show({ fen: at(), result: null });
    await show({ fen: at(), result: "wrong" });
    await show({ fen: at(), result: "wrong" });
    expect(kinds()).toEqual(["wrong"]);
  });

  test("a board with sound off stays silent", async () => {
    await show({ fen: at(), sound: false, onMove: jest.fn() });
    await drop("e2", "e4");
    await show({ fen: at("e4", "e5"), sound: false, onMove: jest.fn() });
    expect(kinds()).toEqual([]);
  });

  test("a sound that breaks never stops the move", async () => {
    played.mockRestore();
    window.AudioContext = function Broken() { throw new Error("blocked by browser"); };
    const onMove = jest.fn();
    await show({ fen: at(), onMove });
    act(() => { window.dispatchEvent(new Event("pointerdown")); });
    await drop("e2", "e4");
    expect(onMove).toHaveBeenCalledWith(expect.objectContaining({ san: "e4" }));
    delete window.AudioContext;
  });
});
