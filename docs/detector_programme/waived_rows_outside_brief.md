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


## Part 3 - Group B: 68 rows that need an operational definition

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


## Part 4 - The 126 rows this document does NOT ask about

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
