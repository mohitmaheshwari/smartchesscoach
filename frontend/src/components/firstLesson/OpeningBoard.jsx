import { useEffect, useMemo, useState } from "react";
import { Chess } from "chess.js";
import LichessBoard from "@/components/LichessBoard";

const MOVES = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6", "O-O"];

const prefersStill = () =>
  Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);

/** A quiet game starting beside the hello. Decoration: it says nothing. */
export default function OpeningBoard() {
  const steps = useMemo(() => {
    const game = new Chess();
    const out = [{ fen: game.fen(), last: null }];
    for (const san of MOVES) {
      const m = game.move(san);
      out.push({ fen: game.fen(), last: [m.from, m.to] });
    }
    return out;
  }, []);
  const [at, setAt] = useState(prefersStill() ? steps.length - 1 : 0);

  useEffect(() => {
    if (at >= steps.length - 1) return undefined;
    const t = setTimeout(() => setAt(at + 1), at === 0 ? 900 : 1500);
    return () => clearTimeout(t);
  }, [at, steps.length]);

  return (
    <div className="fl-board" aria-hidden="true">
      <LichessBoard
        fen={steps[at].fen}
        lastMove={steps[at].last}
        viewOnly
        interactive={false}
        disableArrows
        showCoordinates={false}
      />
    </div>
  );
}
