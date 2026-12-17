/**
 * LastGameCard
 *
 * Who was the better player in the game he just finished.
 *
 * Every other card on this page is built from his moves alone, because
 * `move_evaluations` only ever stored his side. This one reads both sides of
 * the PGN, which is why it can say something none of the others can: whether
 * he was outplayed, whether he outplayed them, and whether the board or the
 * clock decided it.
 *
 * Two rules it follows and the others do not:
 *   - no engine figure reaches the player. The numbers are in `measured`,
 *     for review, and are never rendered.
 *   - no counts, no streaks, no "your fourth time". One game, described once.
 *
 * It is laid out as the section below it is laid out -- board left, writing
 * right, `cg-` primitives, one quiet action -- because it is part of that
 * page and not a widget visiting it. Mohit, 2026-10-16, on the first cut:
 * *"UX sucks"*. That cut drew its own board out of unicode glyphs with a
 * text-shadow outline, stacked everything in a column and finished with a
 * full-width slab of teal, none of which this page does anywhere else.
 *
 * The review costs several seconds the first time a game is seen, so this
 * fetches on its own and renders nothing until it has an answer. It must
 * never hold up the rest of Home.
 *
 * 2026-10-21, docs/game_story_on_screen_scope.md: the card also carries the
 * game's story -- up to three lines, each located by the move itself, never
 * a move number. When the coach has picked a game to review, the card is
 * about that game instead of the last one. The board follows the story's
 * first move, so the picture and the first line always point at the same
 * move; `board.source` says which one it is.
 */
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import LichessBoard from "@/components/LichessBoard";
import { ChevronRight, Clock3 } from "lucide-react";

import { API } from "@/App";

// `withLesson={false}` drops the line under the headline, which carries the
// coach's teaching when one was written. Home 3 shows one lesson per page and
// the week's step is that lesson, so it keeps the board and the link only.
export default function LastGameCard({ withLesson = true }) {
  const navigate = useNavigate();
  const [card, setCard] = useState(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`${API}/coach/last-game-card`, { credentials: "include" });
        // 204 is the honest empty state: nothing to say, so show nothing.
        if (!alive || !res.ok || res.status === 204) return;
        const body = await res.json();
        if (alive && body && body.headline) setCard(body);
      } catch {
        /* Home must render without this card. */
      }
    })();
    return () => { alive = false; };
  }, []);

  if (!card) return null;
  // Older responses carry only `turning_point`; the shape is the same.
  const turning = card.board || { source: "turning_point", ...(card.turning_point || {}) };
  const fromStory = turning.source === "story";
  const lines = Array.isArray(card.story_lines) ? card.story_lines : [];
  const reviewUrl = card.review_url || (card.game_id ? `/game/${card.game_id}` : null);

  return (
    <section
      data-testid="last-game-card"
      className="mb-10 overflow-hidden rounded-[28px] border border-border/70 bg-card p-6 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.35)] md:p-8"
    >
      <div className="flex flex-col gap-7 md:flex-row md:items-start md:gap-9">
        {turning.fen_before && (
          <div className="w-full max-w-[240px] shrink-0">
            <div className="aspect-square w-full">
              {/* The product's own board. This card used react-chessboard, so
                  Home showed a different board from the 61 files around it.
                  The arrow colour moves from the hex "#b45309" to the brush
                  name "amber": LichessBoard matches colour NAMES, and handed
                  a hex it falls through to blue. The two tinted squares are
                  dropped -- `lastMove` highlights exactly that pair, in the
                  board's own language. */}
              <LichessBoard
                fen={turning.fen_before}
                orientation={turning.board_orientation === "black" ? "black" : "white"}
                viewOnly
                interactive={false}
                showDests={false}
                /* Draw the move the sentence names. The board shows the
                   position BEFORE it, so without this the card points at a
                   move that is not on the board yet -- on 4...Bd6 that meant
                   a near-starting position with every piece at home and the
                   only hint in the text. Mohit: "look at board, it doesn't
                   make sense." */
                arrows={
                  turning.from && turning.to
                    ? [[turning.from, turning.to, "amber"]]
                    : []
                }
                lastMove={
                  turning.from && turning.to ? [turning.from, turning.to] : null
                }
              />
            </div>
            {turning.san && (
              <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground">
                {fromStory ? "You played " : card.turning_point_is_theirs ? "They played " : "You played "}
                <span className="font-mono text-foreground">{turning.san}</span>
                {fromStory ? " here." : " here. It is where the game turned."}
              </p>
            )}
          </div>
        )}

        <div className="min-w-0 flex-1">
          <p className="cg-eyebrow !text-[10px]">
            {card.chosen_by === "coach_pick" ? "A game worth reviewing" : "Your last game"}
          </p>

          <h2 className="mt-3 font-heading text-[22px] leading-[1.2] tracking-[-0.025em] text-foreground md:text-[26px]">
            {card.headline}
          </h2>
          {withLesson && card.detail && (
            <p className="mt-3 max-w-[560px] text-[15px] leading-relaxed text-muted-foreground">
              {card.detail}
            </p>
          )}

          {lines.length > 0 && (
            <div className="mt-6" data-testid="last-game-story">
              {/* The game's story type when the ledger story chose one
                  ("A win with narrow escapes"), else the plain heading. */}
              <p className="cg-eyebrow !text-[10px]">{card.story_title || "What this game left you"}</p>
              <ul className="mt-3 space-y-2.5">
                {lines.map((line, i) => (
                  <li
                    key={`${line.kind}-${line.san || ""}-${i}`}
                    className="flex items-start gap-3 text-[14px] leading-relaxed"
                    data-testid="last-game-story-line"
                  >
                    <span
                      aria-hidden="true"
                      className={`mt-[7px] h-2 w-2 shrink-0 rounded-full ${
                        line.polarity === "positive"
                          ? "bg-emerald-500"
                          : line.kind === "theirs" || line.polarity === "neutral"
                          ? "bg-muted-foreground/50"
                          : line.kind === "stretch"
                          ? "bg-amber-500"
                          : "bg-red-500"
                      }`}
                    />
                    <span className="min-w-0 text-foreground/90">
                      {line.san && (
                        <span className="mr-2 font-mono text-foreground">{line.san}</span>
                      )}
                      {line.text}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* The clock note (9F, Version A): words only, never a time or a
              count. The habit line comes only when his own games back it. */}
          {card.clock_note && card.clock_note.line && (
            <div
              data-testid="last-game-clock-note"
              className="mt-6 rounded-2xl border border-amber-500/30 bg-amber-500/[0.06] p-4"
            >
              <p className="cg-eyebrow inline-flex items-center gap-1.5 !text-[10px]">
                <Clock3 className="h-3 w-3" />
                Your clock
              </p>
              <p className="mt-2 text-[14px] leading-relaxed text-foreground/90" data-testid="clock-note-line">
                {card.clock_note.line}
              </p>
              {card.clock_note.habit_line && (
                <p className="mt-2 text-[14px] font-medium leading-relaxed text-foreground" data-testid="clock-note-habit">
                  {card.clock_note.habit_line}
                </p>
              )}
              <button
                type="button"
                onClick={() => navigate(card.clock_note.panel_url || "/training/pattern/time_management")}
                className="mt-3 inline-flex items-center gap-1 text-[13px] font-semibold text-amber-700 hover:underline dark:text-amber-300"
              >
                See your clock
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {card.decided_by === "clock" && card.state === "clock" && (
            <span className="mt-4 inline-flex items-center gap-1.5 rounded-full border border-amber-500/40 bg-amber-500/10 px-3 py-1 text-[11px] font-semibold text-amber-700 dark:text-amber-300">
              <Clock3 className="h-3 w-3" />
              The clock, not the board
            </span>
          )}

          <div>
            <button
              type="button"
              onClick={() => reviewUrl && navigate(reviewUrl)}
              className="cg-secondary-action mt-6"
            >
              See the moment
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
