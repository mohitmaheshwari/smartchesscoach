/**
 * Two small motion primitives for the pricing surfaces.
 *
 * Both are written so that an environment WITHOUT IntersectionObserver —
 * jsdom, a crawler, a browser with JS half-loaded — shows the finished
 * state immediately rather than an empty frame. A reveal animation that
 * can leave content invisible is a bug, not an effect.
 */

import { useEffect, useRef, useState } from "react";

/** True when the viewer has asked the OS for less animation. */
export function useReducedMotion() {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return undefined;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReduced(mq.matches);
    const onChange = () => setReduced(mq.matches);
    if (mq.addEventListener) mq.addEventListener("change", onChange);
    return () => {
      if (mq.removeEventListener) mq.removeEventListener("change", onChange);
    };
  }, []);
  return reduced;
}

/** True once the node has been scrolled into view. Never flips back. */
export function useInView(ref) {
  const unsupported = typeof IntersectionObserver === "undefined";
  const [seen, setSeen] = useState(unsupported);

  useEffect(() => {
    if (seen || unsupported || !ref.current) return undefined;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setSeen(true);
          io.disconnect();
        }
      },
      { threshold: 0.15, rootMargin: "0px 0px -8% 0px" }
    );
    io.observe(ref.current);
    return () => io.disconnect();
  }, [ref, seen, unsupported]);

  return seen;
}

/**
 * Counts up to `target` once `run` is true. When animation is off — reduced
 * motion, or no IntersectionObserver to trigger it — the number is simply
 * the number, from the first render.
 */
/**
 * Like useInView, but it keeps reporting: true while the element is on
 * screen, false once it leaves. useInView latches and disconnects, which is
 * right for a one-shot reveal and wrong for anything that should stop when
 * nobody is looking at it.
 *
 * Returns false where IntersectionObserver does not exist, which is the
 * opposite of useInView on purpose: a reveal has to end up visible without
 * one, and a thing that moves by itself has to stay still without one.
 */
export function useLiveInView(ref) {
  const [live, setLive] = useState(false);
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined" || !ref.current) return undefined;
    const io = new IntersectionObserver(
      (entries) => setLive(entries.some((e) => e.isIntersecting)),
      { threshold: 0.2 }
    );
    io.observe(ref.current);
    return () => io.disconnect();
  }, [ref]);
  return live;
}

export function useCountUp(target, run, ms = 900) {
  const animatable =
    run && typeof requestAnimationFrame === "function" && typeof IntersectionObserver !== "undefined";
  const [value, setValue] = useState(animatable ? 0 : target);
  const frame = useRef(0);

  useEffect(() => {
    if (!animatable) {
      setValue(target);
      return undefined;
    }
    const started = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - started) / ms);
      // easeOutCubic — fast first, settles on the real number.
      setValue(Math.round(target * (1 - Math.pow(1 - t, 3))));
      if (t < 1) frame.current = requestAnimationFrame(tick);
    };
    frame.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame.current);
  }, [target, animatable, ms]);

  return value;
}
