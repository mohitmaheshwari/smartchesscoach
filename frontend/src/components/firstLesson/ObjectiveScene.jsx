import { useEffect } from "react";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import Stage from "./Stage";

/** Scene 7. One thing to work on, why, and one way to begin. `objective` is
 *  the coach's own when it has one, otherwise a first guess that says so. */
export default function ObjectiveScene({ objective, wanted, onPractise, onOpen, onHome }) {
  const title = objective?.title;
  useEffect(() => {
    track(ANALYTICS_EVENTS.ONBOARDING_OBJECTIVE_OPENED, {
      found: Boolean(title), source: objective?.first_guess ? "first_guess" : "games",
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const practise = objective?.practice;
  const told = wanted && (
    <p className="fl-note" data-testid="objective-wanted">You told me: “{wanted}” I’ll remember that.</p>
  );

  if (!objective) {
    return (
      <Stage
        title="I need a few more games."
        lead="One game isn’t enough for me to say what to work on. I’m reading the rest."
        testId="scene-objective"
      >
        {told}
        <div className="fl-actions">
          <button type="button" className="fl-btn" data-testid="objective-game" onClick={onOpen}>Look at my game</button>
          <button type="button" className="fl-quiet" data-testid="objective-home" onClick={onHome}>Go to my home page</button>
        </div>
      </Stage>
    );
  }

  return (
    <Stage title="Here’s where we start." testId="scene-objective">
      <section className="fl-goal" data-testid="objective-card">
        <h2 className="fl-h2">{title}</h2>
        <p>{objective.what_to_do}</p>
      </section>
      <p className="fl-note" data-testid="objective-why">
        {objective.first_guess
          ? "That’s from one game, so it’s my first guess, not a verdict. I’ll check it against the rest of your games."
          : "That’s from the games I’ve read so far. I’ll keep checking it as you play."}
      </p>
      {told}
      <div className="fl-actions">
        {practise && (
          <button type="button" className="fl-btn" data-testid="objective-practise" onClick={() => onPractise(practise.href)}>
            Practise it now
          </button>
        )}
        <button
          type="button"
          className={practise ? "fl-btn fl-btn-ghost" : "fl-btn"}
          data-testid="objective-game"
          onClick={onOpen}
        >
          Look at my game
        </button>
        <button type="button" className="fl-quiet" data-testid="objective-home" onClick={onHome}>Go to my home page</button>
      </div>
    </Stage>
  );
}
