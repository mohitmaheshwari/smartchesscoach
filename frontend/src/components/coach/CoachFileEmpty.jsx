/**
 * What a coach page says to a student the coach has not read yet.
 *
 * docs/coach_pages_scope.md. Measured 2026-12-09: 63 of 146 accounts have no
 * analysed game at all. `build_and_store` has no minimum, so each of them gets
 * a current, complete, entirely EMPTY coach file -- and all five coach pages
 * rendered that as empty sections, which reads as a broken page rather than as
 * a coach who has nothing to go on yet.
 *
 * The server says this in one field (`no_games`), so every surface shows the
 * same thing and none of them has to guess from empty lists.
 *
 * One component, so the five pages cannot word it five ways.
 */
import { Link } from "react-router-dom";
import { Download, Swords } from "lucide-react";

// `waiting`: his games are imported but not analysed yet, so he is not told to import them.
// `more`: what fills this page in, for one a game with the coach does not fill (Openings); null to leave it out.
export default function CoachFileEmpty({ what = "Your coach starts here", testid = "coach-file-empty", waiting = false, more }) {
  const fillsIn = waiting
    ? "Your games are in and waiting to be read. This page fills in as your coach gets through them."
    : more !== undefined
      ? more
      : "Bring in the games you have already played, or play one with your coach, and this fills in from your own moves.";
  return (
    <div className="cg-panel rounded-panel p-6" data-testid={testid}>
      <p className="text-body text-foreground">{what}</p>
      {fillsIn && <p className="mt-2 text-body text-muted-foreground">{fillsIn}</p>}
      <div className="mt-5 flex flex-wrap gap-3">
        {!waiting && (
          <Link
            to="/import"
            className="cg-primary-action !min-h-10 !px-5 !py-2.5 text-note"
            data-testid={`${testid}-import`}
          >
            <Download className="h-4 w-4" /> Bring in my games
          </Link>
        )}
        <Link
          to="/play-with-coach"
          className={waiting ? "cg-primary-action !min-h-10 !px-5 !py-2.5 text-note" : "cg-secondary-action !min-h-10 !px-5 !py-2.5 text-note"}
          data-testid={`${testid}-play`}
        >
          <Swords className="h-4 w-4" /> Play a game
        </Link>
      </div>
    </div>
  );
}
