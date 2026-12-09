/**
 * SessionObjectiveCard — what the coach is working on with you today, and why.
 *
 * The backend has composed this since the pilot shipped and nothing rendered
 * it: `session_objective` reached the browser, `CoachPlay.jsx` set it into
 * state, and no component read that state. So the student was never told what
 * their coach had decided to watch for. This is that message, and nothing in
 * it is newly computed — every line below is a field that already existed.
 *
 * What it may say, and what it may not
 * ------------------------------------
 * The WHY is the honest part, and it is drawn only from things that are
 * evidence:
 *
 *   carry.opening_line     what the practice attempts actually showed. Written
 *                          to name no square and no move, so it carries no
 *                          chess claim and needs no board verification.
 *   from_last_session      the student's OWN words from the last conversation,
 *                          quoted back.
 *
 * `tentative_reading` is deliberately NOT shown. It is the coach's guess at
 * why, it is labelled tentative in the store for that reason, and the
 * reviewer's standing instruction is that a tentative behavioural reading is
 * never presented to the student as established fact. It stays where it is
 * useful: in what the AI reads at the moment itself, where a real position can
 * test it.
 *
 * `assisted` changes the wording rather than being hidden. Being shown a move
 * and playing it back is not finding it, and the student hears it the same way
 * the store records it.
 */

/**
 * The sentence that carries the point, without the clause that follows it.
 *
 * Not cosmetic. Measured on a 390x844 phone with the real backend: the
 * coaching sheet's collapsed peek gives this card about 130px, the full card
 * needed 219px, and the screenshot showed it cut off at "I'll mostly stay out
 * of your" with the reason entirely below the fold. The student could not
 * read why the coach had picked today's goal, which is the whole requirement.
 *
 * The trailing clauses are tone, not information: "I'll mostly stay out of
 * your way" after the goal, "Take your time with this one" after the reason.
 * Leading with the sentence that carries the meaning fits the glance and
 * reads better on a desktop too.
 */
export function leadSentence(text) {
  const whole = String(text || "").trim();
  if (!whole) return "";
  const end = whole.search(/[.!?](\s|$)/);
  if (end === -1) return whole;
  return whole.slice(0, end + 1).trim();
}

export function objectiveLines(objective) {
  if (!objective?.has_objective) return null;
  const what = leadSentence(objective.opening_line);
  if (!what) return null;

  const carry = leadSentence(objective.carry?.opening_line);

  // His own words from last time. Quoted, never interpreted.
  const last = objective.from_last_session || {};
  let said = "";
  if (last.has_carry) {
    const words = String(last.student_said || "").trim();
    const moves = (last.student_moves || []).filter(Boolean);
    if (words) {
      said = `Last time you told me: “${words}”`;
    } else if (moves.length) {
      said = last.assisted
        ? `Last time you played back the move I had already named: ${moves.join(" ")}`
        : `Last time you showed me this on the board: ${moves.join(" ")}`;
    } else if (String(last.student_option || "").trim()) {
      said = `Last time you chose: “${String(last.student_option).trim()}”`;
    }
  }

  return { what, why: carry, said };
}

const SessionObjectiveCard = ({ objective, className = "" }) => {
  const lines = objectiveLines(objective);
  if (!lines) return null;

  return (
    <div
      className={`rounded-lg border border-border bg-muted/30 px-3.5 py-2.5 ${className}`}
      data-testid="session-objective-card"
    >
      {/* The named scale's floor rather than the 10px literal this card used
          before: 10-11px label text is the admin-tool density the type scale
          exists to get rid of. The wide tracking is kept, so it still reads as
          the same eyebrow. `cg-eyebrow` was the other option and is not used
          here on purpose — it is a green brand accent, and this card sits
          inside a muted panel where that reads as a second colour. */}
      <p className="text-meta uppercase tracking-[0.2em] text-muted-foreground font-semibold mb-1.5">
        Today&rsquo;s goal
      </p>
      {/* The goal and its reason are ONE block, not two stacked paragraphs.
          Measured on a 390x844 phone against the real backend: the coaching
          sheet's collapsed peek shows about 130px of this card, and as two
          paragraphs the reason sat below the fold — the student read what the
          coach had chosen and never read why. Flowing them together fits both
          into the glance. They stay separately addressable so each can be
          asserted on its own. */}
      {/* 12px on a phone, 14px from `lg` up. Both are steps on the named
          scale, and 12px is its sanctioned floor — this is not a nudged
          literal. Measured: at 14px the reason was still cut mid-sentence in
          the collapsed peek, and the choice is between the scale's floor and
          the student not reading why at all. The desktop column has room, so
          it keeps the larger step. */}
      <p className="text-meta lg:text-note leading-snug lg:leading-relaxed text-foreground">
        <span data-testid="session-objective-what">{lines.what}</span>
        {lines.why && (
          <>
            {" "}
            <span className="text-muted-foreground"
                  data-testid="session-objective-why">
              {lines.why}
            </span>
          </>
        )}
      </p>
      {lines.said && (
        <p className="mt-1.5 text-meta lg:text-note leading-snug lg:leading-relaxed text-muted-foreground"
           data-testid="session-objective-said">
          {lines.said}
        </p>
      )}
    </div>
  );
};

export default SessionObjectiveCard;
