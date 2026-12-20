/**
 * With reduced motion, the board shows the move in its first paint.
 *
 * Rendered to a string: no effect runs there, so this sees exactly the first
 * paint. Before, the first paint was the position without the move and an
 * effect stepped to it afterwards.
 */
import React from "react";
import { renderToString } from "react-dom/server";

import MomentBoard from "./MomentBoard";

let mockReduce = true;
jest.mock("react-router-dom", () => ({ Link: ({ children }) => <>{children}</> }), { virtual: true });
jest.mock("@/components/LichessBoard", () => (props) => <div data-testid="board" data-fen={props.fen} />, { virtual: true });
jest.mock("framer-motion", () => ({ useReducedMotion: () => mockReduce }));

/* 1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5, White to play Nxe5. */
const FEN = "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4";
const MOMENT = { id: "m1", fen: FEN, orientation: "white", played: { uci: "f3e5", san: "Nxe5" },
  note: "Your knight on e5 could be taken here.", href: null };

describe("MomentBoard first paint", () => {
  it("shows the played move at once when motion is reduced", () => {
    mockReduce = true;
    const html = renderToString(<MomentBoard moment={MOMENT} />);
    expect(html).toContain("You played Nxe5.");
    expect(html).not.toContain(`data-fen="${FEN}"`);
  });

  it("starts on the position when motion is allowed, and plays the move later", () => {
    mockReduce = false;
    const html = renderToString(<MomentBoard moment={MOMENT} />);
    expect(html).toContain("Your knight on e5 could be taken here.");
    expect(html).toContain(`data-fen="${FEN}"`);
  });

  it("starts on the position when autoPlay is off, even with reduced motion", () => {
    mockReduce = true;
    const html = renderToString(<MomentBoard moment={MOMENT} autoPlay={false} />);
    expect(html).toContain(`data-fen="${FEN}"`);
  });
});
