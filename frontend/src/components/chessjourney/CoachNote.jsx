/**
 * The top of Your Chess Journey: the coach's letter to one student, and the
 * thing they are working on now. Every sentence comes from the server.
 */
import { Link } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight } from "lucide-react";
import Replay from "./Replay";

export function stillReading(games) {
  const n = games?.being_read || 0;
  if (!n) return null;
  return n === 1 ? "I’m still reading one of your games." : `I’m still reading ${n} of your games.`;
}

/** What they are developing, from whichever source the server filled in. */
export function nowWorkingOn(data) {
  const current = (data?.development?.objectives || []).find((o) => o.state === "current");
  if (current) {
    return {
      title: current.title,
      text: current.coach_next?.text || null,
      label: current.coach_next?.label || "Work on it",
      href: current.coach_next?.href || "/learn",
    };
  }
  const v1 = data?.working_on;
  if (v1?.status !== "ready") return null;
  return { title: v1.title, text: v1.what_to_do, label: "Work on it", href: "/learn" };
}

export default function CoachNote({ note, games, now, example }) {
  const reduce = useReducedMotion();
  const reading = stillReading(games);
  const lead = note?.title;
  const [first, ...rest] = note?.paragraphs || [];
  const meta = [note?.written_on, note?.because_of && `after ${note.because_of}`].filter(Boolean).join(", ");

  return (
    <header className="jy-wrap jy-top">
      <div className="jy-mast">
        <h1>Your Chess Journey</h1>
        {(meta || (reading && !note)) && (
          <p className="jy-quiet">
            {meta && <span data-testid="journey-note-date">{meta}</span>}
            {/* With no letter there is nothing for it to sit under. */}
            {reading && !note && <span data-testid="progress-reading-more">{reading}</span>}
          </p>
        )}
      </div>

      {note && (
        <div className={`jy-note ${example ? "has-board" : ""}`} data-testid="journey-note" data-status={note.status}>
          <motion.div
            key={note.id}
            className="jy-letter"
            initial={reduce ? false : { opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.4 }}
          >
            {lead && <p className="jy-lead">{lead}</p>}
            {first && <p className={lead ? "jy-para" : "jy-lead jy-lead-soft"}>{first}</p>}
            {rest.map((p) => <p key={p.slice(0, 40)} className="jy-para">{p}</p>)}
            {/* Right under the letter, so "I've read 60 of your games" and
                "I'm still reading 2" are read as one thing, not two. */}
            {reading && <p className="jy-quiet jy-reading" data-testid="progress-reading-more">{reading}</p>}
            {note.links?.length > 0 && (
              <p className="jy-links">
                {note.links.map((l) => (
                  <Link key={l.href} to={l.href} className="jy-more">{l.label} <ArrowRight aria-hidden="true" /></Link>
                ))}
              </p>
            )}
          </motion.div>
          {example && (
            <div className="jy-note-board">
              <Replay key={example.href || example.fen} example={example} autoPlay link={false} />
            </div>
          )}
        </div>
      )}

      {now && (
        <div className="jy-now" data-testid="progress-working-on">
          <div>
            <p className="jy-now-label">What we are working on</p>
            <h2 className="jy-now-title">{now.title}</h2>
            {now.text && <p className="jy-now-text" data-testid="progress-what-to-do">{now.text}</p>}
          </div>
          <Link to={now.href} className="jy-btn" data-testid="progress-to-learn">
            {now.label} <ArrowRight aria-hidden="true" />
          </Link>
        </div>
      )}
    </header>
  );
}
