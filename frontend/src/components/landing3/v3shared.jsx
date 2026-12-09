/* Editorial primitives for the V3 landing page.
 *
 * These exist so the page can be composed out of RULES, MEASURES and COLUMNS
 * instead of out of rounded cards. The single biggest reason V1 and V2 read as
 * template work is that every section was the same object repeated: kicker,
 * centred heading, paragraph, three cards. Nothing here produces a card.
 */
import React, { useEffect, useRef, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";

/* One band of the page. `tone` sets the surface AND the board material, so a
 * section declares its temperature once and everything inside follows. */
export function Band({ tone = "ivory", id, className = "", style, children }) {
  const tones = {
    ivory: { background: "var(--v3-ivory)" },
    parchment: { background: "var(--v3-parchment)" },
    white: { background: "var(--v3-white)" },
    periwinkle: { background: "var(--v3-brand-surface)" },
    navy: { background: "var(--v3-navy)" },
    cobalt: { background: "var(--v3-cobalt)" },
  };
  const dark = tone === "navy" || tone === "cobalt";
  return (
    <section
      id={id}
      className={`relative ${dark ? "v3-dark" : "v3-light-board"} ${className}`}
      style={{ ...tones[tone], ...style }}
    >
      {children}
    </section>
  );
}

/* 1320px content, 64px desktop margins, 20px mobile — brief §04. */
export function Hold({ className = "", children, wide = false }) {
  return (
    <div className={`mx-auto w-full ${wide ? "max-w-[1560px]" : "max-w-[1320px]"} px-5 sm:px-8 lg:px-16 ${className}`}>
      {children}
    </div>
  );
}

export function useInView(options) {
  const ref = useRef(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const node = ref.current;
    if (!node || seen) return undefined;
    const io = new IntersectionObserver(
      (entries) => entries.forEach((e) => { if (e.isIntersecting) setSeen(true); }),
      { threshold: 0.25, ...options }
    );
    io.observe(node);
    return () => io.disconnect();
  }, [seen, options]);
  return [ref, seen];
}

/* The page's ONE signature entrance for display type: each line is clipped by
 * its own box and rises into it. 70ms stagger (brief asks 60-90ms).
 *
 * Reduced motion gets the finished type with no transform at all -- not a
 * faster animation. The lines are still separate elements so the intentional
 * line breaks survive. */
export function MaskedLines({ lines, className = "", style, delay = 0, duration = 0.72, as: Tag = "h2", id, immediate = false }) {
  const reduce = useReducedMotion();
  /* `immediate` is for the hero. Everything else waits to be scrolled to, but
     the hero headline is already on screen at load, and gating it on an
     IntersectionObserver meant it did not start until after hydration -- which
     put the brief's "0-300ms headline reveal" nearer 600ms in a real browser. */
  const [ref, seen] = useInView({ threshold: 0.4 });
  const go = immediate || seen;
  return (
    <Tag ref={ref} id={id} className={className} style={style}>
      {lines.map((line, i) => (
        <span className="v3-linemask" key={line}>
          <motion.span
            initial={reduce ? false : { y: "108%" }}
            animate={reduce || go ? { y: "0%" } : { y: "108%" }}
            transition={{ duration, delay: delay + i * 0.07, ease: [0.22, 1, 0.36, 1] }}
          >
            {line}
          </motion.span>
        </span>
      ))}
    </Tag>
  );
}

/* Supporting copy and figures get a quieter entrance than the headline: a short
 * rise, no mask. Explicitly NOT applied to every element on the page. */
export function Rise({ children, delay = 0, className = "", y = 18 }) {
  const reduce = useReducedMotion();
  const [ref, seen] = useInView({ threshold: 0.2 });
  return (
    <motion.div
      ref={ref}
      className={className}
      initial={reduce ? false : { opacity: 0, y }}
      animate={reduce || seen ? { opacity: 1, y: 0 } : { opacity: 0, y }}
      transition={{ duration: 0.6, delay, ease: [0.22, 1, 0.36, 1] }}
    >
      {children}
    </motion.div>
  );
}

/* The one uppercase label. Copper fails AA at body size (3.3:1), so the mark
 * uses ink or cobalt for text and copper only for the rule beside it. */
export function Mark({ children, tone = "cobalt", className = "" }) {
  const colour = { cobalt: "var(--v3-cobalt)", copper: "var(--v3-copper)", muted: "var(--v3-muted)", gold: "var(--v3-gold)" }[tone];
  return (
    <p className={`v3-mark flex items-center gap-3 ${className}`} style={{ color: tone === "copper" ? "var(--v3-ink)" : colour }}>
      <span aria-hidden="true" className="inline-block h-px w-8 shrink-0" style={{ background: colour }} />
      {children}
    </p>
  );
}

/* A figure with a real caption. Used wherever the page shows a board, so a
 * reader always knows whether they are looking at a product capture, a legal
 * position, or an illustration. */
export function Figure({ children, caption, className = "", align = "left" }) {
  return (
    <figure className={className}>
      {children}
      {caption && (
        <figcaption
          className={`v3-cap v3-measure-tight mt-3 ${align === "center" ? "mx-auto text-center" : ""}`}
          style={{ color: "var(--v3-muted)" }}
        >
          {caption}
        </figcaption>
      )}
    </figure>
  );
}

/* Every illustrative scene on this page carries one of these. The brief asks
 * three times over that a preview is never mistaken for a shipped capability,
 * so the label is a component rather than a sentence someone has to remember
 * to write. */
export function Tag({ kind = "illustration", className = "" }) {
  const copy = {
    illustration: "Illustrative example",
    preview: "Concept preview — not released",
    restricted: "Restricted preview",
    live: "Available today",
  }[kind];
  const live = kind === "live";
  return (
    <span
      className={`v3-cap ${live ? "v3-tag-live" : "v3-tag-muted"} inline-flex items-center gap-1.5 rounded-[4px] px-2 py-1 font-semibold ${className}`}
      style={{
        background: live ? "rgb(20 125 100 / 0.12)" : "rgb(102 107 115 / 0.12)",
        color: live ? "var(--v3-positive)" : "var(--v3-muted)",
      }}
    >
      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full" style={{ background: "currentColor" }} />
      {copy}
    </span>
  );
}

/* An oversized chess piece rendered as a SILHOUETTE rather than as the icon
 * itself. The piece SVGs are board icons: they carry a heavy black outline
 * that is correct at 40px and reads as clip-art at 300px, which is exactly the
 * "no cartoons" the brief rules out for a hero asset. Masking throws the
 * outline away and keeps only the form, then lights it from one side and lays
 * a cast shadow under it. That is the "striking silhouette" the asset brief
 * asks for, built from something we own.
 *
 * This is NOT the commissioned photography in asset briefs A-F. It is the
 * strongest honest substitute available without a camera or a renderer, and
 * the handover says so.
 */
export function PieceSilhouette({ piece = "white-knight", className = "", tone = "ivory" }) {
  const fills = {
    ivory: "linear-gradient(152deg, rgb(255 254 250) 4%, rgb(244 240 230) 38%, rgb(214 205 188) 76%, rgb(188 176 155) 100%)",
    stone: "linear-gradient(152deg, rgb(252 250 245) 4%, rgb(223 214 196) 34%, rgb(176 162 139) 72%, rgb(140 125 102) 100%)",
    walnut: "linear-gradient(152deg, rgb(150 112 74) 4%, rgb(104 74 46) 52%, rgb(66 45 27) 100%)",
  };
  const mask = {
    WebkitMaskImage: `url(/pieces/${piece}.svg)`,
    maskImage: `url(/pieces/${piece}.svg)`,
    WebkitMaskRepeat: "no-repeat", maskRepeat: "no-repeat",
    WebkitMaskPosition: "center", maskPosition: "center",
    WebkitMaskSize: "contain", maskSize: "contain",
  };
  return (
    <div className={`relative aspect-square ${className}`} aria-hidden="true">
      {/* the shadow it throws, sheared away from the light */}
      <div
        className="absolute inset-0 origin-bottom"
        /* Kept low and very soft. At 0.26 opacity with a 38deg shear it stopped
           reading as a shadow and started reading as a second, grey piece
           lying next to the first. */
        style={{ ...mask, background: "rgb(23 28 38)", opacity: 0.11,
                 transform: "skewX(52deg) scaleY(0.26) translateY(2%)", filter: "blur(16px)" }}
      />
      {/* the form */}
      <div className="absolute inset-0" style={{ ...mask, background: fills[tone] }} />
    </div>
  );
}
