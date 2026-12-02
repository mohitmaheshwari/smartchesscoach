# Waived detector rows: what is needed to build them

**Who this is written for:** a chess-literate engineer or model with **no
access to this codebase, its database, or its engine**. Everything needed
to answer is in this document.

**What this is.** ChessGuru keeps a canonical catalogue of **523
detectors** - the full list of things a coach can notice about how
someone plays. **215 are built and registered. 308 are waived**, meaning
the row is recorded, it is not deleted, and nothing currently answers it.

This document asks for help with **182 of those 308**. The
other 126 are blocked on data, infrastructure or product surfaces
that no amount of algorithm design can supply; they are listed in Part 4
so it is clear they were not forgotten.

---

## Part 0 - The ask, precisely

Two different kinds of help, and they must not be mixed.

**Group A, 114 rows: write the algorithm.** These are provable from
a chess position plus the move played. No judgement call is open - the
catalogue already says what fires and what must not. What is missing is
the code. For each row: the decision procedure in plain steps, the exact
condition that makes it fire, and the condition that keeps it silent.

**Group B, 68 rows: write the operational definition.** These
describe something real about a player - judgement, calculation,
planning, self-awareness - but no observable has been named yet. "He
changes plan too often" is a true description and not a measurement. For
each row: what observable sequence of moves or evaluations counts as
this, what denominator it should be a rate over, and what would make the
reading wrong.

**For both groups the answer must be falsifiable.** A plausible
definition that cannot be checked is worse than none, because it ships
and nobody notices. This programme has already measured four different
readings of "trapped piece" against independent labels; three were
plausible and failed their controls. So every answer ends with: *how
would you tell if this is wrong?*

---

## Part 1 - What you are writing against

### The interface

A detector is one function. It receives a context and returns either
`None` (did not fire) or a dict describing what it saw.

```python
@dataclass
class MoveContext:
    board:       chess.Board   # python-chess, the position BEFORE the move
    move:        chess.Move    # the move actually played
    row:         dict          # the stored analysis row
    user_rating: int | None
    phase:       str           # "opening" | "middlegame" | "endgame"
    engine:      object | None # an open Stockfish, or None
    tb:          object | None # an open Syzygy tablebase, or None
    prev_move:   chess.Move | None   # the opponent's immediately prior move

    # computed on first use and shared between detectors:
    cp_loss      -> float          # what the played move lost, in centipawns
    eval_before  -> float | None   # evaluation before the move, PLAYER-relative
    legal_moves  -> list[chess.Move]
    after_board  -> chess.Board    # the position the played move produced
    stored_line  -> list[str]      # the engine's best line, already computed
    multipv      -> list[float]    # scores of the top engine moves, best first
    tablebase    -> dict | None    # exact result, five men or fewer
```

A detector declares what it needs (`needs={"after_board", "multipv"}`)
and is skipped with a recorded reason when that is unavailable - so
asking for the engine is allowed, but it costs coverage.

Three scopes exist. **move** runs on one decision. **player** runs over
everything one person has played. **composite** reads which other
detectors fired. (A `game` scope exists in the type and has no runner -
do not propose one.)

### Two things that have caused real bugs here

1. **Evaluations carry two different sign conventions.** The stored
   analysis rows are WHITE-relative. The player-level objects are
   PLAYER-relative. Crossing them double-flips every black game. State
   which one a definition assumes.
2. **Opponent moves have no engine truth.** Only the player's own
   decisions were analysed. A definition that needs to know how good the
   opponent's move was cannot be computed, and should say so rather than
   assume it.

### What already exists - do not write these again

115 geometry and fact functions are already in the repo. If a row
is served by one of them, say so instead of writing a new algorithm:
three rows turned out this week to be pointed at the weaker of two
existing implementations, and re-pointing is far cheaper than new code.

- `services/board_facts.py` - `capture_gain`, `centre_control`, `hanging_men`, `is_special_move`, `king_zone`, `opens_line_to_king`, `square_is_losing`, `threat_against`, `winning_capture`, `zone_pressure`
- `services/board_geometry_service.py` - `catalog`, `feature_enabled`, `focus_instruction`, `geometry_moments_for_move`, `get_module`, `grade_item`, `load_content`, `postgame_summary`, `public_session`
- `services/caption_facts_verified.py` - `extract_facts_verified`, `verify_facts`
- `services/geometry_plans.py` - `find_plans`
- `services/line_motif_geometry.py` - `blockers_between`, `is_slider`, `line_payoff_cp`, `same_piece`, `slider_travels`, `squares_between`, `walk_line`
- `services/pawn_structure_facts.py` - `backward_pawns`, `centre_state`, `consequence`, `discretion`, `doubled_pawns`, `forward`, `hanging_pawn_pair`, `has_attacking_material`, `isolated_pawns`, `king_shield`, `never_guardable`, `open_file_for`, `passed_pawns`, `pawn_chains`, `pawn_files`, `pawn_islands`, `pawn_tension`, `relative_rank`, `wing_counts`
- `services/position_facts.py` - `classify_move`, `extract_facts`
- `services/shape_detectors.py` - `detect_all_shapes`, `detect_back_rank_trap`, `detect_bishop_fork`, `detect_clearance_for_attack`, `detect_clearance_then_check`, `detect_double_attack_line`, `detect_force_the_king`, `detect_free_pawn`, `detect_free_piece`, `detect_h7_attack`, `detect_hidden_attack`, `detect_in_between_move`, `detect_king_pawn_lifted`, `detect_knight_fork`, `detect_knight_mate`, `detect_long_diagonal_bishop`, `detect_no_safe_square`, `detect_open_long_line`, `detect_pawn_fork`, `detect_pawn_hole_fianchetto`, `detect_pin`, `detect_queen_fork`, `detect_queen_knight_mate`, `detect_remove_the_guard`, `detect_rook_fork`, `detect_skewer`, `detect_strong_knight_square`, `detect_tired_defender`, `detect_weak_squares`, `simulate_active_defense`, `simulate_attack_with_tempo`, `simulate_capture_removes_attacker`, `simulate_clearance_for_attack`, `simulate_clearance_then_check`, `simulate_defensive_pawn_push`, `simulate_discovered_attack_vacating_check`, `simulate_endgame_loose_pawn_grab`, `simulate_knight_on_rim_in_opening`, `simulate_knight_outpost`, `simulate_pawn_kicks_piece`, `simulate_queen_fork_with_check`, `simulate_same_piece_better_square`, `simulate_stop_opponent_pawn_advance`, `simulate_un_developing`, `verify_with_engine_data`
- `services/tactic_event_facts.py` - `actionable_targets`, `aligned_battery`, `attacks_from`, `became_winnable`, `can_leave_the_ray`, `cannot_move_without_loss`, `checking_squares`, `constrained_on_lines`, `doomed_before_move`, `interposed_between`, `is_actionable`, `judge`, `newly_attacked`, `outgunned`, `pressure_on`, `promotion_choices`, `revealed_checkers`, `supported_through`, `trapped_after_move`, `xray_through`

### The bar an answer has to clear

A detector may run in shadow as soon as it is written. It may **speak to
a user** only once it is measured against an **independent label set** -
4.4 million Lichess puzzles carrying human-assigned theme labels - with:

- **recall >= 0.95** on **n >= 200** labelled positions, and
- **a measured false-positive rate** on a negative control: positions
  that look similar and are NOT labelled with this theme.

The control is the part that is not optional. 400 out of 400 on the
positive set means nothing on its own. If a row maps to a Lichess theme
name, say which. If nothing outside labels it, say that too - the row
then needs a different kind of evidence, and that needs to be known up
front rather than discovered after it is built.

Also: **a null result needs its power.** "It never fired" is not a
finding unless the smallest effect the test could have detected is
stated beside it.

---


## Part 3 - Group B: 68 rows that need an operational definition

> **This file is Group B only.** Group A (the 114 rows needing an
> algorithm) is in a separate file.

These are not missing code. They are missing a decision about what in
the record counts as the thing. The useful answer names an observable, a
denominator, and a way to be wrong.

Where a blocker is recorded below, it is the specific primitive that is
missing - those rows need either a definition that avoids it, or an
argument for why it has to be built.


## B - Risk-taking and playing personality

### CG-06-03 - Risk appetite

**Fires when:** Repeated preference for sound but practically volatile positions over comparable sound stable alternatives.

**Must not fire on:** Forced complications, blunders, or equating an engine evaluation swing with the player's willingness to risk.

### CG-06-04 - Risk aversion

**Fires when:** Repeated choice of sound lower-volatility options when comparable sound complications exist; weakness only if it incurs meaningful cost.

**Must not fire on:** Sound simplification when ahead, forced defense or absence of viable complex alternatives.

### CG-06-09 - Queen dependency

**Fires when:** Comparable queenless positions show a sustained skill deficit beyond normal phase, difficulty and material effects.

**Must not fire on:** Queen trades only in lost positions, sparse queenless games or conflating all endgames with queenless play.

### CG-06-16 - Style adaptability

**Fires when:** Demonstrates sound changes of approach when position requirements change, across real opportunities to choose.

**Must not fire on:** Random variation in style, forced moves, or continuing a plan that remains appropriate.


## B - Calculation

### CG-15-01 - One-move calculation

**Fires when:** Correctly identifies immediate legal consequences in a controlled task or an eligible simple game decision.

**Must not fire on:** Forced move as proof of calculation, immediate attack that is harmless or unsupported claim of mental process.

### CG-15-02 - Two-move calculation

**Fires when:** Correctly resolves a short sequence requiring the player's next decision beyond opponent reply in an assessment or relevant tactic.

**Must not fire on:** Only immediate consequence, forced cleanup or opponent cooperation required.

### CG-15-03 - Deep calculation

**Fires when:** Successfully solves a verified longer branching sequence whose decisive consequence requires that depth.

**Must not fire on:** Lengthy forced recaptures, engine PV length alone, or correct move that may have been guessed.

### CG-15-04 - Calculation accuracy

**Fires when:** In an explicit line submission, stated legal sequence and consequences withstand relevant opposition.

**Must not fire on:** Inferring exact calculated variation from played move or penalizing equally valid alternatives.

### CG-15-05 - Calculation consistency

**Fires when:** Across independent choices in a combination or submitted line, maintains correct tactical reasoning and outcomes.

**Must not fire on:** Counting forced moves as evidence or treating opponent deviation as player's calculation error.

### CG-15-06 - Opponent best-response awareness

**Fires when:** Identifies relevant strong reply in assessment, or chooses a move robust to that reply in game.

**Must not fire on:** A correct move alone proves internal awareness; refutation outside declared difficulty or alternative sound reply.

### CG-15-07 - Defensive resource oversight

**Fires when:** Chosen line fails to a specific available meaningful defensive resource that a viable alternative avoids.

**Must not fire on:** Imaginary defense, already unavoidable failure, or opponent chooses an inferior response without changing original soundness.

### CG-15-08 - Candidate move omission

**Fires when:** In explicit candidate-generation exercise, omits a materially relevant viable candidate despite task asking for it.

**Must not fire on:** Inferring candidates not considered from PGN, or omitting an equivalent redundant option.

### CG-15-09 - Forcing-line calculation

**Fires when:** Accurately handles consequential checks, captures and threats through relevant defenses in test or game proxy.

**Must not fire on:** Blindly selecting forcing moves, long but forced sequence or refuted tactic.

### CG-15-10 - Non-forcing-line calculation

**Fires when:** Recognizes a necessary quiet continuation and its concrete consequences in a relevant calculation task.

**Must not fire on:** A routine quiet move, an equivalent forcing line, or a move supported only by static preference.

### CG-15-11 - Variation branching

**Fires when:** Correctly accounts for multiple independently meaningful opponent replies in explicit analysis task.

**Must not fire on:** Only one forced line, listing irrelevant legal moves or inferring branches from chosen game move.

### CG-15-12 - Visualization

**Fires when:** Accurately reconstructs piece locations or legal consequences after a hidden-board or line-following task.

**Must not fire on:** PGN accuracy alone, UI showing final board or task error unrelated to visualization.

### CG-15-13 - Calculation horizon

**Fires when:** Submitted calculation stops before a consequential reply changes its stated outcome, or game proxy shows repeat missed deep refutations at tested depth.

**Must not fire on:** A long engine line with no decisive change, unobserved thought, or adequate evaluation before line end.

### CG-15-14 - Wishful-thinking pattern

**Fires when:** Repeated choices work only if opponent makes an identifiable inferior reply, while robust alternatives exist.

**Must not fire on:** Practical risk in lost position, sound trap with viable fallback, or claims about intended reply without assessment.

### CG-15-15 - Move-order calculation

**Fires when:** Finds correct ordering of otherwise plausible moves where changing order yields materially different consequences.

**Must not fire on:** Transpositions with equivalent outcome, forced order with no independent choice or cosmetic sequence change.

### CG-15-16 - Intermediate-move awareness

**Fires when:** Recognizes a consequential unexpected move within a forcing sequence that changes expected outcome.

**Must not fire on:** Ordinary recapture, any intermediate check with no effect or equivalent line.

### CG-15-17 - Final-position evaluation

**Fires when:** In explicit calculation task, correctly evaluates the position reached at the end, including relevant threats and compensation.

**Must not fire on:** Correct line but no evaluation response, engine numerical match demanded unnecessarily or unresolved position.


## B - Judgment

### CG-16-01 - Best-move selection

**Fires when:** Chooses a move within declared equivalence of strongest verified options at an eligible decision.

**Must not fire on:** Single exact engine top move required despite equivalent alternatives, forced move as skill evidence or unstable analysis.

### CG-16-02 - Good-move selection

**Fires when:** Chooses any sound continuation preserving practical and objective prospects within meaningful tolerance.

**Must not fire on:** Only engine rank, cosmetic centipawn gap or opponent's later error rescuing an unsound choice.

### CG-16-03 - Only-move recognition

**Fires when:** Finds a unique move preserving relevant outcome when other legal meaningful choices materially worsen it.

**Must not fire on:** Only legal move, several equivalent moves, or tiny evaluation differences falsely implying uniqueness.

### CG-16-04 - Critical-decision recognition

**Fires when:** In assessment identifies a genuine high-impact decision, or game behavior allocates appropriate care and finds sound answer at such moment.

**Must not fire on:** Engine evaluation alone, forced moves, or claiming recognition solely from outcome.

### CG-16-05 - Practical decision-making

**Fires when:** Selects sound continuation with manageable concrete demands for player/context when viable alternatives exist.

**Must not fire on:** Simpler always better, inferior play justified merely as practical, or unvalidated human difficulty claim.

### CG-16-06 - Unnecessary complexity

**Fires when:** Chooses avoidably harder volatile line with no meaningful objective or practical gain and a reliable alternative exists.

**Must not fire on:** Necessary complication, sound equal style preference without cost, or longer engine PV alone.

### CG-16-07 - Unnecessary passivity

**Fires when:** Concedes meaningful activity or pressure despite sound active alternative and no compensating benefit.

**Must not fire on:** Necessary defense, sound prophylaxis, equivalent quiet play or superficial lack of aggression.

### CG-16-08 - Position evaluation

**Fires when:** In explicit assessment, correctly identifies relative prospects and relevant reasons under actual position.

**Must not fire on:** Inferring evaluation from one game move, demanding exact centipawns, or unclear reference judgment.

### CG-16-09 - Material evaluation

**Fires when:** Correctly judges material balance and its relevance to the actual position in assessment or consequential exchange.

**Must not fire on:** Raw point count overriding mate, promotion or compensation; forced trade as proof.

### CG-16-10 - Compensation evaluation

**Fires when:** Correctly identifies whether activity, structure, initiative or tactics justify material investment in a tested decision.

**Must not fire on:** Material deficit alone, speculative compensation without support or outcome based on opponent mistake.

### CG-16-11 - Imbalance evaluation

**Fires when:** Correctly assesses competing material, activity, space or king-safety factors and their practical relevance.

**Must not fire on:** Listing imbalances without judgment, generic material count or a single move proving awareness.

### CG-16-12 - Exchange judgment

**Fires when:** Chooses/avoids exchange based on meaningful resulting material, structure, activity or ending outcome.

**Must not fire on:** Nominal equal-value trade alone, forced recapture or equivalent options.

### CG-16-13 - Long-term judgment

**Fires when:** Selects a sound decision whose lasting strategic consequences are demonstrably favorable compared with alternatives.

**Must not fire on:** Unverifiable future intentions, short-term engine preference or tactical payoff alone.

### CG-16-14 - Short-term temptation

**Fires when:** Takes immediate apparent benefit at identifiable larger future cost when a sound alternative exists.

**Must not fire on:** Sound tactical gain, necessary practical risk or unrelated later mistake.

### CG-16-15 - Risk-reward judgment

**Fires when:** Chooses risk proportional to real position needs and available sound alternatives, or needlessly takes/avoids costly risk.

**Must not fire on:** Treating all sacrifices as risky, forcing complications in lost position as errors or equating variance with bad judgment.

### CG-16-16 - Threat prioritization

**Fires when:** When multiple threats matter, resolves the most consequential or finds a move addressing both without worse concession.

**Must not fire on:** Harmless threat, no viable answer or sound counterattack that overrides urgency.

### CG-16-17 - Defensive urgency

**Fires when:** Distinguishes immediate actionable danger from slower concerns in a tested decision; acts in time when possible.

**Must not fire on:** Every check urgent beyond legal response, generic prophylaxis or unavoidable danger.

### CG-16-18 - Winning-position judgment

**Fires when:** Chooses reliable sound conversion in a demonstrated winning position, or avoidably jeopardizes win.

**Must not fire on:** Equivalent winning line, unclear advantage or mere slow conversion.

### CG-16-19 - Losing-position judgment

**Fires when:** In genuinely inferior position, chooses soundest available resistance or creates credible practical chances.

**Must not fire on:** Forced loss with no choices, speculative bad move worsening defensible position or opponent gifts alone.

### CG-16-20 - Equal-position judgment

**Fires when:** Maintains balanced prospects or sound practical chances when a meaningful choice exists.

**Must not fire on:** Tiny fluctuations, accepting sound imbalance or position not demonstrably balanced.


## B - Planning and adaptability

### CG-17-01 - Strategic plan formation

**Fires when:** In explicit assessment identifies a coherent viable objective and means to pursue it in the given structure.

**Must not fire on:** Generic advice, vague intent, or assuming a plan from single move.

### CG-17-02 - Plan consistency

**Fires when:** A sequence of independent sound moves advances the same identifiable useful objective while it remains viable.

**Must not fire on:** Forced sequence, repetition without progress or rigidly pursuing outdated objective.

### CG-17-03 - Plan execution

**Fires when:** A coherent plan reaches its meaningful strategic objective through sound choices, or fails through a preventable omission.

**Must not fire on:** Opponent gift alone, tactical change invalidating plan or unattested private intention.

### CG-17-04 - Plan adjustment

**Fires when:** Changes approach soundly in response to a relevant new threat, structure or opportunity.

**Must not fire on:** Random change, unnecessary abandonment or forced move with no choice.

### CG-17-05 - Plan rigidity

**Fires when:** Continues a previously viable but now inferior objective after observable circumstances change, despite sound adjustment.

**Must not fire on:** Continuing a valid plan, forced continuation or unsupported attribution of intention.

### CG-17-06 - Weakness identification

**Fires when:** Identifies an actual exploitable structural, square or piece weakness in a task or chooses a move targeting it effectively.

**Must not fire on:** Any isolated pawn or undefended square regardless of exploitability; PGN cannot prove explicit recognition.

### CG-17-07 - Weakness targeting

**Fires when:** Directs relevant resources toward an existing exploitable weakness and creates meaningful pressure.

**Must not fire on:** Attacking well-defended harmless target, irrelevant maneuver or more urgent threat ignored.

### CG-17-08 - Two-weakness principle

**Fires when:** Creates or exploits a second distinct target that stretches defense when first target alone is insufficient.

**Must not fire on:** Two weaknesses merely present, second target irrelevant, or first already yields forced win.

### CG-17-09 - Improving-move recognition

**Fires when:** Finds a sound quiet improvement in activity, structure or prophylaxis when no urgent tactic dictates play.

**Must not fire on:** Any quiet move, equivalent forcing solution or insignificant engine preference.

### CG-17-11 - Attack-to-defense switching

**Fires when:** When real opponent danger supersedes attack, changes priorities soundly to prevent loss.

**Must not fire on:** Abandoning sound attack that resolves danger, forced reply only or harmless threats.

### CG-17-12 - Defense-to-attack switching

**Fires when:** After pressure eases or a credible counterattack becomes available, adopts sound active play when it improves chances.

**Must not fire on:** Unsound premature counterattack, necessary continued defense or mere check.

### CG-17-13 - Structural adaptability

**Fires when:** Changes piece placement or plan appropriately after a material pawn-structure change.

**Must not fire on:** Any pawn move, unchanged strategic needs or forced response.

### CG-17-14 - Material adaptability

**Fires when:** Adapts play to changed material composition, including new piece roles or endgame plans when consequential.

**Must not fire on:** Routine recapture, irrelevant exchange or strategy unchanged for good reason.

### CG-17-15 - Unfamiliar-position adaptability

**Fires when:** Maintains sound independent decision quality in demonstrably unfamiliar positions relative to comparable familiar ones.

**Must not fire on:** Unknown repertoire labeled unfamiliar, forced moves or differences in position difficulty.


## B - Self-awareness and metacognition

### CG-24-01 - Self-evaluation accuracy

**Fires when:** Player's explicit performance assessment aligns or conflicts with verified relevant game evidence.

**Must not fire on:** Inferring self-assessment from game result or penalizing reasonable qualitative uncertainty.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-02 - Confidence calibration

**Fires when:** Explicit confidence judgments track actual correctness over sufficiently many independent tested decisions.

**Must not fire on:** Clock speed as confidence, one response or unrecorded confidence.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-03 - Strength awareness

**Fires when:** Player explicitly identifies strengths that are supported by reliable skill evidence.

**Must not fire on:** Guessing player belief, unsupported strength benchmark or vague self-description.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-04 - Weakness awareness

**Fires when:** Player explicitly identifies recurring weaknesses supported by eligible evidence.

**Must not fire on:** A single loss, self-criticism alone or unvalidated detector treated as ground truth.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-05 - Mistake explanation

**Fires when:** Player explains the causal chess mechanism of a verified error and why alternative works in a task.

**Must not fire on:** Repeating engine evaluation or generic advice, alternative valid explanation rejected, or no explanation elicited.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-06 - Opponent-intention understanding

**Fires when:** Player identifies credible opponent plan/threat supported by position in assessment, distinguishing possibilities from certainty.

**Must not fire on:** Assuming actual opponent thoughts, guessing from PGN or unsupported speculative plan.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-07 - Candidate-move awareness

**Fires when:** Player lists or identifies relevant viable alternatives in explicit candidate exercise.

**Must not fire on:** PGN alone, requiring exhaustive legal list or omitting redundant equivalent move.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-08 - Calculation self-awareness

**Fires when:** Player explicitly recognizes uncertainty or limits of calculation and calibrates them to tested results.

**Must not fire on:** Long thinking, incorrect move or self-reported uncertainty alone without comparison.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-09 - Lesson comprehension

**Fires when:** Correctly explains or applies a lesson's core concept in an independent check.

**Must not fire on:** Watching lesson, clicking completion, verbatim copying or assisted response treated as mastery.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-10 - Concept application

**Fires when:** Uses learned principle correctly in a novel eligible position where it matters.

**Must not fire on:** Exact memorized task, rigid principle despite tactical exception or incidental move.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-11 - Independent correction

**Fires when:** After being shown a verified mistake but not solution, independently finds sound correction and preferably explains it.

**Must not fire on:** Solution already revealed, hint-assisted correction scored independent, or equivalent valid correction rejected.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-12 - Post-game reflection quality

**Fires when:** Identifies relevant causal turning points, alternatives and actionable lesson consistent with actual game evidence.

**Must not fire on:** Length of reflection, self-blame, repeating result or irrelevant engine numbers.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.

### CG-24-13 - Perceived-versus-actual weakness

**Fires when:** Explicit stated weakness meaningfully diverges from a reliable opportunity-adjusted skill profile or impact analysis.

**Must not fire on:** No self-report, insufficient skill evidence, subjective goals dismissed or arbitrary score differences.

**Blocked on:** needs the player to report something -- his own assessment, his candidate moves, his line. No simulated game can supply it. This is the tap-first thinking surface you ruled should be built, and until it exists these 13 cannot be tested by any actor.


---

## Part 5 - What to send back

Per row, this shape. Short is fine; a precise two-sentence answer beats a
page of prose.

```
CG-xx-yy
  fires when:       <the condition, in terms of the interface in Part 1>
  stays silent on:  <the must-not-fire condition, made concrete>
  needs:            <board only | after_board | multipv | prev_move |
                     tablebase | something not available>
  lichess theme:    <the theme name that would label this, or "none">
  negative control: <which look-alike positions must NOT fire>
  how you'd know it's wrong: <the measurement that would refute it>
```

If a row cannot be answered - the catalogue wording is ambiguous, or the
thing genuinely is not decidable from what Part 1 offers - say that
instead of producing something plausible. A row returned as "not
decidable, because X" is a useful answer and will be recorded as that
row's blocker. A confident algorithm for an undecidable row costs more
than silence, because it will be built and measured before anyone finds
out.
