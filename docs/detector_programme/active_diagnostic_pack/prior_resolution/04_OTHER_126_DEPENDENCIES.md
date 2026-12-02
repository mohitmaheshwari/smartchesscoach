# Other 126 waived rows — preserve scope

This is the source brief’s outside-scope inventory reproduced for tracking, **not newly validated**. These 126 were not requested as algorithms/definitions. Do not drop them or infer that listed infrastructure is the only obstacle. After dependency resolution, review individual semantic contracts and independently test each outcome.

## Proposed execution routing

| Source status | Rows | Next action |
|---|---:|---|
| prerequisite | 67 | Derive cheap board facts now; resolve H/CLOCK/DIFF/ACT/PLAN/RISK/AG providers and specific episode/rating dependencies in shared batches. |
| tablebase | 28 | Verify local and server WDL/DTZ, exact result coverage and per-row named mechanism. Five-piece oracle cannot solve six-plus pieces or prove every technique. |
| product | 18 | Build training event telemetry, mastery repair and delayed assessment surfaces. Keep assisted and independent attempts distinct. |
| unproven | 10 | Reuse existing code, independent benchmark and hard negatives; no new algorithm unless test demonstrates defect. |
| data | 3 | Capture draw offers, verified tournament and rated/casual flags prospectively and recover only from trusted historical metadata. |

No row disappears from the 523 catalogue.

## Source inventory


Listed so it is visible that they are tracked, not dropped. No algorithm unblocks them.


### prerequisite (67 rows)

**Blocked on a missing primitive.** Something the detector needs is stored nowhere: the clock reading at a move, a rating series over time, whether a move was active or passive. These need a backfill or a capture change - a product decision, not an algorithm. The specific primitive is named per row.

- **CG-01-02 Underconfidence** - move_activity_class: nothing stored says whether a move is active or passive. Measured 2026-11-30, the blunder-rate shorthand for this is false on our corpus.
- **CG-01-04 Opponent underestimation** - threat_was_ignorable: needs CG-05-02's prover -- a concrete opponent threat existed and the move failed to address it.
- **CG-01-06 Excessive respect** - move_activity_class (same as CG-01-02).
- **CG-01-07 Unnecessary aggression** - unsound_attack_class: needs an attack-initiation classifier.
- **CG-01-10 Material-advantage carelessness** - material_balance: cheap to derive from fen_before, but no stored field carries it and the loader does not read FENs.
- **CG-01-12 Decision hesitation** - is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).
- **CG-02-02 Critical-position rushing** - is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).
- **CG-02-05 Automatic recapture** - is_recapture: needs the previous ply's capture square; the loader does not carry opponent moves.
- **CG-02-06 Premature attack** - attack_initiation_class (same as CG-01-07).
- **CG-02-08 Premature pawn break** - pawn_break_class: no stored field marks a break.
- **CG-02-09 Impatient simplification** - tension_release_class.
- **CG-02-10 Quiet-position impatience** - unsound_complication_class.
- **CG-02-13 Plan abandonment** - plan_continuity_class.
- **CG-02-14 Repetitive maneuvering** - maneuver_repetition: derivable from the move list, but the loader keeps no per-piece move history.
- **CG-03-01 Time-pressure collapse** - clock remaining. human_model.clocks_s exists on 282 of 600 sampled games (47%); the loader does not read it yet.
- **CG-03-03 Complexity overload** - pre_move_difficulty, and Mohit's ruling of 2026-11-30 forbids defining it from the resulting error.
- **CG-03-06 Material-loss response** - material_balance (same as CG-01-10).
- **CG-03-07 King-attack response** - king_threat_prover.
- **CG-03-09 Must-win performance** - event standings and stated goals are not captured.
- **CG-03-10 Critical-moment performance** - is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).
- **CG-03-13 Counterplay resilience** - move_activity_class (same as CG-01-02).
- **CG-03-15 Excessive risk after setback** - risk_class.
- **CG-04-09 Opening repetition after loss** - needs per-opening history ordered in time.
- **CG-04-10 Rating-loss recovery pattern** - needs the rating series over dated games.
- **CG-04-11 Time-control switching** - needs the ordered game sequence.
- **CG-04-12 Performance volatility** - needs per-game quality as a series.
- **CG-04-14 Session sweet spot** - same session boundaries.
- **CG-18-02 Critical-move time allocation** - is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).
- **CG-18-03 Easy-move time waste** - is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).
- **CG-18-04 Difficult-move rushing** - is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).
- **CG-18-07 Endgame time reserve** - clock remaining (same as CG-03-01).
- **CG-18-08 Self-created time trouble** - clock remaining (same as CG-03-01).
- **CG-18-09 Time-trouble effectiveness** - clock remaining (same as CG-03-01).
- **CG-18-10 Increment utilization** - increment is not parsed; time_control stores a category string such as 'blitz', not the base+increment.
- **CG-18-15 Time-advantage exploitation** - the opponent's clock is not stored.
- **CG-18-16 Time-disadvantage resilience** - the opponent's clock is not stored.
- **CG-18-17 Clock-awareness pattern** - clock remaining (same as CG-03-01).
- **CG-18-18 Optimal personal thinking time** - needs a multi-bucket curve, not a two-group comparison.
- **CG-19-02 Material-advantage conversion** - needs episodes plus material_balance.
- **CG-19-03 Positional-advantage conversion** - needs an EDGE band in the episode extractor. The object exists and runs as of 2026-12-01 (CG-19-01 and nine others read it), but its bands are winning >= 300, balanced < 100 and losing <= -300, so 100..300 and -300..-100 are UNSETTLED and never become established states. Adding a band changes what every episode row sees and needs its own measurement.
- **CG-19-04 Initiative conversion** - needs episodes plus an initiative measure.
- **CG-19-05 Opening advantage conversion** - needs an EDGE band in the episode extractor. The object exists and runs as of 2026-12-01 (CG-19-01 and nine others read it), but its bands are winning >= 300, balanced < 100 and losing <= -300, so 100..300 and -300..-100 are UNSETTLED and never become established states. Adding a band changes what every episode row sees and needs its own measurement. Also needs a phase boundary for "leaving the opening"; the episode object carries move numbers, so that half is available.
- **CG-19-12 Opponent-mistake exploitation** - needs the opponent's rows, which the loader filters out.
- **CG-19-15 Practical survival** - needs an EDGE band in the episode extractor. The object exists and runs as of 2026-12-01 (CG-19-01 and nine others read it), but its bands are winning >= 300, balanced < 100 and losing <= -300, so 100..300 and -300..-100 are UNSETTLED and never become established states. Adding a band changes what every episode row sees and needs its own measurement.
- **CG-21-09 Open positions** - pawn_structure_class: open / closed / semi-open.
- **CG-21-10 Closed positions** - pawn_structure_class.
- **CG-21-11 Semi-open positions** - pawn_structure_class.
- **CG-21-14 Complex positions** - pre_move_difficulty, not derived from the error (ruling 5).
- **CG-21-15 Simple positions** - pre_move_difficulty (same as CG-21-14).
- **CG-21-16 Symmetrical positions** - structure_symmetry_class.
- **CG-21-17 Asymmetrical positions** - structure_symmetry_class.
- **CG-21-18 Queenless positions** - queens_on_board: one line from fen_before, but the loader does not read FENs.
- **CG-21-19 Opposite-side castling** - castling_sides: derivable from the move history.
- **CG-21-22 Familiar versus unfamiliar openings** - needs each opening's prior exposure count, in time order.
- **CG-22-01 Rating trend** - needs the rating series over dated games.
- **CG-22-02 Rating volatility** - needs the rating series.
- **CG-22-03 Rating plateau** - needs the rating series.
- **CG-22-04 Rating regression** - needs the rating series.
- **CG-22-05 Performance rating** - needs results against reliable opponent ratings.
- **CG-22-06 Skill-rating mismatch** - needs a peer benchmark across players; 55 users have 40+ analysed games, so the cohort exists but is not built.
- **CG-22-07 Hidden strength** - needs the same peer benchmark.
- **CG-22-08 Primary rating bottleneck** - waits on validated per-weakness opportunity rates.
- **CG-22-09 Secondary rating bottleneck** - waits on CG-22-08.
- **CG-22-10 Rating readiness** - waits on CG-22-06.
- **CG-22-11 Potential improvement range** - abstains by default; the contract requires supported assumptions and forbids an invented range.
- **CG-22-12 Cross-time-control skill transfer** - needs per-skill series by time control.
- **CG-22-13 Plateau cause candidates** - waits on CG-22-03.


### tablebase (28 rows)

**Blocked on the tablebase oracle.** These need exact endgame results. The Syzygy files are not on the server (`/opt/chessguru/human_chess` is empty), so the probe returns nothing. This is an ops task.

- **CG-14-02 Distant opposition** - _no specific blocker is recorded yet_
- **CG-14-03 Triangulation** - _no specific blocker is recorded yet_
- **CG-14-06 Pawn races** - _no specific blocker is recorded yet_
- **CG-14-07 Reserve tempi** - _no specific blocker is recorded yet_
- **CG-14-10 Promotion races** - _no specific blocker is recorded yet_
- **CG-14-15 Rook behind passed pawn** - _no specific blocker is recorded yet_
- **CG-14-16 Cutting off the king** - _no specific blocker is recorded yet_
- **CG-14-17 Checking distance** - _no specific blocker is recorded yet_
- **CG-14-18 Perpetual check (queen ending)** - _no specific blocker is recorded yet_
- **CG-14-19 King exposure (queen ending)** - _no specific blocker is recorded yet_
- **CG-14-20 Queen centralization** - _no specific blocker is recorded yet_
- **CG-14-26 Knight mobility** - _no specific blocker is recorded yet_
- **CG-14-27 Knight-versus-pawn technique** - _no specific blocker is recorded yet_
- **CG-14-30 Minor-piece sacrifice** - _no specific blocker is recorded yet_
- **CG-14-31 Pawn structure suitability** - _no specific blocker is recorded yet_
- **CG-14-32 Rook versus minor piece** - _no specific blocker is recorded yet_
- **CG-14-33 Queen versus rook** - _no specific blocker is recorded yet_
- **CG-14-35 King activity** - _no specific blocker is recorded yet_
- **CG-14-37 Distant passed pawns** - _no specific blocker is recorded yet_
- **CG-14-38 Tempo management** - _no specific blocker is recorded yet_
- **CG-14-39 Active defense** - _no specific blocker is recorded yet_
- **CG-14-41 Efficient conversion** - _no specific blocker is recorded yet_
- **CG-14-42 Advantage preservation (endgame)** - _no specific blocker is recorded yet_
- **CG-14-43 Unnecessary complications (endgame)** - _no specific blocker is recorded yet_
- **CG-14-44 Fortress defense** - _no specific blocker is recorded yet_
- **CG-14-46 Perpetual check (draw preservation)** - _no specific blocker is recorded yet_
- **CG-14-47 Tablebase draw preservation** - _no specific blocker is recorded yet_
- **CG-14-48 Endgame transitions** - _no specific blocker is recorded yet_


### product (18 rows)

**Blocked on a product surface that does not exist.** Training effectiveness cannot be measured until training itself is logged: which drill was served, what was answered, whether it was retried. Nothing records that yet.

- **CG-23-03 Puzzle-solving speed** - _no specific blocker is recorded yet_
- **CG-23-04 Hint dependency** - _no specific blocker is recorded yet_
- **CG-23-05 Solution dependency** - _no specific blocker is recorded yet_
- **CG-23-06 Guessing pattern** - _no specific blocker is recorded yet_
- **CG-23-07 Puzzle difficulty readiness** - _no specific blocker is recorded yet_
- **CG-23-08 Motif mastery** - _no specific blocker is recorded yet_
- **CG-23-09 Knowledge retention** - _no specific blocker is recorded yet_
- **CG-23-10 Forgetting rate** - _no specific blocker is recorded yet_
- **CG-23-11 Relearning speed** - _no specific blocker is recorded yet_
- **CG-23-12 Spaced repetition effectiveness** - _no specific blocker is recorded yet_
- **CG-23-13 Training consistency** - _no specific blocker is recorded yet_
- **CG-23-14 Training adherence** - _no specific blocker is recorded yet_
- **CG-23-15 Training avoidance** - _no specific blocker is recorded yet_
- **CG-23-16 Challenge avoidance** - _no specific blocker is recorded yet_
- **CG-23-17 Difficulty tolerance** - _no specific blocker is recorded yet_
- **CG-23-18 Real-game skill transfer** - _no specific blocker is recorded yet_
- **CG-23-19 Training-to-rating relationship** - _no specific blocker is recorded yet_
- **CG-23-20 Coaching recommendation effectiveness** - _no specific blocker is recorded yet_


### unproven (10 rows)

**Code exists and has never been validated.** These need a measurement, not an algorithm - that work is mine.

- **CG-08-20 Zwischenzug / in-between move** - _no specific blocker is recorded yet_
- **CG-10-07 Opening trap vulnerability** - _no specific blocker is recorded yet_
- **CG-10-09 Development delay** - _no specific blocker is recorded yet_
- **CG-10-13 Castling delay** - _no specific blocker is recorded yet_
- **CG-10-15 Center neglect** - _no specific blocker is recorded yet_
- **CG-14-24 Wrong-colored bishop and rook pawn** - _no specific blocker is recorded yet_
- **CG-14-34 Rook and pawn versus rook** - _no specific blocker is recorded yet_
- **CG-14-40 Winning endgame conversion** - _no specific blocker is recorded yet_
- **CG-23-01 Puzzle accuracy** - _no specific blocker is recorded yet_
- **CG-23-02 First-attempt accuracy** - _no specific blocker is recorded yet_


### data (3 rows)

**Blocked on a data gap specific to the row.**

- **CG-06-14 Draw acceptance tendency** - needs draw offers, which we do not capture: 0 of 300 sampled PGNs mention one (prod, 2026-12-01). The import would have to record them before this row can exist.
- **CG-21-20 Tournament performance** - needs a tournament flag, which 0% of 26,476 games carry (prod, 2026-12-01). An import change, not an algorithm.
- **CG-21-21 Casual versus rated** - needs a rated/casual flag, which 0% of 26,476 games carry (prod, 2026-12-01). An import change, not an algorithm.


---

