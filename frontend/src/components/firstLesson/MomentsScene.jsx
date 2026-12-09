import { useEffect, useState } from "react";
import { MOMENTS_PER_LESSON } from "@/lib/firstLesson";
import Stage from "./Stage";
import useMoment from "./useMoment";
import { MOMENT_TITLE, MomentAnswer, MomentBoard, momentQuestion } from "./Moment";

/** Scene 3. Up to three positions, and any of them can be the last. */
export default function MomentsScene({ answered, onAnswered, onDone, onSkip }) {
  const [number, setNumber] = useState(Math.min(answered + 1, MOMENTS_PER_LESSON));
  const moment = useMoment(true, onDone);
  const { item, result, load, sending } = moment;
  const last = number >= MOMENTS_PER_LESSON;

  const isAnswered = Boolean(result);
  useEffect(() => {
    if (isAnswered) onAnswered(number);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAnswered, number]);

  if (!item) {
    return (
      <Stage key="loading" title="One moment…" lead="I’m setting up the board." onSkip={onSkip} testId="scene-moments" />
    );
  }

  return (
    <Stage
      key={item.item_id}
      title={MOMENT_TITLE[item.moment]}
      lead={momentQuestion(item)}
      testId="scene-moments"
      onSkip={onSkip}
      aside={<MomentBoard moment={moment} />}
    >
      <MomentAnswer moment={moment} />
      {result && (
        <div className="fl-actions">
          <button
            type="button"
            className="fl-btn"
            data-testid="moment-next"
            disabled={sending}
            onClick={async () => {
              if (last) onDone();
              else if (await load()) setNumber(number + 1);
            }}
          >
            {last ? "Continue" : "Next position"}
          </button>
        </div>
      )}
      <p className="fl-count">
        <span data-testid="moment-count">Position {number} of {MOMENTS_PER_LESSON}</span>
        {!(result && last) && (
          <button type="button" className="fl-quiet" data-testid="moment-enough" onClick={onDone}>
            That’s enough for now
          </button>
        )}
      </p>
    </Stage>
  );
}
