import { useEffect, useRef } from "react";
import BoardSoundToggle from "@/components/BoardSoundToggle";
import "@/styles/first-lesson.css";

const FONTS = "/fonts/fonts.css";

/** One scene: a headline, whatever the student can do, and optionally a board.
 *  On a phone the board comes between the question and the answers, unless
 *  `asideLast`. Give it a `key` per scene so the entrance plays and focus moves.
 *  `sound` is for a scene with a board somewhere other than `aside`: without
 *  its own mute button the app floats one over the top corner. */
export default function Stage({
  title, lead, eyebrow, children, aside, asideLast, sound, testId, onSkip, onBack, skipLabel = "Skip for now", skipTestId = "hub-skip",
}) {
  const heading = useRef(null);

  useEffect(() => {
    if (!document.querySelector(`link[href="${FONTS}"]`)) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = FONTS;
      document.head.appendChild(link);
    }
    document.documentElement.scrollTop = 0;
    heading.current?.focus({ preventScroll: true });
  }, []);

  return (
    <div className="fl" data-testid="first-lesson">
      <header className="fl-top">
        <span className="fl-wordmark">ChessGuru</span>
        <div className="fl-top-right">
          {onSkip && (
            <button type="button" className="fl-quiet" onClick={onSkip} data-testid={skipTestId}>
              {skipLabel}
            </button>
          )}
          {(sound || (aside && !asideLast)) && <BoardSoundToggle className="fl-sound" />}
        </div>
      </header>
      <main className={`fl-main ${aside ? "fl-split" : "fl-solo"} ${asideLast ? "fl-aside-last" : ""}`} data-testid={testId}>
        <div className="fl-head">
          {/* The coach's face goes here once there is one. */}
          <div className="fl-coach-mark" data-slot="coach-mark" />
          {eyebrow && <p className="fl-note fl-eyebrow">{eyebrow}</p>}
          <h1 className="fl-h" ref={heading} tabIndex={-1}><span>{title}</span></h1>
          {lead && <p className="fl-lead">{lead}</p>}
        </div>
        {aside && <div className="fl-aside">{aside}</div>}
        <div className="fl-rest">
          {children}
          {onBack && (
            <button type="button" className="fl-quiet fl-back" onClick={onBack} data-testid="hub-back">
              Back
            </button>
          )}
        </div>
      </main>
    </div>
  );
}
