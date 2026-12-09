/* §10 Watch With Coach — the private chess cinema.
 *
 * Full-bleed navy, letterboxed by hairlines top and bottom. Not a card: the
 * section has no container edge of its own, the darkness runs to both margins
 * and the board sits in it.
 *
 * THE GAME is Morphy vs the Duke of Brunswick and Count Isouard, Paris 1858 --
 * the "Opera Game". Public domain, 160+ years old, and chosen precisely
 * because nobody alive is implied to endorse anything. All 33 half-moves were
 * replayed through chess.js: every move is legal and the last one is mate.
 *
 * Autoplay starts when the section is 40% in view and NEVER under reduced
 * motion, where the transport buttons are the only way it moves. It parks at
 * three offers -- knight, rook, queen -- which is the actual shape of the game.
 */
import React, { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import LiveBoard, { useAutoPlay } from "@/components/brand/LiveBoard";
import { Band, Hold, MaskedLines, Mark, Tag } from "./v3shared";

const MOVES = "e4 e5 Nf3 d6 d4 Bg4 dxe5 Bxf3 Qxf3 dxe5 Bc4 Nf6 Qb3 Qe7 Nc3 c6 Bg5 b5 Nxb5 cxb5 Bxb5+ Nbd7 O-O-O Rd8 Rxd7 Rxd7 Rd1 Qe6 Bxd7+ Nxd7 Qb8+ Nxb8 Rd8#".split(" ");

const STOPS = [
  {
    ply: 19,
    name: "The first offer",
    say: "White has just put a knight on b5 where a pawn can take it, and the pawn will. Watch what he is buying: every black piece that could help is still at home.",
    also: "The quiet move was available. It keeps the knight and lets Black finish developing.",
    glows: [{ square: "b5", tone: "gold" }, { square: "c6", tone: "warn" }],
  },
  {
    ply: 25,
    name: "The second offer",
    say: "Now a rook, for the knight that is doing all the defending. Material is not the unit he is counting in. He is counting defenders of d7.",
    also: "Taking back is forced here — and that is the whole point of the move.",
    glows: [{ square: "d7", tone: "gold" }],
  },
  {
    ply: 31,
    name: "The finish",
    say: "The queen goes to b8 where the knight must take it. One defender left, and it has just been pulled off the square that mattered.",
    also: "Everything White owns has been spent. Everything that is left is on the d-file.",
    glows: [{ square: "b8", tone: "gold" }, { square: "d8", tone: "primary" }],
  },
];
const STOP_PLIES = STOPS.map((s) => s.ply);

export default function WatchCinemaV3() {
  const reduce = useReducedMotion();
  const total = MOVES.length;
  const { ply, setPly, playing, setPlaying } = useAutoPlay(total, { stops: STOP_PLIES, speed: 820, enabled: false });
  const shell = useRef(null);
  /* Once the visitor touches the transport, the game is theirs: scrolling
     back into view must not override a deliberate pause. */
  const userTook = useRef(false);

  /* Starts when the cinema is genuinely on screen, and PAUSES when it leaves
     -- the brief asks for offscreen pausing and the first build only armed
     once, so the game kept stepping a timer for the rest of the visit no
     matter where the reader had scrolled to. Never runs under reduced
     motion; there the transport is the only thing that moves it. */
  useEffect(() => {
    if (reduce) return undefined;
    const node = shell.current;
    if (!node) return undefined;
    const io = new IntersectionObserver((es) => es.forEach((e) => {
      if (userTook.current) return;
      setPlaying(e.isIntersecting);
    }), { threshold: 0.35 });
    io.observe(node);
    return () => io.disconnect();
  }, [reduce, setPlaying]);

  /* SAN pairs: used by both the notation column and the scrubber hit row */
  const pairs = useMemo(() => {
    const out = [];
    for (let i = 0; i < MOVES.length; i += 2) out.push([MOVES[i], MOVES[i + 1]]);
    return out;
  }, []);

  const stop = useMemo(() => STOPS.find((s) => s.ply === ply) || null, [ply]);
  const atEnd = ply >= total;

  const onKey = (e) => {
    if (e.key === "ArrowRight") { e.preventDefault(); userTook.current = true; setPlaying(false); setPly((p) => Math.min(total, p + 1)); }
    if (e.key === "ArrowLeft") { e.preventDefault(); userTook.current = true; setPlaying(false); setPly((p) => Math.max(0, p - 1)); }
    if (e.key === " " || e.key === "Spacebar") { e.preventDefault(); userTook.current = true; setPlaying((p) => !p); }
  };

  return (
    <Band tone="navy" id="watch" className="relative overflow-hidden" style={{ borderTop: "1px solid var(--v3-navy-border)", borderBottom: "1px solid var(--v3-navy-border)" }}>
      <span aria-hidden="true" className="pointer-events-none absolute inset-0 opacity-60"
            style={{ backgroundImage: "url(/art/shaft.svg)", backgroundSize: "cover", backgroundPosition: "50% 20%" }} />
      <span aria-hidden="true" className="pointer-events-none absolute inset-0"
            style={{ background: "radial-gradient(68% 58% at 42% 44%, rgb(246 243 236 / 0.08), rgb(16 23 37 / 0) 70%)" }} />

      <Hold wide className="relative py-20 sm:py-28 lg:py-32">
        <div className="lg:grid lg:grid-cols-[1fr_minmax(0,40%)] lg:items-end lg:gap-16">
          <div>
            <Mark tone="gold">Watch With Coach</Mark>
            <MaskedLines className="v3-major mt-6" style={{ color: "var(--v3-navy-text)" }}
                         lines={["Don't just watch", "great chess."]} />
            <MaskedLines className="v3-major italic" delay={0.1} style={{ color: "var(--v3-gold)" }}
                         lines={["Learn to see", "what matters."]} />
          </div>
          <p className="v3-lead mt-6 lg:mb-2 lg:mt-0" style={{ color: "var(--v3-navy-muted)" }}>
            Paris, 1858. Morphy is at the opera and barely looking at the board.
            It plays itself; the coach stops it three times.
          </p>
        </div>

        <div
          ref={shell}
          tabIndex={0}
          role="group"
          aria-label="Watch With Coach — a replayed game you can step through"
          onKeyDown={onKey}
          className="mt-14 outline-none lg:mt-20 lg:grid lg:grid-cols-[minmax(0,52%)_minmax(0,1fr)] lg:gap-14"
        >
          {/* ── board ── */}
          <div>
            <LiveBoard
              fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
              moves={MOVES}
              ply={ply}
              glows={stop ? stop.glows : []}
              light
              className="mx-auto w-full max-w-[520px] lg:max-w-[560px]"
            />

            {/* transport — 48px targets, always present */}
            <div className="mx-auto mt-6 flex max-w-[520px] flex-wrap items-center gap-2 lg:max-w-[560px]">
              <button type="button" data-testid="watch-play" onClick={() => { userTook.current = true; setPlaying((p) => !p); }}
                      className="v3-btn inline-flex v3-btn-ivory min-w-[116px]">
                {playing ? "Pause" : atEnd ? "Replay" : "Play"}
              </button>
              <button type="button" data-testid="watch-back" aria-label="Previous move"
                      onClick={() => { userTook.current = true; setPlaying(false); setPly((p) => Math.max(0, p - 1)); }}
                      className="v3-btn inline-flex v3-btn-ghost px-4">←</button>
              <button type="button" data-testid="watch-forward" aria-label="Next move"
                      onClick={() => { userTook.current = true; setPlaying(false); setPly((p) => Math.min(total, p + 1)); }}
                      className="v3-btn inline-flex v3-btn-ghost px-4">→</button>
              <button type="button" data-testid="watch-restart"
                      onClick={() => { userTook.current = true; setPly(0); setPlaying(true); }}
                      className="v3-btn inline-flex v3-btn-ghost">Restart</button>
              <span className="v3-cap v3-tnum ml-auto" style={{ color: "var(--v3-navy-muted)" }}>
                move {Math.ceil(ply / 2) || 0} of 17
              </span>
            </div>

            {/* timeline. On a phone this is an INDICATOR only: 33 segments
                across 390px is an 11px tap target, so the buttons above do the
                stepping and they are 48px. The clickable row starts at sm. */}
            <div className="relative mx-auto mt-4 max-w-[520px] lg:max-w-[560px]">
              <div aria-hidden="true" className="flex h-[6px] w-full gap-[3px]">
                {MOVES.map((m, i) => (
                  <span key={`${m}-${i}`} className="flex-1 rounded-[2px] transition-colors"
                        style={{
                          background: STOP_PLIES.includes(i + 1)
                            ? (i < ply ? "var(--v3-gold)" : "rgb(185 152 88 / 0.45)")
                            : (i < ply ? "var(--v3-periwinkle)" : "rgb(182 190 204 / 0.22)"),
                          transitionDuration: "var(--motion-fast)",
                        }} />
                ))}
              </div>
              {/* The INDICATOR above is one segment per half-move, because that is
                  what is actually happening. The HIT row is one per full move:
                  33 targets across a 1320px column is 18px each, which fails the
                  24px minimum target size, and a visitor who wants a single
                  half-move has the 48px arrow buttons. 17 targets is ~70px each. */}
              <div role="group" aria-label="Jump to a move" className="absolute -top-[21px] left-0 hidden h-[48px] w-full gap-[3px] sm:flex">
                {pairs.map(([w, b], i) => (
                  <button key={`hit-${i}`} type="button" aria-label={`Jump to move ${i + 1}: ${w}${b ? " " + b : ""}`}
                          onClick={() => { userTook.current = true; setPlaying(false); setPly(i * 2 + 1); }} className="flex-1" />
                ))}
              </div>
            </div>
          </div>

          {/* ── notation + what the coach says ── */}
          <div className="mt-12 lg:mt-0">
            <div className="v3-rule pt-5" style={{ borderTopColor: "var(--v3-navy-border)" }}>
              <p className="v3-mark" style={{ color: "var(--v3-navy-muted)" }}>Three places it stops</p>
              <ol className="mt-4 space-y-2.5">
                {STOPS.map((s, i) => {
                  const passed = ply >= s.ply;
                  return (
                    <li key={s.ply} className="flex items-baseline gap-3">
                      <span aria-hidden="true" className={`h-1.5 w-1.5 shrink-0 rounded-full ${passed ? "cg-bloom" : ""}`}
                            style={{ background: passed ? "var(--v3-gold)" : "rgb(182 190 204 / 0.35)" }} />
                      <span className="v3-ui" style={{ color: passed ? "var(--v3-navy-text)" : "rgb(182 190 204 / 0.72)" }}>
                        {s.name}
                      </span>
                      <span className="v3-cap ml-auto" style={{ color: "var(--v3-navy-muted)" }}>
                        {passed ? "seen" : `move ${Math.ceil(s.ply / 2)}`}
                      </span>
                    </li>
                  );
                })}
              </ol>
            </div>

            <div className="mt-7 min-h-[230px]">
              <AnimatePresence mode="wait">
                {stop ? (
                  <motion.div key={`stop-${stop.ply}`}
                              initial={reduce ? false : { opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }}
                              exit={reduce ? {} : { opacity: 0, y: -10 }} transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}>
                    <p className="v3-mark" style={{ color: "var(--v3-gold)" }}>{stop.name}</p>
                    <p className="v3-lead mt-4" style={{ color: "var(--v3-navy-text)" }}>{stop.say}</p>
                    <p className="v3-text mt-4" style={{ color: "var(--v3-navy-muted)" }}>{stop.also}</p>
                    <button type="button" onClick={() => { setPly((p) => p + 1); setPlaying(true); }}
                            className="v3-btn inline-flex v3-btn-ivory mt-6">Carry on</button>
                  </motion.div>
                ) : (
                  <motion.div key="notation" initial={reduce ? false : { opacity: 0 }} animate={{ opacity: 1 }}
                              exit={reduce ? {} : { opacity: 0 }} transition={{ duration: 0.3 }}>
                    <p className="v3-mark" style={{ color: "var(--v3-navy-muted)" }}>Notation</p>
                    {/* CSS columns, not a grid: a grid lays 1. and 2. side by side on the
                        first row, so the moves read across instead of down. */}
                    <ol className="v3-cap v3-tnum mt-4 columns-2 gap-x-7 sm:columns-3 lg:columns-2">
                      {pairs.map(([w, b], i) => {
                        const live = ply >= i * 2 + 1 && ply <= i * 2 + 2;
                        return (
                          <li key={`${w}-${i}`} className="flex gap-2 py-[3px]"
                              style={{ color: live ? "var(--v3-navy-text)" : "rgb(182 190 204 / 0.62)" }}>
                            <span style={{ color: "rgb(182 190 204 / 0.45)" }}>{i + 1}.</span>
                            <span className={ply >= i * 2 + 1 ? "" : "opacity-45"}>{w}</span>
                            {b && <span className={ply >= i * 2 + 2 ? "" : "opacity-45"}>{b}</span>}
                          </li>
                        );
                      })}
                    </ol>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </div>
        </div>

        <div className="v3-rule mt-14 pt-8" style={{ borderTopColor: "var(--v3-navy-border)" }}>
          <div className="flex flex-wrap items-center gap-3">
            <Tag kind="restricted" />
            <p className="v3-cap v3-measure" style={{ color: "var(--v3-navy-muted)" }}>
              Watch With Coach runs in the product behind a feature switch that is
              turned on account by account, so it is not yet something every visitor
              can open. The replay above is the real board component and a real
              historical game, and the arrows and stops are written, not generated
              live. No living player endorses anything here.
            </p>
          </div>
        </div>
      </Hold>
    </Band>
  );
}
