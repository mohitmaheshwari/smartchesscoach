# Home 3: the clock, in the coach's words

Status: DRAFT for the coordinator, 14 Dec 2026. No code until approved.

Brief: HOME2_CONVERSATIONS.md v2 (Home 1's "advice before the next game"
moves into the combined home) and §14 #5 (a time-management conversation).

## 0. Existing surfaces audit

Checked in the code on working-code 3b5dd1da0 (R108), 14 Dec.

| What exists | Where | What it gives today | Decision |
|---|---|---|---|
| Clock advice + behaviour line | `player_coach_file.coach_lines`, `GET /api/home/coach-lines`, `HomeCoachLines` on Home 1. Signed scope `docs/home_behaviour_and_clock_scope.md` (17 Nov) | "Your 3+2 games go badly, mostly on the clock. Play 5+3 instead." / "You were winning this game when your clock ran out." | **EXTEND**: Home 3 shows neither (grep: no `coach_lines`, `clock_advice` or `home_lines` in home_three.py or HomeThree.jsx) |
| Per-move clock flag | `move_observation_deriver._classify_time_flag` (:861) on every move_observations row: `time_flag` = snap_decision / time_pressure_blunder / slow_paralysis, plus `time_spent_seconds`, `time_left_seconds` | Stored, read by no Home talk (grep: no `time_flag` in progress_two, coaching_relationship, home_two_student) | **EXTEND** the move talk with it |
| Time-management objective | `coaching_objective.OBJECTIVE_TITLES["time_management"]` = "Giving the hard moves more time"; plan focus `gap:time_management:clock_damage_exact` | An objective with no move talk. Its docstring says 11 of 82 students hold it (not re-measured) | The talk gives it a moment |
| Practice for it | `objective_practice.NO_BOARD_SOURCE["time_management"]` | No board practice, on purpose | Keep: the talk ends on clock advice, not a fake position |

What the stored flag does NOT claim (its own docstring, measured 26 Sep over 42
players): mistakes are less rushed than ordinary moves, and no player makes
mistakes faster than their usual pace. So a flag is fair for one move. It is
never evidence of a habit, and nothing here adds it up into one.

## 1. What it is

Two things the combined home is missing about the clock.

1. **Before your next game** on Home 3: Home 1's two lines, as they are, under
   today's steps. They say which clock to play and what happened on the clock
   in the last game.
2. **A move talk about time.** When a new game has a mistake the player made
   much faster than their own pace in that game, or a blunder with under 30
   seconds left, the coach can talk about that move. The talk is about the
   clock, not only the chess.

## 2. What the player sees

Home 3, under today's steps (only the blocks that are true):

```
BEFORE YOUR NEXT GAME
You were winning this game when your clock ran out.
When you are ahead, play simple moves and keep time on your clock.

Your 3+2 games go badly, mostly on the clock. Play 5+3 instead.
```

The coach's message, a snap decision (game and clock times are examples):

```
Coach: I have just been through your game on 12 December.
Coach: One moment in it is worth a minute of yours.
[Board: the position after 18.Nxe5]
Coach: When you played Nxe5, you took about two seconds.
       In that game you usually took about nine.
Coach asks: What made you play it so quickly?
  [ It looked obvious ]  [ I was short of time ]  [ I am not sure ]

-> "It looked obvious"
Coach: Obvious moves are the ones to check once more.
[Board: their reply, drawn]  Their knight on c6 can take it.
Coach: When a move looks obvious, spend a few seconds on their best answer.
  [ Play a game ]

-> "I was short of time"   (only offered when the clock says so)
Coach: Then the clock decided this one, not the chess.
Coach: <the clock advice line, if there is one>
  [ Play a game ]
```

Time-pressure blunder: "When you played Rxe4 you had 19 seconds left."
Question: "Did the clock push you into it?"

Rules: clock times may be said (the voice rule allows ratings and clock
times). "About two seconds", rounded, never decimals. Never "you are
impulsive", "you always", or anything that adds moves up into a trait.

## 3. In scope (V1)

- Home 3 renders Home 1's coach lines: `home_three.page` adds
  `before_next_game` from `player_coach_file.home_lines`; a small block in
  HomeThree.jsx. Same words, same gates, same stored answer.
- Moments from time flags: snap_decision and time_pressure_blunder only.
  The row must also have the move's own detector moment, so the board can
  show what the fast move cost.
- The talk: game line, board, the clock sentence, one question with the
  answers above, a reply per answer, ending on "Play a game".
- Coach memory: the talk records under topic `time_management` through the
  existing events (presented / responded / advice_given). No new store.
- Tests with stored-row fixtures for each flag, and for the "no claim of a
  habit" rule.

## 4. Explicitly out of scope (V1)

- slow_paralysis talks ("you thought for two minutes and still missed it"):
  it could never fire before 26 Sep, so its rows are new. Measure first.
- A time-management practice position: NO_BOARD_SOURCE stays.
- Clocks in Play with Coach 2 (the tester found they never run, #12): another
  window's fix. Until then "Play a game" does not claim to practise the clock.
- Choosing the next talk by time topic (step order in `choose_next`): coach
  memory's file. V1 uses its existing teaching_moment / objective_moment picks.
- The CG-02-01 impulsiveness engine: research, not this.

## 5. Success criteria

- Students who see a clock talk: in their next ten games, fewer flagged moves
  per game than in the ten before (same flag, same pace rule).
- Students shown "Play 5+3 instead": the share of games at the named clock
  falls in the following weeks (the signed scope's own measure).

## 6. Open questions

1. **How often is a talkable time flag there?** Why open: needs a read of
   stored move_observations (count snap_decision and time_pressure_blunder on
   new games, per student). Unblocking: Mohit's OK for a read-only count.
2. **Is the pace reference right on prod rows?** The parser bug (negative
   elapsed clamped to 0) was fixed in a73483ad9; older rows may still carry
   it. Unblocking: the same read, sampling 20 flagged moves against their PGN
   clocks.
3. **Coach-memory pick order.** Should a time moment compete with a piece
   mistake in the same game? Unblocking: coach-memory window and coordinator.
4. **Whose page block is "Before your next game" on Home 3?** It reads Home
   1's function; Home 1 stays untouched. Unblocking: coordinator.

## 7. Pre-code requirements

- Coordinator approval of this scope.
- Answers to questions 1 and 2 (live read, needs Mohit's OK). Part 1 of
  section 3 (the Home 3 block) does not depend on them and can start first.
