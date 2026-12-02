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


## Part 2 - Group A: 114 rows that need an algorithm

Each of these is decidable from the board and the move. The catalogue's
own wording is reproduced verbatim below; it is the specification, not a
summary of one.

> **This file is Group A only.** Group B (the 68 rows needing an operational definition) is in a separate file. Answer these in category batches rather than all 114 at once.


## A - Attention and board awareness

### CG-05-01 - Tunnel-vision pattern

**Fires when:** While pursuing a locally identifiable threat or plan, repeatedly misses unrelated salient threats elsewhere despite a viable response.

**Must not fire on:** Any blunder during an attack, forced concessions or unknown attention direction; do not claim gaze or thoughts.

### CG-05-02 - Opponent-threat neglect

**Fires when:** A concrete opponent threat existed before the move, could reasonably be addressed, and the chosen move fails to address it or create sufficient counter-threat.

**Must not fire on:** Harmless attacks, unavoidable threats, sound counterplay, or threats first created after the move.

### CG-05-10 - Last-move awareness

**Fires when:** Fails to address a meaningful new threat or opportunity specifically created by the opponent's immediately preceding move.

**Must not fire on:** Threat already present and unchanged, harmless last move or an unavoidable consequence.

### CG-05-14 - Repeated oversight

**Fires when:** The same concrete overlooked mechanism recurs across independent eligible positions after accounting for shared tactical sequences.

**Must not fire on:** Duplicate tags on one combination, generic repeated losses, or unrelated mistakes with same evaluation loss.


## A - Beginner and fundamental skills

### CG-07-01 - Piece movement knowledge

**Fires when:** In explicit rule tasks, demonstrates or fails to demonstrate legal movement of a named piece under relevant constraints.

**Must not fire on:** Legal PGN moves alone prove mastery; illegal attempts blocked by UI and not recorded; mistakes caused by misunderstanding task.

### CG-07-04 - Check awareness

**Fires when:** Recognizes check and correctly identifies legal resolutions in an assessment or recorded relevant decision.

**Must not fire on:** Legal play enforced by the board alone; failure to find best legal response is not necessarily rule ignorance.

### CG-07-05 - Checkmate recognition

**Fires when:** Identifies a legal forced mate at a tested depth, or fails when a meaningful mate opportunity exists and is lost.

**Must not fire on:** Checks without mate, equivalent mating routes, or a longer sound mate when measuring only recognition rather than speed.

### CG-07-09 - Single-move threat recognition

**Fires when:** Recognizes a concrete threat executable on the opponent's next turn if not addressed, with a sound response available.

**Must not fire on:** Threats needing additional setup, harmless attacks or threats neutralized by stronger counterplay.

### CG-07-10 - Two-move threat recognition

**Fires when:** Recognizes a meaningful threat requiring a two-move attacking continuation through plausible defense, and responds adequately.

**Must not fire on:** One-move threats, speculative lines depending on cooperation, or impossible prevention.

### CG-07-11 - Development understanding

**Fires when:** Recognizes a sound opportunity to activate an undeveloped piece in the opening, or shows repeated avoidable delay.

**Must not fire on:** Forced defense, already useful piece, sound pawn move or tactical exception to opening principles.

### CG-07-15 - Foundational skill readiness

**Fires when:** Multiple independently tested core abilities meet agreed proficiency criteria with enough opportunities to support advancement.

**Must not fire on:** Displayed rating, one successful puzzle, or filling missing foundational tests with guessed scores.


## A - Tactical motifs: each has recognition, execution, prevention and retention outcomes

### CG-08-14 - Deflection

**Fires when:** Forces or induces a defender away from a specific duty, and exploiting that abandoned duty is central to the gain.

**Must not fire on:** A defender merely moving, capture of defender labeled deflection without displacement, or a follow-up unrelated to its duty.

### CG-08-15 - Decoy

**Fires when:** Lures an enemy piece onto a specific unfavorable square where a concrete follow-up becomes possible.

**Must not fire on:** Any forced move or capture without destination-specific consequence, or merely diverting a defender from a duty.

### CG-08-16 - Attraction

**Fires when:** An offered capture, exchange or forcing move draws a target onto a square necessary for the ensuing tactic; decoy is a related label.

**Must not fire on:** Target moving to an arbitrary square, payoff independent of destination or no credible follow-up.

### CG-08-27 - Promotion combination

**Fires when:** A concrete forcing sequence makes promotion or its threat decisive to a material or mating outcome.

**Must not fire on:** An ordinary advancing pawn with no forced tactical payoff, or promotion unrelated to the combination.

### CG-08-28 - Perpetual check

**Fires when:** A repeatable checking mechanism secures a draw against best feasible defense; tactical success includes recognizing or allowing it where consequential.

**Must not fire on:** Several checks without sustainable repetition or draw, checkmate instead, or optional repetition that sacrifices a clear win when labeled successful.

### CG-08-29 - Windmill combination

**Fires when:** Repeated alternating discovered checks and captures exploit a recurring forced king response, yielding material or other decisive benefit.

**Must not fire on:** Single discovered check, a series of checks without the recurring mechanism, or no useful payoff.

### CG-08-31 - Sacrificial combination

**Fires when:** Voluntary material investment enables a concrete forcing sequence with adequate compensation or decisive payoff.

**Must not fire on:** Forced material loss, equal exchange, unsound sacrifice, or payoff only after opponent cooperation.

### CG-08-32 - Counter-tactic

**Fires when:** Responds to a real opponent tactic or threat with a distinct sound tactical resource that neutralizes or outweighs it.

**Must not fire on:** Ordinary defense, irrelevant counterattack, or a tactic played when no consequential opposing threat exists.

### CG-08-34 - Exchange sacrifice

**Fires when:** Voluntarily gives a rook for a minor piece (possibly with additional material) with identifiable compensation or a forcing goal; classify soundness separately.

**Must not fire on:** Forced rook loss, rook traded for equivalent major material, or generic pawn sacrifice.

### CG-08-36 - Mating net

**Fires when:** A coordinated arrangement restricts king escape and creates a concrete forced or compelling mating threat, central to the move sequence.

**Must not fire on:** King exposure alone, ordinary check, speculative attack without credible mate or an unrelated material tactic.

### CG-08-37 - Tactical opportunity recognition

**Fires when:** A meaningful sound tactic is available; player selects a move realizing it or an equivalent tactical solution, or misses it when the gain is forgone.

**Must not fire on:** Tactic only against inferior replies, equivalent non-tactical win treated as miss, or no reasonable chance to identify it under assessment policy.

### CG-08-38 - Tactical false positive

**Fires when:** In assessment the player asserts a tactic that fails, or in games chooses a move whose apparent tactical idea is concretely refuted; label intent uncertain.

**Must not fire on:** Any bad move with no identifiable tactical mechanism, sound practical sacrifice, or a correct line with alternate execution.

### CG-08-39 - Tactical execution failure

**Fires when:** After correctly initiating a combination, a later independent choice unnecessarily loses its available payoff.

**Must not fire on:** Opponent changes position such that original line is no longer valid, forced reply or equivalent continuation.

### CG-08-40 - Tactical depth

**Fires when:** Demonstrated success or failure on tactics whose consequential solution requires the specified number of moves against relevant defenses.

**Must not fire on:** Counting forced cleanup after the decisive point, guessing depth from game moves, or assuming long engine PV means difficult tactic.

### CG-08-41 - Tactical defense

**Fires when:** A real preventable tactical threat exists and player neutralizes it or chooses sufficient counterplay; miss if avoidably permits payoff.

**Must not fire on:** Harmless pattern, unavoidable tactic or better counterattack labeled failure.

### CG-08-42 - Hidden tactic recognition

**Fires when:** Recognizes a sound non-obvious tactic whose decisive mechanism is not an immediate routine capture/check, under a defined difficulty standard.

**Must not fire on:** Every long tactic, obvious forced mate, or unsupported claim that a pattern was hidden to the player.

### CG-08-43 - Multiple-threat handling

**Fires when:** Addresses two or more independently meaningful threats through a sound response or necessary prioritization.

**Must not fire on:** One threat expressed multiple ways, harmless attacks or position where no adequate response exists.

### CG-08-44 - Tactical anticipation

**Fires when:** A sound move prevents a specific plausible future tactical threat that would otherwise be available, without unnecessary cost.

**Must not fire on:** Generic prophylaxis, imagined threat against cooperative moves, or claiming player intent from preventative outcome alone.


## A - Checkmate patterns

### CG-09-03 - Mate in three

**Fires when:** Shortest forced mate requires exactly three moves by the mating side; chosen continuation preserves the required mate for execution credit.

**Must not fire on:** Shorter mate, unforced line, or confusing three plies with three moves.

### CG-09-04 - Mate in four or more

**Fires when:** A verified forced mate of at least four moves exists under best defense; distinguish finding it from merely retaining a win.

**Must not fire on:** Speculative attack, uncertain mate evaluation, shorter mate or a sound win labeled a major error solely for missing a deep mate.

### CG-09-15 - Damiano's mate

**Fires when:** Queen delivers a close-range mate supported by an advanced friendly pawn on the adjacent file, typically against a confined edge king.

**Must not fire on:** Any queen-pawn attack, pawn not supporting the mating square, or missing mating confinement.

### CG-09-16 - Legal's mate

**Fires when:** The characteristic opening combination exposes or offers the queen while minor pieces deliver forced mate, typically bishops/knights against an uncastled king.

**Must not fire on:** Any queen sacrifice followed by mate or an opening trap where queen capture is not central to the mating mechanism.

### CG-09-20 - Rook and bishop mate

**Fires when:** Rook and bishop jointly deliver or constrain the final mate with both playing necessary roles.

**Must not fire on:** Bishop elsewhere without essential control, or ordinary rook mate.

### CG-09-26 - Scholar's mate defense

**Fires when:** Prevents or answers the recognizable early queen-bishop attack on f7/f2 before a feasible quick mate occurs, without needless concession.

**Must not fire on:** Any f-pawn defense, nonexistent threat, or merely surviving because opponent misses mate.

### CG-09-31 - Failure to convert overwhelming material

**Fires when:** A clearly winning material/position advantage with realistic mating resources is lost, drawn or squandered by avoidable play.

**Must not fire on:** Timeout or disconnect reported as board failure, forced theoretical draw, material count without genuine winning prospects.


## A - Openings

### CG-10-01 - Opening repertoire strength

**Fires when:** Records quality and outcomes from meaningful samples in a recognizable opening family, adjusted for context.

**Must not fire on:** Raw win rate alone, tiny samples, transpositions counted twice or losses decided far later attributed to opening.

### CG-10-02 - Opening repertoire coverage

**Fires when:** A common relevant opponent response leads to a position the player has demonstrably prepared or handled competently; gap if repeated relevant responses lack such evidence.

**Must not fire on:** Rare irrelevant lines, unknown prep, or assuming every unplayed response is a knowledge gap.

### CG-10-03 - Opening depth

**Fires when:** Player demonstrably sustains competent play through known repertoire positions to a meaningful branching point.

**Must not fire on:** Number of book moves alone, forced moves, transpositions mistaken for unfamiliarity or memorization claimed without evidence.

### CG-10-04 - Opening recall failure

**Fires when:** In a previously studied or demonstrated repertoire position, fails to reproduce or identify an intended sound line when asked, or repeatedly makes a known inferior deviation.

**Must not fire on:** Unstudied position, sound alternative, deliberate repertoire change or claim of forgetting based only on PGN.

### CG-10-05 - Opening understanding

**Fires when:** Can explain or execute typical plans in representative positions, including plausible deviations.

**Must not fire on:** Memorized moves alone, unrelated strategic success, or one unusual variation not representative of the opening.

### CG-10-06 - Opening deviation handling

**Fires when:** At a verified departure from familiar theory/repertoire, makes sound or avoidably inferior independent choices in the following position.

**Must not fire on:** An unfamiliar move order reaching known position, forced continuation or unknown personal repertoire treated as known.

### CG-10-08 - Opening trap recognition

**Fires when:** Identifies and exploits an actual unsound opening move through its concrete trapping/refutation mechanism.

**Must not fire on:** Playing a memorized line against sound defense, unrelated tactic, or trap attempt that is itself unsound.

### CG-10-10 - Repeated-piece movement

**Fires when:** Moves an already developed piece again during opening at avoidable cost while useful development is available.

**Must not fire on:** Forced retreat, gain of tempo, sound tactical maneuver or planned redeployment.

### CG-10-11 - Premature queen development

**Fires when:** Queen enters play early and becomes exposed to avoidable tempo loss or tactical vulnerability that a sound alternative avoids.

**Must not fire on:** Sound theoretical queen move, useful check or queen move that cannot be exploited.

### CG-10-12 - Excessive pawn moves

**Fires when:** Unnecessary opening pawn moves repeatedly delay essential development or create meaningful weakness.

**Must not fire on:** Required pawn moves, sound center occupation, fianchetto setup or thematic breaks.

### CG-10-14 - Inappropriate castling

**Fires when:** Castling makes king materially more vulnerable or loses a necessary tempo compared with safe alternatives.

**Must not fire on:** Castling into an attack that can be adequately defended, inevitable danger or mere opposite-side castling.

### CG-10-16 - Opening time waste

**Fires when:** Repeated disproportionate time use in demonstrated familiar or straightforward opening decisions with meaningful later clock cost.

**Must not fire on:** Unfamiliar deviations, complex theory, deliberate verification or missing clocks.

### CG-10-17 - Opening-to-middlegame transition

**Fires when:** At the end of familiar opening play, finds or misses sound independent moves establishing a workable middlegame plan.

**Must not fire on:** Forced continuation, vague phase boundary, or attributing a later unrelated blunder to transition.

### CG-10-18 - Opening advantage preservation

**Fires when:** After a meaningful opening advantage, subsequent independent moves preserve it or unnecessarily squander it within the defined transition window.

**Must not fire on:** Tiny fluctuating edge, forced tactical reversal, or advantage created only in late middlegame.

### CG-10-19 - Opening disadvantage recovery

**Fires when:** Improves a genuine opening disadvantage through sound subsequent play while relevant recovery opportunities exist.

**Must not fire on:** Opponent gifts alone, tiny evaluation variation or position already equal.

### CG-10-20 - White repertoire effectiveness

**Fires when:** Records opening quality and results from White's relevant repertoire positions under comparable context.

**Must not fire on:** Mixing Black games, tiny samples or attributing all game results to opening choice.

### CG-10-21 - Black repertoire effectiveness

**Fires when:** Records opening quality and results for Black by opponent first-move family and defense actually reached.

**Must not fire on:** Mixing White games, ignoring opponent variation, or treating normal first-move disadvantage as weakness.

### CG-10-22 - Transposition recognition

**Fires when:** In an assessment or known repertoire, correctly handles the same relevant position reached through a different move order.

**Must not fire on:** Superficially similar structures with different rights, side to move or tactical details; PGN alone cannot prove recognition.

### CG-10-23 - Repertoire suitability

**Fires when:** Repeated evidence shows a repertoire leads to position types in which player performs well or poorly relative to alternatives, with coverage and learning goals considered.

**Must not fire on:** Small win-rate sample, generic style label or declaring a sound opening unsuitable solely due to rating.

### CG-10-24 - Repeated opening weakness

**Fires when:** Same opening position or functionally equivalent decision produces the same avoidable error across independent games.

**Must not fire on:** Different tactical positions with same ECO, duplicate transpositions in one game or deliberate sound experimentation.


## A - Middlegame positional skills

### CG-11-01 - Piece activity

**Fires when:** Chooses or misses a meaningful improvement in a piece's useful influence, with a sound alternative and no offsetting cost.

**Must not fire on:** Mobility count alone, unsafe activity or passive piece performing essential defense.

### CG-11-02 - Worst-piece improvement

**Fires when:** An identifiable least effective piece can be usefully activated and this improvement matters; player realizes or needlessly misses it.

**Must not fire on:** Activating a piece at tactical cost, forced urgent defense or several equally good plans treated as failures.

### CG-11-03 - Piece coordination

**Fires when:** Moves create or lose concrete cooperation among pieces toward shared threats, defense or strategic objectives.

**Must not fire on:** Pieces merely adjacent/aligned or independent attacks with no meaningful interaction.

### CG-11-04 - Mobility awareness

**Fires when:** Recognizes useful movement options or avoids meaningful self-restriction when it affects position quality.

**Must not fire on:** Raw legal-move count, necessary blockade, or restricted piece with valuable task.

### CG-11-05 - Space advantage utilization

**Fires when:** Uses genuine controlled territory to improve pieces, restrict opponent or prepare a sound breakthrough.

**Must not fire on:** Advanced pawns without stable control, overextension or mere possession of space.

### CG-11-06 - Cramped-position handling

**Fires when:** When genuinely restricted, finds sound freeing exchanges, breaks or maneuvers; miss if a viable freeing resource is needlessly lost.

**Must not fire on:** Unavoidable cramped structure, unsound freeing sacrifice or space disadvantage alone.

### CG-11-09 - Semi-open-file control

**Fires when:** Uses a file without own pawn to pressure enemy pawn or entry squares meaningfully.

**Must not fire on:** File with own pawn blocking, irrelevant rook placement or unsafe occupation.

### CG-11-11 - Bishop-pair utilization

**Fires when:** Retains or uses two bishops when their complementary long-range control is concretely advantageous, often in opening structure.

**Must not fire on:** Simply owning both bishops, unjustified refusal to exchange or blocked bishops without relevant potential.

### CG-11-12 - Good-bishop/bad-bishop awareness

**Fires when:** Recognizes and addresses meaningful restriction by own pawns on bishop's color complex, or exploits a more useful bishop.

**Must not fire on:** Color of pawns alone; active bad bishop outside chain, important defensive bishop or justified exchange.

### CG-11-13 - Knight-versus-bishop judgment

**Fires when:** Chooses a sound trade or placement based on actual structure, mobility and tasks of knight versus bishop.

**Must not fire on:** Generic bishop superiority, material count alone, or equivalent trade.

### CG-11-14 - Strong-piece exchange

**Fires when:** Avoids an unnecessary exchange of an effective piece when keeping it is demonstrably more valuable.

**Must not fire on:** Sound simplification, equal trade with improved structure or no viable alternative.

### CG-11-15 - Weak-piece exchange

**Fires when:** Exchanges an ineffective piece for useful enemy piece or structural benefit when sound opportunity exists.

**Must not fire on:** Trading weak piece at greater cost, losing necessary defender or mere nominal equality.

### CG-11-16 - Prophylaxis

**Fires when:** Prevents a plausible consequential opponent plan at reasonable cost while preserving own chances.

**Must not fire on:** Generic defensive move, imagined threat, or unnecessary passive move against harmless idea.

### CG-11-17 - Overprotection

**Fires when:** Adds useful support to an important strategic point beyond immediate minimum, enabling freedom or stability elsewhere.

**Must not fire on:** Redundant defenders with no benefit, wasted tempo or obligatory defense only.

### CG-11-18 - Initiative preservation

**Fires when:** Maintains actionable forcing pressure or ability to dictate play when it offers meaningful benefit.

**Must not fire on:** Repeated checks without threat, attack no longer sound or correct transition to consolidation.

### CG-11-19 - Positional sacrifice

**Fires when:** Voluntary material investment obtains credible durable non-material compensation (activity, structure, king exposure, restriction).

**Must not fire on:** Forced loss, immediate forcing material regain alone, or speculative compensation without adequate evidence.

### CG-11-20 - Restriction

**Fires when:** Meaningfully limits useful enemy piece activity or freeing plans by a sound move.

**Must not fire on:** Legal-move count reduction alone, harmless containment or self-restriction of greater cost.

### CG-11-21 - Blockade

**Fires when:** Establishes stable effective restraint on a passed pawn or structural advance, often directly in front.

**Must not fire on:** Any piece before a pawn, easily removed blocker or pawn already harmless.

### CG-11-22 - Color-complex exploitation

**Fires when:** Uses a cluster of meaningful weak squares of one color with appropriate pieces to create lasting pressure or entry.

**Must not fire on:** Single irrelevant square, bishop of matching color alone or squares adequately defensible.

### CG-11-23 - Centralization

**Fires when:** Moves piece toward effective central influence when it improves practical activity and safety.

**Must not fire on:** Center coordinates alone, unsafe central square or justified flank assignment.

### CG-11-24 - Strategic simplification

**Fires when:** Trades into a demonstrably favorable, more manageable position preserving important advantages.

**Must not fire on:** Trading automatically, giving up key advantage, forced exchange or reduction of material without strategic benefit.

### CG-11-25 - Positional deterioration

**Fires when:** A sequence of independently avoidable strategic concessions cumulatively worsens position without one tactical cause explaining it.

**Must not fire on:** One blunder and forced aftermath, noise in evaluation, or necessary concessions in a lost position.


## A - Attack and defense

### CG-13-01 - Attack preparation

**Fires when:** Improves necessary piece support, lines or king-target access before a sound attack becomes available.

**Must not fire on:** Generic development unrelated to attack, delay missing urgent tactic or decorative piece moves.

### CG-13-02 - Attack timing

**Fires when:** Starts or continues attack at a moment when its concrete threats work and delay/haste matters.

**Must not fire on:** Attack merely present, forced check, or judging solely by final game result.

### CG-13-03 - Attacking-piece coordination

**Fires when:** Multiple pieces contribute essential complementary threats, control or support in a sound attack.

**Must not fire on:** Pieces near king without actionable cooperation or a solo tactic.

### CG-13-04 - King exposure exploitation

**Fires when:** Uses genuine weakness in enemy king safety through a sound concrete attack or material/mating gain.

**Must not fire on:** Exposed-looking king that is safe, irrelevant check or unsound sacrifice.

### CG-13-08 - Attack continuation

**Fires when:** After establishing a viable attack, selects a move preserving its meaningful threat or payoff.

**Must not fire on:** Switching to a stronger conversion, attack already neutralized or forced response.

### CG-13-09 - Switching attack wings

**Fires when:** Transfers pressure to opposite wing when new weakness or defensive concentration makes it beneficial.

**Must not fire on:** Random change of target, abandoning decisive attack or forced relocation.

### CG-13-10 - Initiative maintenance

**Fires when:** Keeps concrete pressure or tempo advantage through sound moves when beneficial.

**Must not fire on:** Harmless checks, unnecessary aggression or correct decision to consolidate.

### CG-13-11 - Attacking with insufficient pieces

**Fires when:** Launches a refutable attack because necessary supporting resources are unavailable and sound preparation exists.

**Must not fire on:** Sound attack by few pieces, tactical mating combination or mere low attacker count.

### CG-13-12 - Overextension

**Fires when:** Pushes pieces/pawns beyond sustainable support, creating exploitable weaknesses or counterplay avoidably.

**Must not fire on:** Sound space gain, justified sacrifice or mere advanced piece position.

### CG-13-13 - Missed breakthrough

**Fires when:** A concrete sound way to penetrate a defensive structure or open decisive lines is available but needlessly forgone.

**Must not fire on:** Speculative break, equivalent winning route or a line relying on opponent error.

### CG-13-14 - Attack-to-endgame transition

**Fires when:** Uses attack to enter a favorable endgame when that secures advantage, or misses such conversion opportunity.

**Must not fire on:** Forced trade, lost attack with no favorable option or choosing another reliable win.

### CG-13-15 - Failed mating attack

**Fires when:** Commits to an identifiable mating attack that is refuted or needlessly loses its payoff through a player choice.

**Must not fire on:** Sound attack converted to material, speculative pressure never claiming mate or opponent strong defense to an objectively sound move.

### CG-13-17 - Defensive move recognition

**Fires when:** Finds a meaningful legal defense that prevents a concrete loss or reduces unavoidable harm.

**Must not fire on:** Any passive move, forced only legal move as diagnostic mastery or defense against nonexistent threat.

### CG-13-18 - Defensive resource recognition

**Fires when:** Finds an active or non-obvious defensive mechanism that preserves chances in a genuinely difficult position.

**Must not fire on:** Routine obvious recapture, resource depending on weak reply or hopeless position.

### CG-13-20 - Defensive piece coordination

**Fires when:** Pieces jointly perform necessary defensive tasks without preventable overload or loss of activity.

**Must not fire on:** Many defenders near king but ineffective, redundant defense or no threat.

### CG-13-21 - Closing dangerous lines

**Fires when:** Soundly blocks or closes an actionable attacking line to reduce meaningful danger.

**Must not fire on:** Blocking harmless ray, self-pinning at greater cost or an unrelated pawn move.

### CG-13-22 - Sacrifice refutation

**Fires when:** Finds a sound response disproving an opponent's voluntary unsound sacrifice.

**Must not fire on:** Accepting a sound sacrifice and surviving only by luck, declining when equivalent, or forced material gain unrelated to refutation.

### CG-13-23 - Attack neutralization

**Fires when:** Eliminates or sufficiently reduces a genuine sustained attack while preserving viable position.

**Must not fire on:** Single check answered with threats remaining, attacker voluntarily abandons attack, or costly defense when better exists.

### CG-13-24 - Defensive flexibility

**Fires when:** Changes defensive approach appropriately when threats or resources change.

**Must not fire on:** Unnecessary switching, forced moves or sticking with still valid defense.

### CG-13-25 - Counterattack recognition

**Fires when:** Chooses or identifies sound counterplay that addresses or outweighs an actual threat.

**Must not fire on:** Irrelevant attack, unsafe counter-threat or position without meaningful pressure.

### CG-13-26 - Unnecessary passive defense

**Fires when:** Chooses inferior passive defense where a sound active response or counterplay materially improves prospects.

**Must not fire on:** Sound consolidation, forced defense or marginal alternative.

### CG-13-27 - Overdefending nonexistent threats

**Fires when:** Repeatedly spends moves or resources addressing threats that have no credible harmful continuation, incurring avoidable cost.

**Must not fire on:** Useful prophylaxis, real future danger or defensive move with independent benefit.

### CG-13-28 - Emergency defense

**Fires when:** Finds a precise resource when facing imminent substantial loss or mate and limited viable answers remain.

**Must not fire on:** Ordinary defense, forced hopeless move or no imminent threat.

### CG-13-29 - Transition into a defensible endgame

**Fires when:** Chooses a sound exchange/transition that removes attacking danger and retains a viable ending.

**Must not fire on:** Trading into a lost ending unnecessarily, forced transition or ending already defensible without it.

### CG-13-30 - Fortress recognition

**Fires when:** Recognizes a stable defensive arrangement that superior material cannot break under credible best play and preserves it.

**Must not fire on:** Temporary blockade, unproven draw based on shallow evaluation, or fortress broken by legal maneuver.


## A - Mistake signatures

### CG-20-05 - Missed forced win

**Fires when:** A verified winning continuation is available and player's move unnecessarily relinquishes win or meaningful decisive advantage.

**Must not fire on:** Unstable analysis, alternate reliable win, line depending on cooperation or deep mate shortcut missed while still winning.

### CG-20-06 - Allowed forced loss

**Fires when:** Choice gives opponent a verifiable decisive continuation when a viable alternative avoided it.

**Must not fire on:** Position already forced lost, speculative refutation or counting forced follow-ups again.

### CG-20-11 - Repeated small inaccuracies

**Fires when:** Multiple independent avoidable modest errors cause cumulative meaningful deterioration within a defined episode.

**Must not fire on:** Noise, forced aftermath of a single blunder or negligible equivalent choices.

### CG-20-12 - First-blunder timing

**Fires when:** Records earliest qualifying independent major error by player in a game, including phase and move.

**Must not fire on:** Forced loss classified as new blunder, no qualifying error or incomplete game prefix.

### CG-20-13 - Last-decisive-mistake timing

**Fires when:** Records last independent avoidable mistake that materially changes final recoverable board outcome, where supported.

**Must not fire on:** Last bad-looking move in already lost position, clock-only result or causal certainty where multiple alternatives unclear.

### CG-20-14 - Consecutive mistake cluster

**Fires when:** Several independent meaningful avoidable errors occur over nearby player decisions while alternatives remain.

**Must not fire on:** Multiple tags on same move, forced replies or one tactic counted as cluster.

### CG-20-15 - Recurring mistake signature

**Fires when:** Same causal chess mechanism appears in independent errors across different eligible positions/games.

**Must not fire on:** Same centipawn loss but different mechanism, duplicate game, or correlated tags treated as independent recurrence.

### CG-20-16 - Unpunished mistake

**Fires when:** Player makes a genuine avoidable error and opponent fails to exploit its specific available refutation at next meaningful chance.

**Must not fire on:** Sound move, impossible refutation or opponent chooses equally strong alternative exploitation.

### CG-20-17 - Lucky-win dependency

**Fires when:** Across wins, repeated reliance on opponents failing to exploit serious avoidable errors, compared with matched game context.

**Must not fire on:** Any comeback win, ordinary human imperfections, opponent deliberate practical choice or implying luck as sole cause.

### CG-20-19 - High-difficulty error

**Fires when:** Avoidable error in a decision independently shown to require difficult calculation/judgment relative to declared player/context standard.

**Must not fire on:** Large evaluation loss alone, easy hanging piece, or complexity asserted without evidence.

### CG-20-20 - Familiar-pattern mistake

**Fires when:** Misses a meaningful motif previously encountered or studied in functionally equivalent eligible circumstances.

**Must not fire on:** Different mechanism with same tag, no prior exposure evidence or substantially harder variant.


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
