/**
 * "Since they joined" — real rating curves on the pricing page.
 *
 * Mohit pointed at this twice: a row of real players with a sparkline from
 * the day they joined to now. This is ours, with two deliberate differences
 * from the reference.
 *
 * 1. IT CARRIES ITS OWN DENOMINATOR. Measured on production 2026-11-27: of
 *    the 55 players with enough games since signing up, 32 went up, 2 held
 *    and 21 went DOWN. (It recomputes hourly; on 2026-11-30 it read 57 /
 *    32 / 24.) The strip shows the best eight, like any such strip, but the
 *    line underneath says how many there were and how many fell. A proof
 *    panel you cannot check against its own base rate is an advert. It is
 *    also, in practice, more convincing: a page that admits two dozen people
 *    lost rating is easier to believe about the eight who gained.
 *
 * 2. NO HANDLES, NO FACES. The reference shows usernames and avatars. A
 *    chess.com handle is public, but printing it beside our product name
 *    asserts that this person uses ChessGuru, which nobody agreed to, and
 *    there is no consent field on the user document. Turning that on needs
 *    a consent flow and is Mohit's call, not a default.
 *
 * And nothing here says we caused it. On 2026-11-26 one player's rating rose
 * 337 points across 754 analysed games while their mistake rates barely
 * moved, and most of these accounts predate the coaching features. "Since
 * they joined" states when the clock started, not what moved the needle.
 *
 * 3. ONE RATING PER CARD (2026-12-09). The top card said +1215 because it ran
 *    a brand-new account's 800 into that player's real 1939, on a line that
 *    joined every site and time control together. The server now measures one
 *    rating on one site and drops anyone whose first number was assigned
 *    rather than earned; the card says which rating it is, so a reader can
 *    see that it is a like-for-like pair.
 *
 * THE CAROUSEL. Until 2026-11-30 this was a bare overflow-x-auto row: 1,876
 * pixels of cards in a 976-pixel box, with no arrows, no dots and no snap.
 * On a desktop with a mouse there is no gesture for that — a vertical wheel
 * over a horizontal scroller does nothing unless you happen to know about
 * shift — so four of the eight cards were unreachable. It now has arrows,
 * dots, drag, keyboard and snap, and it fades at the edges so you can see
 * there is more.
 */

import React, { useCallback, useEffect, useId, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useCountUp, useInView, useLiveInView, useReducedMotion } from "./useReveal";

/* ------------------------------------------------------------- sparkline */

/**
 * A plain polyline with an area wash under it. No library for 24 numbers.
 *
 * pathLength="1" normalises the stroke length, so the draw-in is one dash
 * offset from 1 to 0 and never has to be measured in the DOM.
 */
function Spark({ curve, draw, width = 196, height = 56 }) {
  const gid = useId();
  if (!curve || curve.length < 2) return null;

  const lo = Math.min(...curve);
  const hi = Math.max(...curve);
  const span = hi - lo || 1;
  const stepX = width / (curve.length - 1);
  // 4px inset top and bottom so the stroke is never clipped.
  const y = (v) => 4 + (height - 8) * (1 - (v - lo) / span);
  const pts = curve.map((v, i) => `${(i * stepX).toFixed(1)},${y(v).toFixed(1)}`);
  const last = pts[pts.length - 1].split(",");
  const on = draw ? "is-in" : "";

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="h-14 w-full overflow-visible"
      preserveAspectRatio="none"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id={`${gid}-wash`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="currentColor" stopOpacity="0.3" />
          <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>

      <polygon
        points={`0,${height} ${pts.join(" ")} ${width},${height}`}
        fill={`url(#${gid}-wash)`}
        className={`cg-wash ${on}`}
      />
      <polyline
        points={pts.join(" ")}
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
        pathLength="1"
        className={`cg-draw ${on}`}
      />
      <circle cx={last[0]} cy={last[1]} r="3.5" fill="currentColor" className={`cg-tip ${on}`} />
    </svg>
  );
}

/* ------------------------------------------------------------------ card */

const SITE = { "chess.com": "Chess.com", lichess: "Lichess" };

/** "Chess.com rapid". Plain "rating" when the server did not say. */
const ratingName = ({ site, speed }) =>
  SITE[site] && speed ? `${SITE[site]} ${speed}` : "rating";

function JourneyCard({ journey }) {
  const ref = useRef(null);
  const seen = useInView(ref);
  const reduced = useReducedMotion();
  const run = seen && !reduced;
  const shown = useCountUp(journey.delta, run);
  const up = journey.delta > 0;
  const tone = up ? "text-emerald-400" : "text-muted-foreground";

  return (
    <li
      ref={ref}
      className="cg-slide relative flex w-60 shrink-0 snap-start flex-col gap-4 rounded-2xl border border-border bg-card/80 p-5 transition-colors duration-300 hover:border-emerald-500/40 sm:w-64"
      data-testid="journey-card"
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className={`text-3xl font-bold leading-none tabular-nums ${tone}`}>
          {up ? "+" : ""}
          {shown}
        </span>
        <span className="whitespace-nowrap text-meta uppercase text-muted-foreground" data-testid="journey-rating-name">
          {ratingName(journey)}
        </span>
      </div>

      <div className={tone}>
        <Spark curve={journey.curve} draw={run} />
      </div>

      <div className="flex items-baseline justify-between gap-2 text-note tabular-nums">
        <span className="text-muted-foreground">{journey.start}</span>
        <span className="text-muted-foreground" aria-hidden="true">
          &rarr;
        </span>
        <span className="font-semibold text-foreground">{journey.end}</span>
      </div>

      <div className="border-t border-border pt-3 text-meta uppercase text-muted-foreground">
        {journey.games.toLocaleString()} games since joining
      </div>
    </li>
  );
}

/* -------------------------------------------------------------- carousel */

// Long enough to read a card, short enough that a reader who is only
// glancing still sees the strip is alive.
const AUTOPLAY_MS = 4500;

const STYLES = `
.cg-track { scrollbar-width: none; cursor: grab; }
.cg-track::-webkit-scrollbar { display: none; }
.cg-track.is-dragging { cursor: grabbing; scroll-snap-type: none; scroll-behavior: auto; }
.cg-track.is-dragging .cg-slide { pointer-events: none; }

.cg-draw { stroke-dasharray: 1; stroke-dashoffset: 1;
           transition: stroke-dashoffset 1.1s cubic-bezier(.22,1,.36,1); }
.cg-draw.is-in { stroke-dashoffset: 0; }
.cg-wash { opacity: 0; transition: opacity .7s ease .35s; }
.cg-wash.is-in { opacity: 1; }
.cg-tip  { opacity: 0; transform: scale(.4); transform-origin: center;
           transition: opacity .3s ease .85s, transform .3s cubic-bezier(.22,1,.36,1) .85s; }
.cg-tip.is-in { opacity: 1; transform: scale(1); }

@media (prefers-reduced-motion: reduce) {
  .cg-track { scroll-behavior: auto; }
  .cg-draw, .cg-wash, .cg-tip { transition: none; }
  .cg-draw { stroke-dashoffset: 0; }
  .cg-wash { opacity: 1; }
  .cg-tip  { opacity: 1; transform: none; }
}
`;

function Arrow({ dir, onClick, disabled, label }) {
  const Icon = dir < 0 ? ChevronLeft : ChevronRight;
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      data-testid={dir < 0 ? "journey-prev" : "journey-next"}
      className="flex h-11 w-11 items-center justify-center rounded-full border border-border bg-card text-muted-foreground transition-all hover:border-emerald-500/50 hover:text-foreground disabled:pointer-events-none disabled:opacity-30"
    >
      <Icon className="h-5 w-5" strokeWidth={2.2} />
    </button>
  );
}

/**
 * One scroller, four ways to drive it: arrows, dots, drag and arrow keys.
 * Every control writes scrollLeft and then reads its own state back off the
 * element, so a plain two-finger swipe keeps all of them in agreement.
 */
function Carousel({ children, count }) {
  const track = useRef(null);
  const reduced = useReducedMotion();
  const [state, setState] = useState({ page: 0, pages: 1, atStart: true, atEnd: true });

  /* Autoplay. Mohit asked for the strip to move on its own.
     Two rules make an autoplaying carousel bearable rather than hostile:
     it never moves while a pointer or the keyboard focus is inside it, and
     the first time the reader drives it themselves it stops for good. A
     carousel that keeps yanking the card out from under the person reading
     it is the single most hated pattern on the web, and resuming after a
     few idle seconds is how that happens. */
  const frame = useRef(null);
  const live = useLiveInView(frame);
  const [auto, setAuto] = useState(true);
  const hold = useRef(false);
  const takeOver = useCallback(() => setAuto(false), []);

  const measure = useCallback(() => {
    const el = track.current;
    if (!el) return;
    const max = el.scrollWidth - el.clientWidth;
    const pages = max > 4 ? Math.ceil(el.scrollWidth / el.clientWidth) : 1;
    setState({
      pages,
      page: max > 4 ? Math.round((el.scrollLeft / max) * (pages - 1)) : 0,
      atStart: el.scrollLeft <= 4,
      atEnd: el.scrollLeft >= max - 4,
    });
  }, []);

  useEffect(() => {
    measure();
    const el = track.current;
    if (!el) return undefined;
    el.addEventListener("scroll", measure, { passive: true });
    window.addEventListener("resize", measure);
    return () => {
      el.removeEventListener("scroll", measure);
      window.removeEventListener("resize", measure);
    };
  }, [measure, count]);

  const scrollTo = (left) => {
    const el = track.current;
    if (!el) return;
    if (el.scrollTo) el.scrollTo({ left, behavior: reduced ? "auto" : "smooth" });
    else el.scrollLeft = left;
  };

  // A page is one viewport of track, less a sliver, so the card you were
  // looking at stays half in frame and the movement reads as continuous.
  const step = (dir) => {
    const el = track.current;
    if (!el) return;
    takeOver();
    scrollTo(el.scrollLeft + dir * Math.max(120, el.clientWidth - 48));
  };

  const goToPage = (i) => {
    const el = track.current;
    if (!el) return;
    takeOver();
    const max = el.scrollWidth - el.clientWidth;
    scrollTo((max * i) / Math.max(1, state.pages - 1));
  };

  /* Drag to scroll. Pointer events cover mouse and pen; touch is left to
     the browser, which already does this better than we can. */
  const drag = useRef(null);
  const onPointerDown = (e) => {
    const el = track.current;
    if (!el || e.pointerType === "touch") return;
    takeOver();
    drag.current = { x: e.clientX, left: el.scrollLeft, moved: false };
    if (el.setPointerCapture) el.setPointerCapture(e.pointerId);
  };
  const onPointerMove = (e) => {
    const el = track.current;
    if (!el || !drag.current) return;
    const dx = e.clientX - drag.current.x;
    if (!drag.current.moved && Math.abs(dx) > 3) {
      drag.current.moved = true;
      el.classList.add("is-dragging");
    }
    if (drag.current.moved) el.scrollLeft = drag.current.left - dx;
  };
  const endDrag = (e) => {
    const el = track.current;
    if (!el || !drag.current) return;
    if (el.hasPointerCapture && el.hasPointerCapture(e.pointerId)) {
      el.releasePointerCapture(e.pointerId);
    }
    el.classList.remove("is-dragging");
    drag.current = null;
  };

  const onKeyDown = (e) => {
    if (e.key === "ArrowRight") {
      e.preventDefault();
      step(1);
    }
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      step(-1);
    }
  };

  useEffect(() => {
    // No IntersectionObserver means no live in-view signal, so `live` is
    // false and this never arms: nothing moves by itself in jsdom or in a
    // crawler, which is what we want in both.
    if (!auto || reduced || !live || (state.atStart && state.atEnd)) return undefined;
    const id = setInterval(() => {
      const el = track.current;
      if (!el || hold.current) return;
      const max = el.scrollWidth - el.clientWidth;
      // At the end, rewind rather than stall. The whole point is that a
      // reader who never touches it still sees all eight.
      const to = el.scrollLeft >= max - 4 ? 0 : el.scrollLeft + Math.max(120, el.clientWidth - 48);
      if (el.scrollTo) el.scrollTo({ left: to, behavior: "smooth" });
      else el.scrollLeft = to;
    }, AUTOPLAY_MS);
    return () => clearInterval(id);
  }, [auto, reduced, live, state.atStart, state.atEnd]);

  const scrollable = !(state.atStart && state.atEnd);

  return (
    <div
      ref={frame}
      className="relative mt-7"
      onMouseEnter={() => { hold.current = true; }}
      onMouseLeave={() => { hold.current = false; }}
      onFocusCapture={() => { hold.current = true; }}
      onBlurCapture={() => { hold.current = false; }}
    >
      <style>{STYLES}</style>

      {/* The edge fade says "there is more" without a scrollbar. It sits
          over the track, so it must never eat a drag or a click, and over
          the track ONLY: spanning the controls too, it hid half the arrow. */}
      <div className="relative">
      {scrollable && !state.atStart && (
        <div className="pointer-events-none absolute inset-y-0 left-0 z-10 w-10 bg-gradient-to-r from-background to-transparent" />
      )}
      {scrollable && !state.atEnd && (
        <div className="pointer-events-none absolute inset-y-0 right-0 z-10 w-10 bg-gradient-to-l from-background to-transparent" />
      )}

      <ul
        ref={track}
        tabIndex={0}
        aria-label="Rating journeys"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onKeyDown={onKeyDown}
        className="cg-track flex snap-x snap-mandatory gap-4 overflow-x-auto scroll-smooth pb-1 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500/40"
        data-testid="journey-strip"
      >
        {children}
      </ul>
      </div>

      {scrollable && (
        <div className="mt-5 flex items-center justify-between gap-4">
          <div className="flex items-center gap-1" data-testid="journey-dots">
            {Array.from({ length: state.pages }, (_, i) => (
              <button
                key={i}
                type="button"
                onClick={() => goToPage(i)}
                aria-label={`Go to page ${i + 1} of ${state.pages}`}
                aria-current={i === state.page}
                className="group flex h-11 w-6 items-center justify-center"
              >
                <span
                  className={`block h-1.5 rounded-full transition-all duration-300 ${
                    i === state.page
                      ? "w-6 bg-emerald-400"
                      : "w-1.5 bg-muted-foreground/40 group-hover:bg-muted-foreground"
                  }`}
                />
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2">
            <Arrow dir={-1} onClick={() => step(-1)} disabled={state.atStart} label="Previous journeys" />
            <Arrow dir={1} onClick={() => step(1)} disabled={state.atEnd} label="More journeys" />
          </div>
        </div>
      )}
    </div>
  );
}

/* --------------------------------------------------------------- section */

export default function SinceTheyJoined({ data }) {
  if (!data || !data.journeys || data.journeys.length === 0) return null;
  const c = data.counts;

  return (
    // `dark` because /pricing is a dark page whatever the visitor's theme is.
    // Without it, light-theme visitors got near-black words on near-black.
    <section
      className="dark mt-20"
      style={{ "--muted-foreground": "212 9% 64%" }}
      data-testid="since-they-joined"
    >
      <h2 className="text-title font-semibold text-foreground sm:text-4xl">
        Since they joined
      </h2>

      {/* The denominator, in the same breath as the curves. */}
      <p className="mt-3 max-w-2xl text-body text-muted-foreground">
        Real ratings from ChessGuru players, counted from the day they signed
        up. Each card is one rating on one site.{" "}
        {c ? (
          <span data-testid="journey-denominator">
            Of the {c.measurable} we can measure fairly, {c.up} went up and{" "}
            {c.down} went down.{" "}
            {data.journeys.length === 1
              ? "This is the biggest gain."
              : `These are the ${data.journeys.length} biggest gains.`}
          </span>
        ) : null}
      </p>

      <Carousel count={data.journeys.length}>
        {data.journeys.map((j, i) => (
          <JourneyCard key={i} journey={j} />
        ))}
      </Carousel>

      <p className="mt-5 max-w-2xl text-note text-muted-foreground">
        We leave out players with too few games, and new accounts whose site was
        still working out their rating. A rating moves for many reasons. We are
        not claiming we caused these.
      </p>
    </section>
  );
}
