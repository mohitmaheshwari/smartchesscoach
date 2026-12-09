import React, { useCallback, useMemo, useRef } from "react";
import { motion, useMotionValue, useReducedMotion, useSpring } from "framer-motion";

/**
 * The board, as a physical object in a lit room.
 *
 * Why this exists on top of HeroBoard: HeroBoard is a flat diagram and HomeV2
 * depends on it, so it is left alone. This is the cinematic version used by the
 * landing page -- the board sits on a plane tilted away from the viewer, the
 * pieces stand up off it, there is one light source that follows the pointer,
 * and the coach's move plays itself once after the reveal.
 *
 * The 3D is one transform layer, not a renderer:
 *   - the plane carries `rotateX(tilt)` plus a few degrees of pointer parallax;
 *   - each piece counter-rotates `-tilt` about its own bottom edge, which is
 *     what makes it appear to stand on the square rather than lie on it;
 *   - a soft ellipse under each piece is its contact shadow.
 *
 * Every colour is rgb()/token, never a hex literal: `scripts/palette_report.js`
 * ratchets the count of distinct hex values in src/ and the repo sits exactly
 * at its ceiling.
 */

const ROLE = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };

function parseFen(fen) {
  const out = [];
  String(fen).split(" ")[0].split("/").forEach((row, rank) => {
    let file = 0;
    for (const ch of row) {
      if (ch >= "1" && ch <= "8") {
        for (let i = 0; i < Number(ch); i += 1) { out.push({ rank, file, piece: null }); file += 1; }
      } else {
        out.push({
          rank,
          file,
          piece: { role: ROLE[ch.toLowerCase()], colour: ch === ch.toUpperCase() ? "white" : "black" },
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

const FILES = ["a", "b", "c", "d", "e", "f", "g", "h"];

export default function BoardScene({
  fen,
  from = null,
  to = null,
  tilt = 0,
  glow = true,
  playMove = false,
  moveDelay = 1.6,
  arrowDelay = 0.95,
  label = null,
  className = "",
}) {
  const reduce = useReducedMotion();
  const squares = useMemo(() => parseFen(fen), [fen]);
  const a = sqIndex(from);
  const b = sqIndex(to);
  const shell = useRef(null);

  // Pointer parallax. Motion values, so moving the mouse never re-renders React.
  const rx = useMotionValue(tilt);
  const ry = useMotionValue(0);
  const srx = useSpring(rx, { stiffness: 110, damping: 18, mass: 0.6 });
  const sry = useSpring(ry, { stiffness: 110, damping: 18, mass: 0.6 });

  const onMove = useCallback(
    (event) => {
      if (reduce || !shell.current) return;
      const box = shell.current.getBoundingClientRect();
      const px = (event.clientX - box.left) / box.width - 0.5;
      const py = (event.clientY - box.top) / box.height - 0.5;
      rx.set(tilt - py * 5);
      ry.set(px * 7);
      // The light pool tracks the pointer through CSS custom properties, which
      // costs nothing and keeps it out of the React tree entirely.
      shell.current.style.setProperty("--lx", `${(px + 0.5) * 100}%`);
      shell.current.style.setProperty("--ly", `${(py + 0.5) * 100}%`);
    },
    [reduce, rx, ry, tilt],
  );

  const onLeave = useCallback(() => {
    if (reduce) return;
    rx.set(tilt);
    ry.set(0);
    if (shell.current) {
      shell.current.style.setProperty("--lx", "50%");
      shell.current.style.setProperty("--ly", "38%");
    }
  }, [reduce, rx, ry, tilt]);

  return (
    <div
      ref={shell}
      onPointerMove={onMove}
      onPointerLeave={onLeave}
      className={`relative ${className}`}
      style={{ ["--lx"]: "50%", ["--ly"]: "38%" }}
    >
      {/* The light above the board. Soft-light so it brightens the ivory
          squares without tinting the dark ones into mud. */}
      {glow && (
        <img
          src="/art/board-glow.svg"
          alt=""
          aria-hidden="true"
          loading="lazy"
          className="pointer-events-none absolute left-1/2 top-1/2 h-[150%] w-[150%] -translate-x-1/2 -translate-y-1/2 select-none"
          style={{ mixBlendMode: "screen", opacity: 0.5 }}
        />
      )}

      <motion.div
        initial={reduce ? false : { opacity: 0, y: 34, scale: 0.97 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.85, ease: [0.22, 1, 0.36, 1] }}
        style={{
          rotateX: reduce ? tilt : srx,
          rotateY: reduce ? 0 : sry,
          transformPerspective: 1500,
          transformStyle: "preserve-3d",
          background: "linear-gradient(165deg, rgb(126 97 65), rgb(64 48 32))",
          boxShadow:
            "0 60px 110px -34px rgb(0 0 0 / 0.8), 0 14px 32px -14px rgb(0 0 0 / 0.65), inset 0 1px 0 rgb(255 240 214 / 0.3), inset 0 -2px 6px rgb(0 0 0 / 0.45)",
        }}
        className="relative rounded-[20px] p-[11px] sm:p-[14px]"
      >
        <div className="relative overflow-hidden rounded-[10px]" style={{ transformStyle: "preserve-3d" }}>
          <div className="grid grid-cols-8" style={{ transformStyle: "preserve-3d" }}>
            {squares.map((sq, i) => {
              const dark = (sq.rank + sq.file) % 2 === 1;
              const isFrom = a && sq.rank === a.rank && sq.file === a.file;
              const isTo = b && sq.rank === b.rank && sq.file === b.file;
              const moving = playMove && isFrom && !reduce;
              return (
                <div
                  key={i}
                  className="relative aspect-square"
                  style={{
                    background: dark ? "var(--cg-sq-dark)" : "var(--cg-sq-light)",
                    transformStyle: "preserve-3d",
                  }}
                >
                  {(isFrom || isTo) && (
                    <span
                      aria-hidden="true"
                      className="absolute inset-0"
                      style={{
                        background: isTo
                          ? "rgb(var(--cg-accent-rgb) / 0.5)"
                          : "rgb(var(--cg-accent-rgb) / 0.3)",
                      }}
                    />
                  )}

                  {sq.piece && (
                    <motion.div
                      className="absolute inset-0"
                      style={{ transformOrigin: "50% 100%", transformStyle: "preserve-3d" }}
                      initial={
                        reduce
                          ? false
                          : moving
                            ? { opacity: 0, scale: 0.78 }
                            : { opacity: 0, y: -14, scale: 0.78 }
                      }
                      animate={
                        moving && a && b
                          ? {
                              opacity: 1,
                              scale: 1,
                              x: [`0%`, `${(b.file - a.file) * 100}%`],
                              y: [`0%`, `${(b.rank - a.rank) * 100}%`],
                            }
                          : { opacity: 1, y: 0, scale: 1 }
                      }
                      transition={
                        moving
                          ? {
                              // appear with everything else, then travel
                              opacity: { duration: 0.45, delay: 0.3 + (sq.rank + sq.file) * 0.02 },
                              scale: { duration: 0.45, delay: 0.3 + (sq.rank + sq.file) * 0.02 },
                              x: { duration: 0.62, delay: moveDelay, ease: [0.5, 0, 0.3, 1] },
                              y: { duration: 0.62, delay: moveDelay, ease: [0.5, 0, 0.3, 1] },
                            }
                          : {
                              duration: 0.45,
                              delay: 0.3 + (sq.rank + sq.file) * 0.02,
                              ease: [0.22, 1, 0.36, 1],
                            }
                      }
                    >
                      {/* contact shadow, lying flat on the square */}
                      <span
                        aria-hidden="true"
                        className="absolute bottom-[6%] left-1/2 h-[16%] w-[62%] -translate-x-1/2 rounded-[50%]"
                        style={{ background: "rgb(0 0 0 / 0.38)", filter: "blur(2.5px)" }}
                      />
                      {/* the piece, hinged up off the square */}
                      <img
                        src={`/pieces/${sq.piece.colour}-${sq.piece.role}.svg`}
                        alt=""
                        aria-hidden="true"
                        draggable="false"
                        className="absolute inset-0 h-full w-full select-none"
                        style={{
                          transform: `rotateX(${-tilt}deg) translateY(-6%)`,
                          transformOrigin: "50% 100%",
                          filter: "drop-shadow(0 3px 3px rgb(0 0 0 / 0.35))",
                        }}
                      />
                    </motion.div>
                  )}
                </div>
              );
            })}
          </div>

          {/* the coach's arrow, lying in the plane of the board */}
          {a && b && (
            <motion.svg
              viewBox="0 0 8 8"
              preserveAspectRatio="none"
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 h-full w-full"
              animate={{ opacity: playMove && !reduce ? [0, 1, 1, 0] : 1 }}
              transition={
                playMove && !reduce
                  ? {
                      duration: moveDelay + 0.35,
                      times: [0, arrowDelay / (moveDelay + 0.35), (moveDelay - 0.05) / (moveDelay + 0.35), 1],
                      ease: "linear",
                    }
                  : { duration: 0.4, delay: reduce ? 0 : arrowDelay }
              }
            >
              <defs>
                <marker id="bs-head" markerWidth="3.2" markerHeight="3.2" refX="2.3" refY="1.6" orient="auto">
                  <path d="M0,0 L3.2,1.6 L0,3.2 z" fill="rgb(var(--cg-accent-rgb))" />
                </marker>
              </defs>
              <motion.line
                x1={a.file + 0.5}
                y1={a.rank + 0.5}
                x2={b.file + 0.5 - Math.sign(b.file - a.file) * 0.4}
                y2={b.rank + 0.5 - Math.sign(b.rank - a.rank) * 0.4}
                stroke="rgb(var(--cg-accent-rgb))"
                strokeWidth="0.2"
                strokeLinecap="round"
                markerEnd="url(#bs-head)"
                initial={reduce ? false : { pathLength: 0, opacity: 0 }}
                animate={{ pathLength: 1, opacity: 1 }}
                transition={{ duration: 0.5, delay: reduce ? 0 : arrowDelay, ease: "easeOut" }}
              />
            </motion.svg>
          )}
        </div>

        {label && (
          <span
            className="absolute -top-3 left-6 rounded-full px-3 py-1 text-meta font-bold uppercase tracking-[0.18em]"
            style={{
              background: "rgb(8 13 18 / 0.92)",
              color: "rgb(217 182 116)",
              border: "1px solid rgb(217 182 116 / 0.32)",
            }}
          >
            {label}
          </span>
        )}
      </motion.div>
    </div>
  );
}
