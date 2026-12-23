# Watch with Coach: a chance the opponent handed over

Status: rule decided by Mohit in chat on 2026-12-22 ("watch should teach this that there was a
chance in the game that we didn't see ... we need to do this better please", then "go ahead" to
the plan below). Branch `watch-handed-chance`, built on release-169. Not live.

## 0. What exists today

- Watch already has a "their gift" stop: the opponent's move gave the student a chance, and
  the student did not take it (`picker._candidates`, kind `their_gift`). The words say "your
  opponent's move cost them; the best move here takes it" (`writer.packet`).
- It also praises a good move that took a chance (`good_find` with `took_chance`), but only
  when the move most players at the student's level would play fails.
- A chance counted only when the student stood **1.5 pawns or more ahead** after the
  opponent's move (`picker._handed`).
- The case that started this: Mohit's game, move 20, White played Bxd5. It cost White about
  1.5 pawns (Stockfish depth 24: +1.07 before, -0.37 after), but left Black only a little
  better, so it was never a chance. The quick screen put its cost at 1.47 to 1.61 pawns
  across three runs, right on Watch's 1.5 bar for an opponent's mistake.

Decision: EXTEND the existing "their gift" stop. No new stop kind, no new store.

## 1. What it is

When the opponent's move throws away 1.5 pawns or more and the student is at least level
afterwards, Watch treats it as a chance for the student, not only when the student ends far
ahead. If the student missed it, Watch stops there and shows the chance, but only when a
600-1500 player could see it: one move, and the gain is on the board by the student's next move.

## 2. What the student sees

No new screen. The stop the student already gets on that move changes its words from

> "Nf3 was stronger here."

to the "their gift" framing:

> "Your opponent's bishop move to d5 gave you a chance. The best move takes it: ..."

## 3. In scope (V1)

- `_handed` counts a chance when the opponent's move cost at least 1.5 pawns and the student
  is at least level afterwards (`HANDED_FLOOR = 0`; was 1.5 pawns ahead).
- Below 1.5 pawns ahead, the stop is told as a chance only when the better move's line shows
  the gain by `FINDABLE_LAST_PLY = 2` (the move, their reply, the student's next move): mate,
  or material won and still kept a move later (`lines.gain_shows_at`). Otherwise it stays
  "a stronger move", exactly as before.
- 1.5 pawns or more ahead: unchanged.
- Stops per game before and after, measured on local games.
- A hand check of 20 new chance stops: the move, the line, and why a 600-1500 player can find it.

## 4. Out of scope (V1)

- A stop for a chance the student **took** when the move was obvious (a plain take-back).
  Today a take-back is never praised ("a take-back is not a find"). Showing the idea behind a
  chance that was taken, such as the knight going on from d5 to e3, is V2.
- Changing the 1.5-pawn bar for an opponent's own mistake.
- Any change to the words writer beyond the existing "their gift" text.

## 5. Success criteria

- In the hand check, at least 18 of 20 new chance stops show a move a 600-1500 player can find,
  checked on the board with a tool.
- Stops per game do not grow by more than about one in three games (Mohit has an open question
  about fewer stops).

## 6. Open questions

- Should a chance the student took be shown too (V2)? Waits for Mohit after the V1 hand check.
- Exact numbers for `FINDABLE_LAST_PLY` and the 1-pawn gain: set from the measured spread of
  where the gain shows (section 7 run).

## 7. Measured (local cohort copy, Maia replaced by a shallow Stockfish stand-in)

Run in `chessguru_tasks\WATCH_CHANCE` (m2_*.jsonl), 480 games, no errors:

| set | games | stops per game, old rule | new rule |
|---|---|---|---|
| random | 40 | 3.45 | 3.45 |
| games with a near-chance | 51 | 5.75 | 5.80 |
| all the rest | 389 | 3.71 | 3.72 |

- 9 new chance stops in 480 games. Too few for the planned hand check of 20; all 9 get checked.
- 3 stops changed: one opponent stop folded into the student's chance stop right after it (as
  meant), and in two games one stop swapped for another under the two-per-topic limit.
- So the chance rule alone barely changes Watch. Section 8 is the bigger change.

## 8. Rule added by Mohit, 2026-12-22: every mistake, both sides

Mohit, in chat, after seeing that Watch made no stop at Bxd5: "it should take up all mistakes
from both sides too please". This replaces section 4's "Changing the 1.5-pawn bar for an
opponent's own mistake" (now in scope) and section 5's limit on stops per game.

- A mistake is what the review page already calls one: a move that loses 1 pawn or more
  (`stockfish_service`: mistake 100-300, blunder above). Watch's own bar was 1.5 pawns.
- Today Watch skips a mistake of either side when: it lost 1 to 1.5 pawns; the mover was still
  clearly better afterwards; the position was already lost; the mover was winning big either way;
  the deeper look did not confirm it; or the topic was already taught twice (then it is listed
  under "more moments", not stopped on).
- How many mistakes each of these drops: measured first (section 9), then the change.

## 9. Rule added by Mohit, 2026-12-23: one mistake, one stop

Mohit, in chat: "you're explaining one mistake in multiple stops ... when user makes a mistake,
you show the mistake and best move ... and then at opponent's turn if they missed it, you again
show the same thing, this is terrible". Then "yes" to the fix.

- Example (G-S12-18, move 20): stop on the student's 20.Qc2, whose line shows Bxc2 taking the
  queen; the opponent played 20...Rxa3; a second stop said Bxc2 was better. Same lesson twice.
- Now (`picker.one_lesson`): when the next move by the other side is a costly-move stop whose
  better move is exactly the punishment the first stop shows, the pair is one stop, the
  student's own. The mistake's stop already says the punishment was missed (`writer`, missed
  punishment).
- Measured on the 480 saved games (applied to the saved stops): 55 repeat stops folded in 53
  games, all of them the opponent's; 3.92 -> 3.81 stops per game. Counted only when it is the
  very same move, so this is a floor.
- Still open: section 8 (every mistake). Mohit's answer on short versus full stops is pending.
