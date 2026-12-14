import { useState } from "react";
import { LEVEL_QUESTION, SELF_LEVELS } from "@/lib/firstLesson";
import Stage from "./Stage";

/** For a student with no online games: where they are, and a way to begin
 *  that fits it. Someone new to chess is taught the moves, not given puzzles. */
export default function StartScene({ level: told = "", onStart, onLearn, onSkip, onBack }) {
  const [level, setLevel] = useState(told || "");
  const learner = level === "learning_moves";
  return (
    <Stage
      title="Then we’ll start from here."
      lead={told ? "Here’s where I’d begin." : `${LEVEL_QUESTION} It only decides where I start.`}
      testId="scene-start"
      onSkip={onSkip}
      onBack={onBack}
    >
      {!told && (
        <div className="fl-choices" role="group" aria-label={LEVEL_QUESTION}>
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
      )}
      <div className="fl-actions">
        {learner ? (
          <button type="button" className="fl-btn" data-testid="hub-learn" onClick={() => onLearn(level)}>
            Teach me the moves
          </button>
        ) : (
          <>
            <button type="button" className="fl-btn" data-testid="hub-diagnostic" onClick={() => onStart("diagnostic", "/diagnostic", level)}>
              Show me a few positions
            </button>
            <button type="button" className="fl-btn fl-btn-ghost" data-testid="hub-play" onClick={() => onStart("coached_game", "/play-with-coach", level)}>
              Play a game with me
            </button>
          </>
        )}
      </div>
    </Stage>
  );
}
