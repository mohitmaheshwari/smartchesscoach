/**
 * The "finding an opponent" overlay for the Play with Coach 2 board.
 *
 * Mohit, 2026-12-22, on the live page: "there is no animation or effect when
 * finding new opponent". He was right. This page only swapped the label to
 * "Looking…" and started a timer, leaving the same static start position on
 * screen, so a wait of up to a minute read as a dead button.
 *
 * NOTE ON THE SIBLING. components/coach/LiveSearchBoard.jsx is the same idea
 * for the OTHER Play with Coach surface, and it is not reused here on
 * purpose: it renders its own player bars and its own Cancel footer, and this
 * page already has both -- the bars in the board column, Cancel in the coach
 * panel. Dropping it in would have produced two Cancel buttons. This is an
 * overlay for a board stage, nothing more. If the two pages ever merge, the
 * motion below and LiveSearchBoard's should merge with them.
 *
 * House style, taken from that sibling's notes: one accent, muted furniture,
 * no rainbow. The payoff is an unknown plate turning into a named player, so
 * the motion is calm and the arrival is the loud moment.
 *
 * Everything shown is true. The pool line is the seek we actually sent. There
 * is no "searching among N players" count, because Lichess publishes no
 * supported endpoint for it.
 *
 * Motion is CSS only and stops completely for prefers-reduced-motion.
 */

import React, { useEffect, useRef } from "react";

// No chess glyph here, deliberately. The room loads its own webfont, which
// has no piece codepoints, so a bare ♞ fell back to nothing: in light theme
// the tile rendered as an empty box (caught on a screenshot, 22 December).
// A question mark and a letter are in every font there is, and the unknown
// plate turning into the opponent's own initial is a clearer payoff anyway.
const firstLetter = (name) => (String(name || "").trim()[0] || "?").toUpperCase();

const STYLES = `
@keyframes cg2-sweep { to { transform: rotate(360deg); } }
@keyframes cg2-ring {
  0%   { transform: scale(.42); opacity: .55; }
  80%  { opacity: 0; }
  100% { transform: scale(1.25); opacity: 0; }
}
@keyframes cg2-band {
  0%   { transform: translateY(-120%); opacity: 0; }
  12%  { opacity: 1; }
  88%  { opacity: 1; }
  100% { transform: translateY(820%); opacity: 0; }
}
@keyframes cg2-dot { 0%, 100% { opacity: .25; } 50% { opacity: 1; } }
@keyframes cg2-land {
  0%   { transform: translateY(-6px) scale(.96); opacity: 0; }
  100% { transform: translateY(0) scale(1); opacity: 1; }
}
@keyframes cg2-swap { 0% { opacity: 0; transform: scale(.8); } 100% { opacity: 1; transform: scale(1); } }

/* The plate is sized from the BOARD, not from the page.
 *
 * The room sets its own large base font (useRoomFonts), so fixed Tailwind
 * text sizes looked right on desktop and burst out of the plate on a phone --
 * the headline wrapped to two lines and the pool line printed straight over
 * the pieces (caught on an iPhone 13 profile, 22 December). The overlay is
 * its own container, so every size below is a share of the board's width and
 * cannot inherit a scale meant for the panel.
 */
.cg2-stage { container-type: inline-size; }
.cg2-plate {
  width: min(92cqw, 19rem);
  padding: clamp(8px, 3cqw, 16px) clamp(9px, 3.2cqw, 18px);
  font-size: clamp(10px, 4cqw, 14px);
}
.cg2-tile {
  height: clamp(26px, 11cqw, 44px);
  width: clamp(26px, 11cqw, 44px);
  font-size: clamp(13px, 6.5cqw, 24px);
}
.cg2-title { font-size: clamp(11px, 6cqw, 17px); line-height: 1.2; }
.cg2-sub   { font-size: clamp(9px, 4.6cqw, 13.5px); line-height: 1.3; }
.cg2-note  { font-size: clamp(8px, 3.6cqw, 12px); line-height: 1.25; }
.cg2-sweep { animation: cg2-sweep 5.2s linear infinite; }
.cg2-ring  { animation: cg2-ring 2.8s ease-out infinite; }
.cg2-band  { animation: cg2-band 3.6s cubic-bezier(.4,0,.2,1) infinite; }
.cg2-dot   { animation: cg2-dot 1.4s ease-in-out infinite; }
.cg2-land  { animation: cg2-land .45s cubic-bezier(.22,1,.36,1) both; }
.cg2-swap  { animation: cg2-swap .32s ease-out both; }
@media (prefers-reduced-motion: reduce) {
  .cg2-sweep, .cg2-ring, .cg2-band, .cg2-dot, .cg2-land, .cg2-swap {
    animation: none;
  }
  .cg2-sweep, .cg2-band { opacity: .28; }
  .cg2-ring { opacity: .18; transform: scale(.9); }
  .cg2-dot { opacity: .7; }
}
`;

export default function SearchingStage({ rated, timeControl, opponent, waited }) {
  const said = useRef(null);
  const paired = Boolean(opponent);

  // Screen readers are told the state, never the animation.
  useEffect(() => {
    if (!said.current) return;
    said.current.textContent = paired
      ? `Paired with ${(opponent && opponent.username) || "an opponent"}`
      : "Still looking for someone to play you";
  }, [paired, opponent]);

  const pool = `${rated ? "Rated" : "Casual"} · ${timeControl} · on Lichess`;

  return (
    <div
      className="cg2-stage pointer-events-none absolute inset-0 overflow-hidden"
      data-testid="lichess-searching"
      data-paired={paired ? "yes" : "no"}
    >
      <style>{STYLES}</style>

      {/* The board keeps showing through: this is a wash, not a curtain. */}
      <div className="absolute inset-0 bg-background/55 backdrop-blur-[1.5px]" />

      {!paired && (
        <>
          {/* radar sweep */}
          <div className="absolute left-1/2 top-1/2 h-[150%] w-[150%] -translate-x-1/2 -translate-y-1/2">
            <div
              className="cg2-sweep h-full w-full rounded-full"
              style={{
                background:
                  "conic-gradient(from 0deg, rgba(16,185,129,0) 0deg, rgba(16,185,129,0) 300deg, rgba(16,185,129,.20) 352deg, rgba(16,185,129,.34) 360deg)",
              }}
            />
          </div>

          {/* pulse rings out of the middle */}
          {[0, 0.9, 1.8].map((delay) => (
            <div
              key={delay}
              className="cg2-ring absolute left-1/2 top-1/2 h-[62%] w-[62%] -translate-x-1/2 -translate-y-1/2 rounded-full border border-emerald-500/45"
              style={{ animationDelay: `${delay}s` }}
            />
          ))}

          {/* one scan band travelling down the files */}
          <div
            className="cg2-band absolute inset-x-0 h-[11%]"
            style={{
              background:
                "linear-gradient(180deg, transparent, rgba(16,185,129,.22), transparent)",
            }}
          />
        </>
      )}

      {/* the plate: the only thing anyone actually reads */}
      <div className="absolute inset-0 flex items-center justify-center p-4">
        <div
          className={`cg2-plate pointer-events-auto rounded-2xl border border-border bg-card/95 text-center shadow-lg backdrop-blur-sm ${
            paired ? "cg2-land" : ""
          }`}
        >
          <div className="flex justify-center">
            <div
              className={`cg2-tile flex items-center justify-center rounded-xl border leading-none ${
                paired
                  ? "border-emerald-500/50 bg-emerald-500/10 text-foreground"
                  : "border-border bg-muted text-foreground/75"
              }`}
              aria-hidden="true"
            >
              {paired ? (
                <span className="cg2-swap inline-block font-semibold">
                  {firstLetter(opponent && opponent.username)}
                </span>
              ) : (
                <span className="font-semibold opacity-70">?</span>
              )}
            </div>
          </div>

          <div
            className="cg2-title mt-3 font-semibold text-foreground"
            data-testid="lichess-search-headline"
          >
            {paired
              ? (opponent && opponent.username) || "Opponent found"
              : "Finding an opponent"}
          </div>

          <div className="cg2-sub mt-1 text-muted-foreground">
            {paired ? "Say hello — the game is starting." : pool}
          </div>

          {!paired && (
            <div className="mt-3 flex items-center justify-center gap-1.5" aria-hidden="true">
              {[0, 0.2, 0.4].map((delay) => (
                <span
                  key={delay}
                  className="cg2-dot h-1.5 w-1.5 rounded-full bg-emerald-500"
                  style={{ animationDelay: `${delay}s` }}
                />
              ))}
            </div>
          )}

          {!paired && typeof waited === "number" && waited >= 20 && (
            <div className="cg2-note mt-2 text-muted-foreground">
              Still going. Quiet pools can take a minute.
            </div>
          )}

          <div ref={said} className="sr-only" role="status" aria-live="polite" />
        </div>
      </div>
    </div>
  );
}
