/* "What I noticed": one true thing about how the student plays.
 *
 * Board task K16. The words come from the server
 * (backend/services/player_trait_card.py) and are never built here -- the
 * server is where the rate chooses the sentence, and where the rule that no
 * number reaches the student is locked by a test.
 *
 * Two controls, both real:
 *   "Show me the moves"  the moves behind the claim, so it is checkable.
 *   "That's not me"      hides it for good and records the disagreement.
 *
 * Move numbers appear in the evidence list only, as locators for finding the
 * move -- the same role as the move's own notation. The coaching sentences
 * above them carry no number at all.
 */
import { useState } from "react";
import { Link } from "react-router-dom";

export default function NoticedCard({ noticed, onNotMe }) {
  const [open, setOpen] = useState(false);
  const [gone, setGone] = useState(false);
  if (!noticed || gone) return null;

  const moves = noticed.moves || [];

  const notMe = () => {
    setGone(true);            // it goes now; the record is a background detail
    if (onNotMe) onNotMe();
  };

  return (
    <section data-testid="my-coach-noticed"
      className="mt-6 rounded-[14px] border border-border/80 bg-muted/30 p-5">
      <h2 className="text-note font-semibold uppercase tracking-wide text-muted-foreground">
        {noticed.headline || "What I noticed"}
      </h2>

      <div className="mt-3 space-y-2">
        {(noticed.lines || []).map((line, i) => (
          <p key={i} className="max-w-[40rem] text-body text-foreground">{line}</p>
        ))}
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        {moves.length > 0 && (
          <button type="button" onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            data-testid="my-coach-noticed-show"
            className="inline-flex min-h-[44px] items-center rounded-full border border-border px-4 text-note font-medium text-foreground transition-colors hover:bg-background">
            {open ? "Hide the moves" : "Show me the moves"}
          </button>
        )}
        <button type="button" onClick={notMe}
          data-testid="my-coach-noticed-not-me"
          className="inline-flex min-h-[44px] items-center rounded-full px-4 text-note font-medium text-muted-foreground transition-colors hover:text-foreground">
          That{"’"}s not me
        </button>
      </div>

      {open && moves.length > 0 && (
        <ul className="mt-4 space-y-1.5 border-t border-border/60 pt-4"
          data-testid="my-coach-noticed-moves">
          {moves.map((m, i) => (
            <li key={`${m.game_id}:${m.ply ?? i}`} className="text-note">
              <Link
                to={`/game/${m.game_id}${m.move_number ? `?move=${m.move_number}` : ""}`}
                className="text-primary underline underline-offset-4">
                {m.move_san || "this move"}
              </Link>
              {m.was_mistake && (
                <span className="ml-2 text-muted-foreground">this one cost you</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
