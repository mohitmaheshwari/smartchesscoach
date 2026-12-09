import { useEffect, useRef, useState } from "react";
import LichessBoard from "@/components/LichessBoard";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { callApi } from "@/lib/firstLesson";
import Stage from "./Stage";
import { MomentAnswer, MomentBoard } from "./Moment";

// Not "you made no mistakes": there may be some we cannot prove a reason for.
const NOTHING_PICKED = "I haven’t picked one moment out of this game, because I only show you what I’m sure of. The review goes through every move.";

/** Scene 6. One moment from their own first game: what were you going for,
 *  then look again. Everything said here was proved by the server; this page
 *  adds no chess of its own. `onDone` gets the objective for Scene 7. */
export default function DiscoveryScene({ gameId, onDone, onUnavailable }) {
  const [found, setFound] = useState(null);
  const [idea, setIdea] = useState(null);
  const [looking, setLooking] = useState(false);
  const [result, setResult] = useState(null);
  const [myMove, setMyMove] = useState(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);
  const unavailable = useRef(onUnavailable);
  unavailable.current = onUnavailable;

  // On a phone what the coach says back is below the choices, out of sight.
  const next = useRef(null);
  useEffect(() => {
    if (idea) next.current?.scrollIntoView?.({ block: "nearest" });
  }, [idea]);

  useEffect(() => {
    let gone = false;
    callApi(`/onboarding/first-discovery/${gameId}`)
      .then((got) => {
        if (gone) return;
        setFound(got);
        track(ANALYTICS_EVENTS.ONBOARDING_DISCOVERY_VIEWED, { found: Boolean(got.moment) });
      })
      .catch(() => { if (!gone) unavailable.current(); });
    return () => { gone = true; };
  }, [gameId]);

  if (!found) {
    return <Stage key="loading" title="One moment…" lead="I’m opening your game." testId="scene-discovery" />;
  }

  const { moment, praise, objective } = found;
  const done = () => onDone(objective);

  if (!moment) {
    return (
      <Stage
        key="nothing"
        title={praise ? "Let’s start with something good." : "I’ve read your whole game."}
        lead={praise || NOTHING_PICKED}
        testId="scene-discovery"
      >
        {praise && <p className="fl-note">{NOTHING_PICKED}</p>}
        <div className="fl-actions">
          <button type="button" className="fl-btn" data-testid="discovery-next" onClick={done}>Continue</button>
        </div>
      </Stage>
    );
  }

  if (!looking) {
    const { played } = moment;
    return (
      <Stage
        key="idea"
        title="What were you going for?"
        lead={`Let’s look at one moment. On move ${moment.move_number}, you played ${moment.san}.`}
        testId="scene-discovery"
        aside={(
          <div className="fl-board">
            <LichessBoard
              fen={played.fen}
              orientation={moment.you_are}
              interactive={false}
              viewOnly
              arrows={[[played.uci.slice(0, 2), played.uci.slice(2, 4), "blue"]]}
              vividArrows
              lastMove={[played.uci.slice(0, 2), played.uci.slice(2, 4)]}
              showCoordinates={false}
              edgeCoordinates
            />
          </div>
        )}
      >
        {praise && <p className="fl-praise" data-testid="discovery-praise">First, something I liked. {praise}</p>}
        <div className="fl-choices" role="group" aria-label="What were you going for?">
          {moment.ideas.map((i) => (
            <button
              key={i.id}
              type="button"
              className="fl-choice"
              aria-pressed={idea?.id === i.id}
              data-testid={`idea-${i.id}`}
              onClick={() => setIdea(i)}
            >
              {i.label}
            </button>
          ))}
        </div>
        <div aria-live="polite">
          {idea && <p className="fl-reply" data-testid="idea-reply">{idea.reply}</p>}
        </div>
        {idea && (
          <div className="fl-actions" ref={next}>
            <button type="button" className="fl-btn" data-testid="idea-next" onClick={() => setLooking(true)}>
              Look again with me
            </button>
          </div>
        )}
      </Stage>
    );
  }

  const answer = async (payload, move = null) => {
    if (result || sending) return;
    setSending(true);
    setError("");
    setMyMove(move);
    try {
      setResult(await callApi(`/onboarding/first-discovery/${gameId}/answer`, {
        idea: idea.id, answer: payload.answer || "",
      }));
      track(ANALYTICS_EVENTS.ONBOARDING_COACHING_INTERACTION_COMPLETED, { source: "first_discovery" });
    } catch {
      setMyMove(null);
      setRound((r) => r + 1);      // put the piece back
      setError("I didn’t catch that. Please try again.");
    } finally {
      setSending(false);
    }
  };
  const asked = { item: moment, result, myMove, round, sending, error, answer };

  return (
    <Stage
      key="look"
      title={moment.moment === "move" ? "Look again." : "Look from their side."}
      lead={moment.prompt}
      testId="scene-discovery"
      aside={<MomentBoard moment={asked} />}
      onBack={result ? undefined : () => setLooking(false)}
    >
      <MomentAnswer moment={asked} />
      {result && (
        <div className="fl-actions">
          <button type="button" className="fl-btn" data-testid="discovery-next" onClick={done}>Continue</button>
        </div>
      )}
    </Stage>
  );
}
