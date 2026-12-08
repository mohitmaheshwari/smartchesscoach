# Objective → practice connection (Play With Coach)

Scope source: the owner's "Complete the Coaching Relationship" directive, section 6
("Connect understanding to Play With Coach"), which is treated as the signed scope for
this work. The directive's own boundaries are quoted in section 4 below. Sections 8 and
9 of the directive (observe during practice, complete the exercise feedback loop) are
in scope only to the minimum that makes this a loop rather than a one-way launch.

Everything numeric below was measured against production over the read-only tunnel on
2026-12-08 and is cited where it is used.

---

## 0. Existing surfaces audit

**What already exists for this user need**

| Piece | Where | State, measured |
|---|---|---|
| The stored coaching objective | `user_active_focus`, read through the single reader `services/focus_bridge.get_active_focus_bundle` | **Built and populated.** 60 users each hold one active weakness focus. topic_key: piece_safety 36, time_management 11, missed_tactic 7, king_safety 6. Rows carry `baseline_metric`, `evidence_summary`, `picker_evidence_count`, `diagnosis_detector_id`, `detector_quality_grade`. |
| The objective as a sentence | `services/session_goal_service.derive_session_goal` → `session.session_goal.text` → the sidebar's "Today's goal" card (`CoachPlaySidebar.jsx:1130`) | **Built and shipped.** It is a sentence and nothing else. Nothing connects a move to it. |
| A library of real decisions the student made | `move_observations` | **Built.** 822,945 rows, schema 27, indexed on `user_id`. Each row carries `fen_before`, `move_san`, `move_uci`, `game_id`, `move_number`, `cp_loss`, and the detector verdicts. |
| A way to launch Play With Coach from a chosen position | `CoachPlayStartRequest.starting_fen` / `practice_mode` / `source_game_id` (`routes/coach_play.py:412-417`), honoured at `coach_play/coach_game_session.py:401` | **Built in code, never reached.** 0 of 516 `coach_sessions` have `practice_mode: true`, 0 have a `source_game_id`, and 0 start from a non-standard FEN. |
| A grader that can judge a new move against the objective, with no engine | `destination_safety_detector.grade_destination_safety_candidate(fen, move)` (`:628`) | **Built.** Returns pass / fail / unmeasured with a reason, from two independent exchange proofs that must agree. |
| Somewhere to record an attempt | `training_solve_attempts` | **Built.** 118 rows, with `position_id` in the resolvable form `game_<id>_m<n>`, `user_move`, `solved`, `pattern_type`, `time_taken_seconds`. Missing the exact FEN, the objective, and whether help was given. |
| Habit → practice routing | `services/player_coach_habit.PRACTICE_KEY` (`:55`) | **Built, but routes only to the puzzle drill** on PrescribedTraining. Nothing in it reaches Play With Coach. |

**Overlap** — the objective exists, the position library exists, the launch parameter
exists, the grader exists, and the attempt store exists. There is no overlap to resolve
with another feature, because no surface joins them.

**The genuine gap** — the missing piece is the map from an objective to a situation.
This matches what was already filed: *no objective→situation map; habit routes only to a
puzzle drill; only a trap reaches PWC*.

**Decision: EXTEND.** Nothing new is designed. One new module holds the map, one new
read endpoint exposes it, one new write endpoint records the attempt, and the existing
Play With Coach launch parameters carry the student to the board. The teaching engine is
not touched.

---

## 1. What it is

Today the coach tells a student what they are working on and then hands them a normal
game from the normal starting position. The sentence and the game have nothing to do with
each other.

This change makes the objective something the student can walk into. The coach picks a
position from one of the student's own games — a real moment where this exact weakness
showed up — and opens the board there, with the student to move, facing the decision they
got wrong the first time. The coach says why this position, in two plain sentences. When
the student moves, the coach judges that one move against the objective and says whether
they met it. The attempt is written down against the objective, so the next session knows
what happened.

Two objectives are connected, not one, because a map with a single entry is not a map.

---

## 2. What the student sees

On the Play With Coach setup screen, under the goal:

```
┌──────────────────────────────────────────────────────────┐
│  Today's goal                                            │
│  Before every move, a quick check — is anything of mine   │
│  left undefended?                                         │
│                                                           │
│  I found a moment from your own game.                     │
│  On move 23 against Rk_1990 you put your bishop on f2     │
│  and Kxf2 took it. Same position, your move again.        │
│                                                           │
│            [ Practise this position ]                     │
└──────────────────────────────────────────────────────────┘
```

The board then opens at that position with the student to move. After their move, the
coach answers in two sentences, e.g.:

> That keeps everything covered. Nothing of yours can be taken on that square.

or

> Bf2 again — Kxf2 takes it, and you are two pawns down. Look at what guards the square
> before you put a piece on it.

When the student's objective has no position behind it, the card does not appear at all
and the goal sentence stands alone. It never says "practise this" with nothing to open.

---

## 3. In scope (V1)

- A map from objective to practice situation holding **exactly two** entries,
  `piece_safety` and `missed_tactic`, chosen because they are the two stored topic_keys
  with a proved board source (measured: piece_safety 36/36 users have ≥5 positions,
  median 43, min 7; missed_tactic 7/7 have ≥1 and 6/7 have ≥5, median 12, min 4).
- Position selection from `move_observations` by `user_id`, using the detector verdict
  the objective is defined by, never a raw `cp_loss` ranking.
- The same position is never served twice to the same student.
- A read endpoint returning one situation, or an honest refusal naming the reason.
- The existing `starting_fen` / `practice_mode` / `source_game_id` launch, reached for
  the first time.
- Grading of the student's move against the objective, by the existing prover for
  `piece_safety` and by the stored winning move for `missed_tactic`. No new prover.
- The attempt written to `training_solve_attempts` with the exact FEN, the objective key,
  the resolvable source reference, the move actually played, and whether help was given.
- The card on the Play With Coach setup screen, checked rendered on phone and desktop.

## 4. Explicitly out of scope (V1)

Quoted boundaries from the directive, section 6: *"The six examples are not six new
systems"*, *"Reuse existing lesson keys, practice keys, position selection"*, *"Start
with two genuinely different coaching objectives"*, *"Do not redesign the teaching
engine."* Accordingly:

- **`king_safety` and `time_management` get no practice.** Measured: 0 of the 6 users
  with a `king_safety` focus have any board position a detector proves, and
  `time_management` is not a board objective at all. That is 17 of 60 users (28%) who see
  the goal sentence and no practice card. Not papered over; stated here and reported.
- No new detector, prover, classifier or personality score.
- No change to `teaching_engine.py` and no new lesson type.
- No corpus backfill and no re-derive. Selection reads rows that already exist.
- No historical migration of `training_solve_attempts`.
- No change to how the objective itself is picked. `primary_weakness_picker` and
  `focus_bridge` are read, never written.
- No puzzle-drill changes. `PRACTICE_KEY` keeps routing the Learn page as it does.
- No engine call added to the practice-suggestion read path.

## 5. Success criteria

Behaviour-changing, and each one checkable:

1. A student with a `piece_safety` or `missed_tactic` focus can open Play With Coach and
   reach a board set to a position from their own game, in one tap, without a developer.
   (Today: impossible — 0 of 516 sessions ever started from a non-standard FEN.)
2. The move they then play is judged against the objective and answered in two sentences
   that name the actual square and the actual reply.
3. The attempt is readable afterwards against the objective: FEN, objective, source
   reference, move played, help given.
4. A student whose objective has no board source sees no practice card and no broken
   promise.
5. The full path is demonstrated in the running product for two students with
   **different** objectives, with screenshots — not described in a report.

## 6. Open questions

- **Question:** should the practice position come from the most recent game with the
  problem, or the clearest instance of it?
  **Why unresolved:** no data yet on which a student finds more convincing.
  **Unblocking step:** V1 takes the most recent qualifying position, because recency is
  the one thing the student can still remember playing. Revisit once attempts exist.

- **Question:** after a successful attempt, does the objective change?
  **Why unresolved:** that is directive section 8 ("the next coaching decision must change
  when evidence warrants") and depends on attempts existing first.
  **Unblocking step:** V1 records the attempt and changes nothing automatically. The
  stored attempt is the input that section 8 will read.

- **Question:** should the coach's opponent answer the practice position at full strength?
  **Why unresolved:** the position is often already lost or already winning, so a normal
  game from there may be pointless.
  **Unblocking step:** V1 grades the single move the objective is about and does not
  depend on the game that follows.

## 7. Pre-code requirements

- [x] The stored objective is real and populated — 60 users, 4 topic_keys, measured.
- [x] A board source exists for the chosen objectives — measured per user, above.
- [x] A grader exists that needs no engine — `grade_destination_safety_candidate`.
- [x] The launch parameter exists and is honoured — `coach_game_session.py:401`.
- [x] An attempt store exists with a resolvable source reference —
      `training_solve_attempts.position_id` in `game_<id>_m<n>` form.
- [x] The `free_material` predicate corrected from `fires` to `coachable`: a sampled
      `fires` row called `Bxe2` a missed chance when the player had taken the same queen
      with a different piece, and the detector itself said `coachable: false`.
      `fires` is 20,410 rows; `coachable` is 4,891.
- [x] Scope source: directive section 6, accepted for implementation by the owner
      ("The inspection is accepted. We now have sufficient information to proceed with
      implementation").
