import { useState } from "react";
import { SELF_LEVELS } from "@/lib/firstLesson";
import Stage from "./Stage";

/** For a student with no online games: where they are, and two ways to begin. */
export default function StartScene({ onStart, onSkip, onBack }) {
  const [level, setLevel] = useState("");
  return (
    <Stage
      title="Then we’ll start from here."
      lead="Where are you with chess right now? It only decides where I start."
      testId="scene-start"
      onSkip={onSkip}
      onBack={onBack}
    >
      <div className="fl-choices" role="group" aria-label="Where are you with chess right now?">
        {SELF_LEVELS.map((l) => (
          <button
            key={l.value}
            type="button"
            className="fl-choice"
            aria-pressed={level === l.value}
            data-testid={`hub-self-level-${l.value}`}
            onClick={() => setLevel(l.value)}
          >
            {l.label}
          </button>
        ))}
      </div>
      <div className="fl-actions">
        <button type="button" className="fl-btn" data-testid="hub-diagnostic" onClick={() => onStart("diagnostic", "/diagnostic", level)}>
          Show me a few positions
        </button>
        <button type="button" className="fl-btn fl-btn-ghost" data-testid="hub-play" onClick={() => onStart("coached_game", "/play-with-coach", level)}>
          Play a game with me
        </button>
      </div>
    </Stage>
  );
}
