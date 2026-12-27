import React, { useMemo } from "react";
import { motion, useReducedMotion } from "framer-motion";

/**
 * The hero image.
 *
 * The landing page had no imagery at all -- the "product shot" was a fake UI
 * card built out of divs, which is exactly why the page read as generated.
 * This is a real board, with the real Cburnett piece artwork the app already
 * ships (extracted to /pieces/*.svg), carrying a real position from a real
 * reviewed game, with the coach's own line overlapping it.
 *
 * Nothing here is decoration: the squares use --cg-sq-light / --cg-sq-dark, so
 * this board is the same board the student plays on.
 */

const ROLE = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };

function parseFen(fen) {
  const out = [];
  fen.split(" ")[0].split("/").forEach((row, rank) => {
    let file = 0;
    for (const ch of row) {
      if (ch >= "1" && ch <= "8") {
        for (let i = 0; i < Number(ch); i += 1) {
          out.push({ rank, file, piece: null });
          file += 1;
        }
      } else {
        out.push({
          rank,
          file,
          piece: {
            role: ROLE[ch.toLowerCase()],
            colour: ch === ch.toUpperCase() ? "white" : "black",
          },
        });
        file += 1;
      }
    }
  });
  return out;
}

const sqIndex = (name) => {
  if (typeof name !== "string" || !/^[a-h][1-8]$/.test(name)) return null;
  return { file: name.charCodeAt(0) - 97, rank: 8 - Number(name[1]) };
};

export default function HeroBoard({
  fen = "r2qk1r1/pp3p1b/2pp1p1p/n3p3/4P1P1/1BPPPN1P/PP6/R2QK2R",
  from = "h1",
  to = "f1",
  caption = "You played Rf1 here.",
  line = "The rook left the only file that mattered.",
  moveLabel = "Move 16",
  className = "",
  // The landing demo lights up the pieces that make a threat and draws no
  // arrow, because the section's whole point is "don't just follow the arrow".
  // Defaults leave the hero board exactly as it was.
  highlight = [],
  arrow = true,
  // The landing page sits the board inside a white card, where the heavy
  // wooden frame and its deep shadow look like a different product. Default
  // keeps the frame, so the hero board on /v2 is unchanged.
  plain = false,
}) {
  const reduce = useReducedMotion();
  const squares = useMemo(() => parseFen(fen), [fen]);
  const a = sqIndex(from);
  const b = sqIndex(to);
  const extra = useMemo(
    () => (Array.isArray(highlight) ? highlight.map(sqIndex).filter(Boolean) : []),
    [highlight],
  );

  return (
    <div className={`relative ${className}`}>
      {/* the board, framed like a physical object */}
      <motion.div
        initial={reduce ? false : { opacity: 0, y: 28, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.75, ease: [0.22, 1, 0.36, 1] }}
        className={plain ? "relative rounded-[10px]" : "relative rounded-[18px] p-[10px]"}
        style={
          plain
            ? { boxShadow: "0 1px 0 rgb(0 0 0 / 0.06)" }
            : {
                background: "linear-gradient(165deg, rgb(120 92 62), rgb(72 54 36))",
                boxShadow:
                  "0 50px 90px -30px rgb(0 0 0 / 0.75), 0 10px 26px -12px rgb(0 0 0 / 0.6), inset 0 1px 0 rgb(255 240 214 / 0.28)",
              }
        }
      >
        <div className="relative overflow-hidden rounded-[9px]">
          <div className="grid grid-cols-8">
            {squares.map((sq, i) => {
              const dark = (sq.rank + sq.file) % 2 === 1;
              const lit =
                (arrow && a && sq.rank === a.rank && sq.file === a.file) ||
                (arrow && b && sq.rank === b.rank && sq.file === b.file) ||
                extra.some((e) => e.rank === sq.rank && e.file === sq.file);
              return (
                <div
                  key={i}
                  className="relative aspect-square"
                  style={{
                    background: dark ? "var(--cg-sq-dark)" : "var(--cg-sq-light)",
                  }}
                >
                  {lit && (
                    <span
                      aria-hidden="true"
                      data-testid="hb-lit"
                      data-square={`${"abcdefgh"[sq.file]}${8 - sq.rank}`}
                      className="absolute inset-0"
                      style={{ background: "rgb(var(--cg-accent-rgb) / 0.42)" }}
                    />
                  )}
                  {sq.piece && (
                    <motion.img
                      src={`/pieces/${sq.piece.colour}-${sq.piece.role}.svg`}
                      alt=""
                      aria-hidden="true"
                      draggable="false"
                      initial={reduce ? false : { opacity: 0, y: -10, scale: 0.8 }}
                      animate={{ opacity: 1, y: 0, scale: 1 }}
                      transition={{
                        duration: 0.42,
                        delay: 0.25 + (sq.rank + sq.file) * 0.018,
                        ease: [0.22, 1, 0.36, 1],
                      }}
                      className="absolute inset-0 h-full w-full select-none"
                      style={{ filter: "drop-shadow(0 2px 2px rgb(0 0 0 / 0.3))" }}
                    />
                  )}
                </div>
              );
            })}
          </div>

          {/* the coach's arrow -- only when we actually know both squares */}
          {arrow && a && b && (
          <svg
            viewBox="0 0 8 8"
            preserveAspectRatio="none"
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 h-full w-full"
          >
            <defs>
              <marker id="hb-head" markerWidth="3.4" markerHeight="3.4" refX="2.4" refY="1.7" orient="auto">
                <path d="M0,0 L3.4,1.7 L0,3.4 z" fill="rgb(var(--cg-accent-rgb))" />
              </marker>
            </defs>
            <motion.line
              x1={a.file + 0.5}
              y1={a.rank + 0.5}
              x2={b.file + 0.5 + (a.file > b.file ? 0.42 : -0.42)}
              y2={b.rank + 0.5}
              stroke="rgb(var(--cg-accent-rgb))"
              strokeWidth="0.19"
              strokeLinecap="round"
              markerEnd="url(#hb-head)"
              initial={reduce ? false : { pathLength: 0, opacity: 0 }}
              animate={{ pathLength: 1, opacity: 1 }}
              transition={{ duration: 0.5, delay: 1.0, ease: "easeOut" }}
            />
          </svg>
          )}
        </div>
      </motion.div>

      {/* the coach, overlapping the board -- the layer that makes it a product shot.
          Skipped when there is no caption: the landing demo puts its own words
          in the card around the board. */}
      {caption ? (
      <motion.figure
        initial={reduce ? false : { opacity: 0, y: 22 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6, delay: 1.25, ease: [0.22, 1, 0.36, 1] }}
        className="relative z-10 -mt-5 ml-5 mr-5 rounded-[16px] p-5 sm:ml-9 sm:mr-9"
        style={{
          background: "rgb(16 20 18 / 0.94)",
          backdropFilter: "blur(10px)",
          border: "1px solid rgb(255 255 255 / 0.1)",
          boxShadow: "0 24px 50px -18px rgb(0 0 0 / 0.8)",
        }}
      >
        <figcaption className="flex items-center gap-2 text-meta font-bold uppercase tracking-[0.18em]" style={{ color: "rgb(var(--cg-accent-rgb))" }}>
          <img src="/pieces/white-knight.svg" alt="" aria-hidden="true" className="h-4 w-4" />
          Your coach · {moveLabel}
        </figcaption>
        <p className="mt-2 text-body font-semibold leading-snug text-white sm:text-base">{caption}</p>
        <p className="mt-1 text-note leading-relaxed text-white/60">{line}</p>
      </motion.figure>
      ) : null}
    </div>
  );
}
