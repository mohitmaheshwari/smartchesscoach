/**
 * One moment from his own game, on a board.
 *
 * It plays the last few moves once, when the student can see it, and stops on
 * the move being talked about. After that he drives. With reduced motion it
 * simply rests on that move.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useReducedMotion } from "framer-motion";
import { ArrowRight, ChevronLeft, ChevronRight, Pause, Play } from "lucide-react";
import LichessBoard from "@/components/LichessBoard";
import { replayFrames } from "./replayFrames";

const STEP_MS = 1150;
const NONE = [];

export default function Replay({ example, autoPlay = false, caption = true, link = true, label }) {
  const reduce = useReducedMotion();
  const story = useMemo(() => replayFrames(example), [example]);
  const root = useRef(null);
  const [at, setAt] = useState(0);
  const [until, setUntil] = useState(null);
  const [touched, setTouched] = useState(false);

  const rest = story?.rest ?? 0;
  useEffect(() => {
    setTouched(false);
    setUntil(null);
    if (!autoPlay || reduce) { setAt(rest); return undefined; }
    setAt(0);
    if (typeof IntersectionObserver === "undefined" || !root.current) { setAt(rest); return undefined; }
    let started = false;
    const seen = new IntersectionObserver((entries) => {
      if (started || !entries.some((e) => e.isIntersecting)) return;
      started = true;
      setUntil((now) => (now === null ? rest : now));
    }, { threshold: 0.5 });
    seen.observe(root.current);
    return () => seen.disconnect();
  }, [story, rest, autoPlay, reduce]);

  useEffect(() => {
    if (until === null) return undefined;
    if (at >= until) { setUntil(null); return undefined; }
    const t = setTimeout(() => setAt((i) => Math.min(i + 1, until)), STEP_MS);
    return () => clearTimeout(t);
  }, [at, until]);

  if (!story) return null;
  const { frames, stages } = story;
  const frame = frames[Math.min(at, frames.length - 1)];
  const drive = (next, stop = null) => { setTouched(true); setAt(next); setUntil(stop); };

  return (
    <figure className="jy-replay" ref={root} data-testid="journey-replay" data-stage={frame.stage}>
      {label && <p className="jy-replay-label">{label}</p>}
      <div className="jy-board">
        <LichessBoard
          fen={frame.fen}
          orientation={example.orientation === "black" ? "black" : "white"}
          lastMove={frame.lastMove}
          arrows={frame.arrows.length ? frame.arrows : NONE}
          vividArrows
          viewOnly
          interactive={false}
          showDests={false}
          showCoordinates={false}
          sound={touched}
        />
      </div>
      <div className="jy-replay-bar">
        <p className="jy-replay-say" aria-live="polite">{frame.say}</p>
        <button type="button" className="jy-step" aria-label="Back one move" disabled={at === 0}
          onClick={() => drive(Math.max(0, at - 1))}><ChevronLeft /></button>
        <button type="button" className="jy-step" aria-label={until !== null ? "Pause" : "Play it again"}
          onClick={() => (until !== null ? drive(at) : drive(0, rest))}>
          {until !== null ? <Pause /> : <Play />}
        </button>
        <button type="button" className="jy-step" aria-label="Forward one move" disabled={at >= frames.length - 1}
          onClick={() => drive(Math.min(frames.length - 1, at + 1))}><ChevronRight /></button>
      </div>
      {stages.length > 1 && (
        <div className="jy-chips">
          {stages.map((s) => (
            <button key={s.id} type="button" className="jy-chip" aria-pressed={frame.stage === s.id}
              data-testid={`journey-stage-${s.id}`}
              onClick={() => (reduce ? drive(s.to) : drive(s.from, s.to))}>
              {s.label}
            </button>
          ))}
        </div>
      )}
      {caption && (example.text || example.href) && (
        <figcaption className="jy-replay-cap">
          {example.text && <p>{example.text}</p>}
          {link && example.href && (
            <Link className="jy-more" to={example.href}>
              {example.when ? `Your game on ${example.when}` : "Open the game"} <ArrowRight aria-hidden="true" />
            </Link>
          )}
        </figcaption>
      )}
    </figure>
  );
}
