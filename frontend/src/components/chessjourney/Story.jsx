/**
 * Progress as the coach's story of one person.
 *
 * Not a page of panels: a thread you read top to bottom. What I first thought
 * about you, what we tried, what I think now, what has changed in your games.
 * Every part opens onto one real moment from their own board, because a
 * sentence about a student that cannot be pointed at is just an opinion.
 *
 * Deliberately absent, and not to be added back: scores, fractions, bars,
 * skill lists, "what we are working on" cards. Every number that belongs to
 * this page is already inside the sentence the coach wrote.
 */
import Replay from "./Replay";

function Chapter({ part, first }) {
  return (
    <section className="jy-ch" data-testid={`journey-chapter-${part.key}`}>
      <p className="jy-ch-when">{part.heading}</p>
      <div className="jy-ch-said">
        {(part.said || []).map((line) => (
          <p key={line.slice(0, 48)} className={first ? "jy-lead jy-lead-soft" : "jy-para"}>{line}</p>
        ))}
      </div>
      {part.at && (
        <div className="jy-ch-board">
          <Replay example={part.at} autoPlay={first} />
        </div>
      )}
      {part.ask && (
        <p className="jy-ch-ask" data-testid={`journey-chapter-ask-${part.key}`}>{part.ask}</p>
      )}
    </section>
  );
}

export default function Story({ story }) {
  const parts = (story?.chapters || []).filter((p) => p?.heading && (p.said || []).length);
  if (!parts.length) return null;
  return (
    <div className="jy-wrap jy-story" data-testid="journey-story">
      {story.sample && (
        <p className="jy-sample" data-testid="journey-story-sample">
          Sample text, not this student’s. The boards are their real games.
        </p>
      )}
      {parts.map((part, i) => <Chapter key={part.key} part={part} first={i === 0} />)}
    </div>
  );
}
