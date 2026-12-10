/** The page when there is little or nothing to say. One honest panel each. */
import { Link } from "react-router-dom";
import { Download, RotateCcw, Swords } from "lucide-react";

const PlayOne = () => (
  <Link to="/play-with-coach" className="jy-btn jy-btn-ghost"><Swords aria-hidden="true" /> Play a game</Link>
);

function Panel({ title, text, testId, children }) {
  return (
    <section className="jy-wrap jy-panel" data-testid={testId} role="status">
      <h2>{title}</h2>
      {text && <p className="jy-sub">{text}</p>}
      <div className="jy-actions">{children}</div>
    </section>
  );
}

export function NothingYet({ stage, games, onRetry }) {
  if (stage === "no_games") {
    return (
      <Panel
        testId="progress-empty"
        title="I have not read any of your games yet."
        text="Bring in the games you have already played, or play one with me. This page grows from your own moves."
      >
        <Link to="/import" className="jy-btn"><Download aria-hidden="true" /> Bring in my games</Link>
        <PlayOne />
      </Panel>
    );
  }
  if (stage === "reading") {
    const n = games?.being_read || 0;
    return (
      <Panel
        testId="progress-reading"
        title={n === 1 ? "I’m reading your game now." : n ? `I’m reading ${n} of your games now.` : "I’m reading your games now."}
        text="When the first one is done, I’ll tell you here what I saw in it."
      >
        <button type="button" className="jy-btn" onClick={onRetry}><RotateCcw aria-hidden="true" /> Check again</button>
        <PlayOne />
      </Panel>
    );
  }
  return (
    <Panel
      testId="progress-waiting"
      title="Your games are in. I have not read them yet."
      text="Open one of them, or play a game with me."
    >
      <Link to="/games" className="jy-btn">See my games</Link>
      <PlayOne />
    </Panel>
  );
}

/** Nothing loaded. Says what failed, never that the student has nothing. */
export function CouldNotLoad({ onRetry }) {
  return (
    <Panel
      testId="progress-load-error"
      title="Your journey did not load."
      text="Your games and your work are safe. Please try again."
    >
      <button type="button" className="jy-btn" onClick={onRetry}><RotateCcw aria-hidden="true" /> Try again</button>
    </Panel>
  );
}

/** Games read, but nothing to work on yet. The server's words, and one thing to do. */
export function NoObjective({ message, gamesRead }) {
  if (!message) return null;
  const few = typeof gamesRead === "number" && gamesRead < 5;
  return (
    <section className="jy-wrap jy-panel" data-testid="progress-no-objective">
      <h2>{message}</h2>
      <div className="jy-actions">
        <Link to={few ? "/import" : "/games"} className="jy-btn">{few ? "Bring in my games" : "Look at my games"}</Link>
        <PlayOne />
      </div>
    </section>
  );
}
