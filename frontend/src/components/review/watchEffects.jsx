/**
 * Visual effects for Watch with coach. Each one carries meaning:
 *  - LineGlow: an ambient glow behind the board in the colour of the line it plays.
 *  - StopFlash: the freeze-frame when the replay reaches a stop.
 *  - CaptureTray: pieces taken so far, popping in as a line plays (board arithmetic only).
 *  - Reveal: the coach's words appear in time, like captions.
 *  - GlowCard: a slowly turning lit border for the Remember card.
 *  - TiltCard: end-of-game lesson cards that tilt toward the pointer, with a sheen.
 * All motion goes through framer-motion, so MotionConfig reducedMotion="user"
 * turns it off for people who ask their device for less motion.
 */
import { useMemo } from "react";
import { Chess } from "chess.js";
import { motion, useMotionTemplate, useMotionValue, useReducedMotion, useSpring, useTransform } from "framer-motion";

const GLOW_RGB = {
  blue: "59 130 246",
  red: "239 68 68",
  green: "34 197 94",
  yellow: "245 158 11",
  primary: "127 176 105",
};

/** Ambient glow behind the board, tinted by the line being played. */
export function LineGlow({ tone = "primary" }) {
  const rgb = GLOW_RGB[tone] || GLOW_RGB.primary;
  return (
    <div className="pointer-events-none absolute -inset-10 -z-10 lg:-inset-16" aria-hidden="true">
      <motion.div
        className="absolute inset-0 rounded-full blur-3xl"
        animate={{
          background: `radial-gradient(closest-side, rgb(${rgb} / 0.30), rgb(${rgb} / 0.08) 60%, transparent)`,
          scale: [1, 1.06, 1],
        }}
        transition={{ background: { duration: 0.8 }, scale: { duration: 6, repeat: Infinity, ease: "easeInOut" } }}
      />
    </div>
  );
}

/** The freeze-frame: a pulse ring and a title sweeping across the board. */
export function StopFlash({ id, title, subtitle }) {
  return (
    <div key={id} className="pointer-events-none absolute inset-0 z-20 overflow-hidden rounded-card" aria-hidden="true">
      <motion.div
        className="absolute inset-0 rounded-card ring-4 ring-primary"
        initial={{ opacity: 0.9, scale: 1 }}
        animate={{ opacity: 0, scale: 1.04 }}
        transition={{ duration: 0.9, ease: "easeOut" }}
      />
      <motion.div
        className="absolute inset-0 bg-black"
        initial={{ opacity: 0 }}
        animate={{ opacity: [0, 0.45, 0.45, 0] }}
        transition={{ duration: 1.7, times: [0, 0.15, 0.7, 1] }}
      />
      <motion.div
        className="absolute inset-x-0 top-1/2 -translate-y-1/2 text-center text-white"
        initial={{ opacity: 0, x: "-40%", filter: "blur(8px)" }}
        animate={{ opacity: [0, 1, 1, 0], x: ["-40%", "0%", "0%", "30%"], filter: ["blur(8px)", "blur(0px)", "blur(0px)", "blur(6px)"] }}
        transition={{ duration: 1.7, times: [0, 0.2, 0.7, 1], ease: "easeOut" }}
      >
        <div className="font-serif text-[clamp(2.75rem,12vw,5rem)] leading-none drop-shadow-[0_4px_24px_rgba(0,0,0,0.6)]">{title}</div>
        {subtitle && (
          <div className="mt-3 text-note font-semibold uppercase tracking-[0.35em] text-white/85">{subtitle}</div>
        )}
      </motion.div>
    </div>
  );
}

const ORDER = ["q", "r", "b", "n", "p"];
const NAME = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen" };

function countPieces(fen) {
  const counts = { w: {}, b: {} };
  try {
    for (const row of new Chess(fen).board()) {
      for (const sq of row) {
        if (sq && sq.type !== "k") counts[sq.color][sq.type] = (counts[sq.color][sq.type] || 0) + 1;
      }
    }
  } catch {
    /* an unreadable FEN shows no captures */
  }
  return counts;
}

/** Pieces of `color` that are on `base` but gone from `now`, most valuable first. */
function taken(base, now, color) {
  const out = [];
  for (const t of ORDER) {
    const n = Math.max(0, (base[color][t] || 0) - (now[color][t] || 0));
    for (let i = 0; i < n; i += 1) out.push(t);
  }
  return out;
}

function PieceIcon({ type, color }) {
  return (
    <span className="cg-wrap inline-block h-5 w-5 sm:h-6 sm:w-6">
      <piece className={`${NAME[type]} ${color === "w" ? "white" : "black"}`}
             style={{ display: "block", width: "100%", height: "100%", backgroundSize: "cover" }} />
    </span>
  );
}

function Tray({ label, pieces, color }) {
  return (
    <div className="flex min-h-8 max-w-full items-center gap-2">
      <span className="shrink-0 whitespace-nowrap text-meta font-semibold uppercase tracking-[0.08em] text-muted-foreground">
        {label}
      </span>
      {/* The pieces stand on a light square, as on the board: a black piece on the
          dark page could not be seen. They stay side by side; when the row is full,
          "They took" moves under "You took". */}
      {pieces.length === 0 && <span className="text-note text-muted-foreground/60">—</span>}
      {pieces.length > 0 && (
      <div className="flex min-w-0 flex-wrap items-center rounded-md bg-[var(--cg-sq-light)] px-1 -space-x-1">
        {pieces.map((t, i) => (
          <motion.span key={`${t}-${i}`}
                       initial={{ opacity: 0, scale: 0.2, y: -14, rotate: -25 }}
                       animate={{ opacity: 1, scale: 1, y: 0, rotate: 0 }}
                       transition={{ type: "spring", stiffness: 520, damping: 22 }}>
            <PieceIcon type={t} color={color} />
          </motion.span>
        ))}
      </div>
      )}
    </div>
  );
}

/** Pieces each side has taken between `baseFen` and `fen`, from the viewer's side. */
export function CaptureTray({ baseFen, fen, userColor }) {
  const { mine, theirs } = useMemo(() => {
    const base = countPieces(baseFen);
    const now = countPieces(fen);
    const me = userColor === "black" ? "b" : "w";
    const them = me === "w" ? "b" : "w";
    return { mine: { pieces: taken(base, now, them), color: them }, theirs: { pieces: taken(base, now, me), color: me } };
  }, [baseFen, fen, userColor]);
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-1 rounded-card border border-border/70 bg-card/60 px-3 py-1.5 backdrop-blur" data-testid="watch-captures">
      <Tray label="You took" pieces={mine.pieces} color={mine.color} />
      <Tray label="They took" pieces={theirs.pieces} color={theirs.color} />
    </div>
  );
}

/** The coach's words fade in one by one. textContent stays the full sentence. */
export function Reveal({ text, className = "", delay = 0, as: Tag = "p" }) {
  const reduce = useReducedMotion();
  const words = useMemo(() => (text || "").split(/(\s+)/), [text]);
  if (reduce) return <Tag className={className}>{text}</Tag>;
  let n = 0;
  return (
    <Tag className={className}>
      {words.map((w, i) => {
        if (/^\s+$/.test(w)) return w;
        n += 1;
        return (
          <motion.span key={i} className="inline-block"
                       initial={{ opacity: 0, y: 6, filter: "blur(6px)" }}
                       animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                       transition={{ delay: delay + n * 0.035, duration: 0.35, ease: "easeOut" }}>
            {w}
          </motion.span>
        );
      })}
    </Tag>
  );
}

/** A card with a slowly turning lit border. */
export function GlowCard({ children, className = "", innerClassName = "", ...rest }) {
  return (
    <div className={`relative overflow-hidden rounded-card p-px ${className}`} {...rest}>
      <motion.div
        className="absolute left-1/2 top-1/2 aspect-square w-[180%] -translate-x-1/2 -translate-y-1/2"
        style={{ background: "conic-gradient(from 0deg, transparent 0deg, hsl(var(--primary)) 60deg, transparent 140deg, transparent 360deg)" }}
        animate={{ rotate: 360 }}
        transition={{ duration: 6, repeat: Infinity, ease: "linear" }}
        aria-hidden="true"
      />
      <div className={`relative rounded-[calc(0.875rem-1px)] bg-card ${innerClassName}`}>{children}</div>
    </div>
  );
}

/** A lesson card that tilts toward the pointer with a moving sheen; dealt in on mount. */
export function TiltCard({ children, index = 0, className = "" }) {
  const reduce = useReducedMotion();
  const px = useMotionValue(0.5);
  const py = useMotionValue(0.5);
  const rx = useSpring(useTransform(py, [0, 1], [9, -9]), { stiffness: 260, damping: 20 });
  const ry = useSpring(useTransform(px, [0, 1], [-11, 11]), { stiffness: 260, damping: 20 });
  const sx = useTransform(px, [0, 1], ["0%", "100%"]);
  const sy = useTransform(py, [0, 1], ["0%", "100%"]);
  const sheen = useMotionTemplate`radial-gradient(circle at ${sx} ${sy}, rgb(255 255 255 / 0.16), transparent 55%)`;
  const onMove = (e) => {
    if (reduce) return;
    const r = e.currentTarget.getBoundingClientRect();
    px.set((e.clientX - r.left) / r.width);
    py.set((e.clientY - r.top) / r.height);
  };
  const onLeave = () => { px.set(0.5); py.set(0.5); };
  return (
    <motion.li
      className={`relative [perspective:900px] ${className}`}
      initial={{ opacity: 0, y: 40, rotate: index % 2 ? 6 : -6, scale: 0.92 }}
      animate={{ opacity: 1, y: 0, rotate: 0, scale: 1 }}
      transition={{ type: "spring", stiffness: 180, damping: 18, delay: 0.15 + index * 0.12 }}
    >
      <motion.div
        onPointerMove={onMove}
        onPointerLeave={onLeave}
        style={{ rotateX: rx, rotateY: ry, transformStyle: "preserve-3d" }}
        className="relative overflow-hidden rounded-card border border-border bg-gradient-to-br from-card to-background p-4 shadow-[0_20px_40px_-24px_rgba(0,0,0,0.6)]"
      >
        <motion.div className="pointer-events-none absolute inset-0" style={{ background: sheen }} aria-hidden="true" />
        <div className="relative" style={{ transform: "translateZ(24px)" }}>{children}</div>
      </motion.div>
    </motion.li>
  );
}
