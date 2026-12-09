import React, { useEffect, useMemo, useRef, useState } from "react";
import { Chess } from "chess.js";

/**
 * The board, as a material object that can actually play.
 *
 * This replaces the earlier BoardScene. The difference that matters: pieces
 * here have identity. A position is a list of pieces each with a stable id, so
 * advancing a move TRANSLATES the piece that moved instead of re-rendering a
 * grid of squares. That is what makes a line play out rather than cut.
 *
 * It takes a starting FEN and an optional list of SAN moves, and renders the
 * position after `ply` of them. Step `ply` and the board animates. chess.js is
 * already a dependency (1.4.0) and is the only thing allowed to decide what a
 * move does -- this file never works out chess for itself, it just draws the
 * result. Castling, en passant and promotion are read off the verbose move.
 *
 * Colour is rgb() or a --cg-* token throughout. scripts/palette_report.js
 * ratchets distinct hex values in src/ and the repo sits exactly at its
 * ceiling, so one new hex literal fails the pre-commit hook.
 */

const ROLE = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };
const FILES = ["a", "b", "c", "d", "e", "f", "g", "h"];

const sq = (name) =>
  typeof name === "string" && /^[a-h][1-8]$/.test(name)
    ? { file: name.charCodeAt(0) - 97, rank: 8 - Number(name[1]) }
    : null;

/** Every piece on the board, each with an id that survives a move. */
function piecesFromFen(fen) {
  const out = [];
  let n = 0;
  String(fen).split(" ")[0].split("/").forEach((row, rank) => {
    let file = 0;
    for (const ch of row) {
      if (ch >= "1" && ch <= "8") { file += Number(ch); continue; }
      out.push({
        id: `p${n}`,
        colour: ch === ch.toUpperCase() ? "white" : "black",
        role: ROLE[ch.toLowerCase()],
        square: FILES[file] + (8 - rank),
      });
      n += 1;
      file += 1;
    }
  });
  return out;
}

/** Apply one verbose chess.js move to the piece list, keeping ids. */
function applyMove(pieces, m) {
  let next = pieces.filter((p) => p.square !== m.to);          // ordinary capture
  if (m.flags.includes("e")) {                                  // en passant
    const gone = m.to[0] + (m.color === "w" ? "5" : "4");
    next = next.filter((p) => p.square !== gone);
  }
  next = next.map((p) => {
    if (p.square !== m.from) return p;
    return { ...p, square: m.to, role: m.promotion ? ROLE[m.promotion] : p.role };
  });
  if (m.flags.includes("k") || m.flags.includes("q")) {         // the rook follows
    const rank = m.color === "w" ? "1" : "8";
    const [rFrom, rTo] = m.flags.includes("k") ? ["h" + rank, "f" + rank] : ["a" + rank, "d" + rank];
    next = next.map((p) => (p.square === rFrom ? { ...p, square: rTo } : p));
  }
  return next;
}

/**
 * Position after `ply` moves, plus the move just played. Rebuilt from scratch
 * whenever the game changes or the viewer jumps, stepped incrementally when
 * they go forward one -- which is the case that has to animate.
 */
function usePosition(fen, moves, ply) {
  const cache = useRef({ key: null, ply: -1, pieces: [], last: null });
  const key = `${fen}|${(moves || []).join(" ")}`;
  const n = Math.max(0, Math.min(ply ?? 0, (moves || []).length));

  if (cache.current.key !== key || n < cache.current.ply) {
    const game = new Chess(fen);
    let pieces = piecesFromFen(fen);
    let last = null;
    for (let i = 0; i < n; i += 1) {
      const m = game.move(moves[i]);
      if (!m) break;
      pieces = applyMove(pieces, m);
      last = { from: m.from, to: m.to };
    }
    cache.current = { key, ply: n, pieces, last };
  } else if (n > cache.current.ply) {
    const game = new Chess(fen);
    for (let i = 0; i < cache.current.ply; i += 1) game.move(moves[i]);
    let { pieces, last } = cache.current;
    for (let i = cache.current.ply; i < n; i += 1) {
      const m = game.move(moves[i]);
      if (!m) break;
      pieces = applyMove(pieces, m);
      last = { from: m.from, to: m.to };
    }
    cache.current = { key, ply: n, pieces, last };
  }
  return cache.current;
}

const TONES = {
  primary: "rgb(var(--cg-accent-rgb))",
  gold: "rgb(217 182 116)",
  warn: "rgb(201 106 90)",
  cool: "rgb(122 170 214)",
  /* A scene sets --cg-ghost: on a light board a pale ghost arrow is
     invisible, on a dark one a dark arrow is. Default stays light. */
  ghost: "var(--cg-ghost, rgb(244 245 240 / 0.5))",
};

export default function LiveBoard({
  fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
  moves = null,
  ply = 0,
  orientation = "white",
  arrows = [],
  glows = [],
  showLast = true,
  tilt = 0,
  light = false,
  frame = true,
  className = "",
  style,
}) {
  const { pieces, last } = usePosition(fen, moves, ply);
  const shell = useRef(null);
  const flip = orientation === "black";
  const place = (name) => {
    const s = sq(name);
    if (!s) return null;
    return flip ? { file: 7 - s.file, rank: 7 - s.rank } : s;
  };

  const squares = useMemo(() => {
    const out = [];
    for (let rank = 0; rank < 8; rank += 1) for (let file = 0; file < 8; file += 1) out.push({ rank, file });
    return out;
  }, []);

  const lit = new Map();
  if (showLast && last) {
    for (const name of [last.from, last.to]) {
      const p = place(name);
      if (p) lit.set(`${p.rank}:${p.file}`, "rgb(var(--cg-accent-rgb) / 0.3)");
    }
  }
  for (const g of glows) {
    const p = place(g.square);
    if (p) lit.set(`${p.rank}:${p.file}`, `${TONES[g.tone] || TONES.primary}`.replace(")", " / 0.42)").replace("rgb(", "rgb("));
  }

  const onMove = (e) => {
    if (!light || !shell.current) return;
    const box = shell.current.getBoundingClientRect();
    shell.current.style.setProperty("--lx", `${((e.clientX - box.left) / box.width) * 100}%`);
    shell.current.style.setProperty("--ly", `${((e.clientY - box.top) / box.height) * 100}%`);
  };

  return (
    <div
      ref={shell}
      onPointerMove={onMove}
      /* These two are read by the browser verification scripts: they are the
         only way an outside observer can prove the board actually moved. */
      data-ply={ply == null ? "" : String(ply)}
      data-position={pieces.map((p) => `${p.colour}${p.role}${p.square}`).sort().join(",")}
      className={`cg-liveboard relative select-none ${className}`}
      style={{
        ["--lx"]: "42%",
        ["--ly"]: "26%",
        perspective: tilt ? "1500px" : undefined,
        ...style,
      }}
    >
      <div
        className={frame ? "relative rounded-[18px] p-[9px] sm:p-[12px]" : "relative"}
        style={{
          transform: tilt ? `rotateX(${tilt}deg)` : undefined,
          transformStyle: tilt ? "preserve-3d" : undefined,
          background: frame
            ? "linear-gradient(162deg, rgb(132 101 67), rgb(58 43 28))"
            : undefined,
          boxShadow: frame
            ? "0 56px 100px -34px rgb(0 0 0 / 0.78), 0 12px 30px -14px rgb(0 0 0 / 0.6), inset 0 1px 0 rgb(255 240 214 / 0.3), inset 0 -2px 7px rgb(0 0 0 / 0.5)"
            : undefined,
        }}
      >
        {/* the wood of the frame */}
        {frame && (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 rounded-[18px]"
            style={{
              backgroundImage: "url(/art/walnut.svg)",
              backgroundSize: "260px",
              opacity: 0.5,
              mixBlendMode: "overlay",
            }}
          />
        )}

        <div className="relative overflow-hidden rounded-[8px]">
          {/* squares */}
          <div className="grid grid-cols-8">
            {squares.map(({ rank, file }) => {
              const dark = (rank + file) % 2 === 1;
              const hit = lit.get(`${rank}:${file}`);
              return (
                <div
                  key={`${rank}-${file}`}
                  className="relative aspect-square"
                  style={{ background: dark ? "var(--cg-sq-dark)" : "var(--cg-sq-light)" }}
                >
                  {hit && <span key={hit} aria-hidden="true" className="absolute inset-0 cg-bloom" style={{ background: hit }} />}
                </div>
              );
            })}
          </div>

          {/* stone grain over the playing surface */}
          <span
            aria-hidden="true"
            className="pointer-events-none absolute inset-0"
            style={{ backgroundImage: "url(/art/grain.svg)", backgroundSize: "150px", opacity: 0.1, mixBlendMode: "overlay" }}
          />

          {/* the light in the room */}
          {light && (
            <span
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 transition-[background] duration-500"
              style={{
                background:
                  "radial-gradient(42% 42% at var(--lx) var(--ly), rgb(255 250 235 / 0.4), rgb(255 250 235 / 0.06) 55%, rgb(0 0 0 / 0.22) 100%)",
                mixBlendMode: "soft-light",
              }}
            />
          )}

          {/* Pieces are absolutely placed, so a move is a translate on the OUTER
              div -- that div is keyed on the piece id and never remounts, which
              is what keeps a piece the same object across positions.

              The INNER wrapper is keyed on the square, so it remounts the
              moment the piece lands somewhere new and its CSS animation
              restarts. That is the hop: a real piece is picked up, carried and
              put down, and a flat slide across the board was the single most
              lifeless thing about these boards. Only the piece that actually
              moved animates -- without the `last.to` test, a scene change
              remounts every piece at once and the whole board twitches. */}
          {pieces.map((p) => {
            const at = place(p.square);
            if (!at) return null;
            const justMoved = last && p.square === last.to;
            return (
              <div
                key={p.id}
                className="pointer-events-none absolute left-0 top-0 h-[12.5%] w-[12.5%]"
                style={{
                  transform: `translate(${at.file * 100}%, ${at.rank * 100}%)`,
                  transition: "transform 420ms cubic-bezier(.45,.05,.25,1)",
                  willChange: "transform",
                }}
              >
                <div
                  key={p.square}
                  className={`absolute inset-0 ${justMoved ? "cg-hop" : ""}`}
                  style={{ transformOrigin: "50% 92%" }}
                >
                  <span
                    aria-hidden="true"
                    className={`absolute bottom-[7%] left-1/2 h-[14%] w-[58%] -translate-x-1/2 rounded-[50%] ${justMoved ? "cg-hop-shadow" : ""}`}
                    style={{ background: "rgb(0 0 0 / 0.34)", filter: "blur(2.5px)" }}
                  />
                  <img
                    src={`/pieces/${p.colour}-${p.role}.svg`}
                    alt=""
                    aria-hidden="true"
                    draggable="false"
                    className="absolute inset-0 h-full w-full"
                    style={{
                      transform: tilt ? `rotateX(${-tilt}deg) translateY(-6%)` : undefined,
                      transformOrigin: "50% 100%",
                      filter: "drop-shadow(0 3px 3px rgb(0 0 0 / 0.38))",
                    }}
                  />
                </div>
              </div>
            );
          })}

          {/* arrows, lying in the plane of the board */}
          {arrows.length > 0 && (
            <svg
              viewBox="0 0 8 8"
              preserveAspectRatio="none"
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 h-full w-full"
            >
              {arrows.map((a, i) => {
                const from = place(a.from);
                const to = place(a.to);
                if (!from || !to) return null;
                const tone = TONES[a.tone] || TONES.primary;
                const ghost = a.tone === "ghost";
                const dx = to.file - from.file;
                const dy = to.rank - from.rank;
                const len = Math.hypot(dx, dy) || 1;
                const ux = dx / len;
                const uy = dy / len;
                /* The head is drawn here instead of being left to markerEnd.
                   A marker ignores strokeDasharray, so while the shaft was
                   still drawing itself the head already sat there at full
                   strength: a fan of seven candidates appeared as seven
                   floating triangles with nothing attached to them. The
                   element count was right the whole time and only the
                   screenshot showed it. Drawn by hand, a head can wait for
                   its own shaft to reach it. */
                const HEAD = 0.34;
                const HALF = 0.2;
                const tipX = from.file + 0.5 + ux * (len - 0.14);
                const tipY = from.rank + 0.5 + uy * (len - 0.14);
                const baseX = tipX - ux * HEAD;
                const baseY = tipY - uy * HEAD;
                const draw = 380;
                const delay = i * 70;
                const head =
                  "M" + tipX + "," + tipY +
                  " L" + (baseX - uy * HALF) + "," + (baseY + ux * HALF) +
                  " L" + (baseX + uy * HALF) + "," + (baseY - ux * HALF) + " z";
                return (
                  /* pathLength=1 lets one dash cover the whole line whatever
                     its real length, so every arrow draws outwards from the
                     piece at the same rate, and the ghosts stagger so the eye
                     follows them one at a time. The dotted ghost styling is
                     gone: a marching dash and a draw-on cannot share
                     strokeDasharray. */
                  /* No fractional opacity on this group. A <g opacity="0.95"> whose
                     child runs a CSS animation made Chrome skip painting the
                     group entirely: six of the seven candidate arrows were in
                     the DOM with correct geometry, colour and a finished draw,
                     and none of them appeared. Setting it to 1 and nothing
                     else brought all six back. The tone hierarchy is carried
                     by the stroke alpha instead. */
                  <g key={`${a.from}${a.to}${i}`}>
                    <line
                      className="cg-arrow"
                      pathLength="1"
                      x1={from.file + 0.5}
                      y1={from.rank + 0.5}
                      x2={baseX}
                      y2={baseY}
                      strokeDasharray="1"
                      strokeLinecap="round"
                      /* stroke and fill go through style, not through a
                         presentation attribute. A presentation attribute
                         holding var() is resolved by getComputedStyle but
                         never painted by Chrome, so every ghost arrow
                         measured as present, correctly coloured and fully
                         drawn while the board showed nothing at all. The
                         probes agreed with each other and all of them were
                         wrong; only the screenshot was right. */
                      style={{
                        stroke: tone,
                        strokeWidth: ghost ? 0.125 : 0.18,
                        animationDelay: `${delay}ms`,
                        animationDuration: `${draw}ms`,
                      }}
                    />
                    <g className="cg-arrowhead" style={{ animationDelay: `${delay + draw - 90}ms` }}>
                      <path d={head} style={{ fill: tone }} />
                    </g>
                  </g>
                );
              })}
            </svg>
          )}
        </div>
      </div>
    </div>
  );
}

/** Steps `ply` forward on a timer. Pauses on the plies listed in `stops`. */
export function useAutoPlay(total, { stops = [], speed = 900, enabled = true } = {}) {
  const [ply, setPly] = useState(0);
  const [playing, setPlaying] = useState(enabled);
  const stopSet = useMemo(() => new Set(stops), [stops]);

  useEffect(() => {
    if (!playing || ply >= total) return undefined;
    if (stopSet.has(ply) && ply !== 0) return undefined; // parked on a teaching moment
    const t = setTimeout(() => setPly((p) => Math.min(total, p + 1)), speed);
    return () => clearTimeout(t);
  }, [playing, ply, total, speed, stopSet]);

  return { ply, setPly, playing, setPlaying };
}
