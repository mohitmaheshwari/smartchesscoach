"""All 125 conditioned-rate detectors, defined in one sentence each.

Mohit, 2026-11-30: "try to define each one with your own claude classifier
in one sentence ... so plan is first define each detector and then develop
algorithm for that."

This file is that step, for catalogue categories 01, 02, 03, 04, 18, 19, 21
and 22 -- the rows whose contracts are a rate on a conditioned slice rather
than a chess pattern on a board.

Every row carries:
  * the plain sentence, in terms a non-engineer can check,
  * the exact slice, baseline and metric when it runs today,
  * the NAMED blocker when it does not.

The sentence and the configuration live in the same record on purpose. A
definition kept in a separate document drifts away from the code within a
week; this one cannot, because the runner reads the same object the reader
does.

A definition proved CHEAP TO TEST on 2026-11-30: CG-01-02's shorthand,
"blunders more against +200 opponents", was defined, built and measured on
14 players inside an hour, and it is false -- nine of the fourteen blunder
LESS against stronger opponents, and think longer. The catalogue's own
wording ("forgoes sound active options") had already said the sharper
thing. That is what the definition step is for.

STATUS values
-------------
READY        runs on behaviour_conditioned_rate today, fires or stays silent
OBSERVATION  the contract asks for a reported summary, not a diagnosis, so
             it reports rates and never "fires" (category 21 says this in
             its own title: "observations, not diagnoses")
PRIMITIVE    needs one chess classification we do not store; blocker names it
SESSION      same shape, but the unit is a game or a session, not a move;
             needs the sequence engine, which is not built yet
DATA         needs data we do not capture; blocker names it
LOADER       the data IS stored; the loader does not read it yet. Added
             2026-12-03 after an audit against prod found eight rows
             waived as DATA whose data is present: the clock is in 98.0%
             of PGNs and the dated rating series is derivable for every
             user with 40+ games. "We never saved it" and "we never read
             it" are different sentences with different owners, and the
             first was telling Mohit not to build something buildable
COMPOSITE    combines other detectors, so it waits on its inputs
EPISODE      runs today on services/game_evaluation_episodes, whose
             unit is an established board state inside a game
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

READY = "READY"
OBSERVATION = "OBSERVATION"
PRIMITIVE = "PRIMITIVE"
SESSION = "SESSION"
DATA = "DATA"
LOADER = "LOADER"
COMPOSITE = "COMPOSITE"
EPISODE = "EPISODE"

# A row may be READY and still carry a `confound`: the engine can run it,
# but its own MUST NOT FIRE clause names a rival explanation we have not
# excluded. Those fires are measurements, not findings, and must not
# reach a player until the control exists.


@dataclass(frozen=True)
class Row:
    detector_id: str
    name: str
    sentence: str
    status: str
    slice_key: Optional[str] = None
    baseline_key: Optional[str] = None
    metric_key: Optional[str] = None
    direction: str = "higher"
    corroborator: Optional[str] = None      # a second metric that must agree
    blocker: Optional[str] = None
    confound: Optional[str] = None   # it runs, but a named rival
                                     # explanation is not yet excluded
    min_slice: int = 60
    min_baseline: int = 60
    #: Smallest effect worth telling a player about. For an EQUIVALENCE
    #: row it is also the margin inside which "returned to normal" is
    #: claimed, and it cannot be set below what the sample can resolve:
    #: measured 2026-12-01, the minimum detectable effect on a
    #: post-blunder best-move comparison is 4.3pp at 400 games, so
    #: nothing tighter than 5pp is supportable there. The engine refuses
    #: the claim itself when the floor exceeds the margin.
    min_effect_pp: Optional[float] = None


def R(*a, **k) -> Row:
    return Row(*a, **k)


# Blockers that several rows share, audited against prod on 2026-12-03 by
# scripts/audit_waiver_claims.py. Each says what IS there, because the
# previous wording said the data was never captured and that was false.
# No per-cent sign in these strings: they are carried into printf-style
# reports as arguments and one stray token there is a crash nobody needs.
_CLOCK_STORED = (
    "the clock IS stored; the loader does not read it. 26,223 of 26,764 "
    "games carry a per-move clock comment in the PGN (98.0 per cent) and "
    "human_model.clocks_s is present on 13,107. Verified against prod "
    "2026-12-03; the earlier wording said no game had it, which was false."
)
_OPPONENT_CLOCK_STORED = (
    "the opponent's clock IS stored; the loader does not read it. The PGN "
    "carries one clock comment per ply, so both sides are present. "
    "Verified against prod 2026-12-03."
)
_RATING_SERIES_DERIVABLE = (
    "the dated rating series is derivable and nothing assembles it. All 55 "
    "users with 40 or more dated games carry user_rating on them, and every "
    "one of the 55 spans at least 50 rating points. Verified against prod "
    "2026-12-03; the earlier wording said the series did not exist."
)


ROWS: List[Row] = [

    # ---- 01  Confidence and opponent-dependent behaviour  (12) ----------
    R("CG-01-01", "Overconfidence",
      "Against opponents at least 200 points weaker, he makes avoidable "
      "errors more often than in his even games, and rushes more while "
      "doing it.",
      READY, "opponent_weaker", "opponent_even", "avoidable_error_rate",
      corroborator="rushed_rate"),
    R("CG-01-02", "Underconfidence",
      "Against stronger opponents he picks a passive move over a safe "
      "active one more often than he normally does.",
      PRIMITIVE,
      blocker="move_activity_class: nothing stored says whether a move is "
              "active or passive. Measured 2026-11-30, the blunder-rate "
              "shorthand for this is false on our corpus."),
    R("CG-01-03", "Rating intimidation",
      "His avoidable-error rate is higher against opponents 200+ points "
      "stronger than in his own even games, same time control.",
      READY, "opponent_stronger", "opponent_even", "avoidable_error_rate"),
    R("CG-01-04", "Opponent underestimation",
      "Against weaker opponents he ignores a real opponent threat more "
      "often than usual, and does it quickly.",
      PRIMITIVE,
      blocker="threat_was_ignorable: needs CG-05-02's prover -- a concrete "
              "opponent threat existed and the move failed to address it."),
    R("CG-01-05", "Strong-opponent focus",
      "He finds the best move more often against stronger opponents than "
      "in his even games, and spends longer doing it.",
      READY, "opponent_stronger", "opponent_even", "best_move_rate",
      corroborator="median_seconds"),
    R("CG-01-06", "Excessive respect",
      "Against stronger opponents he concedes ground when a safe active "
      "move was available.",
      PRIMITIVE, blocker="move_activity_class (same as CG-01-02)."),
    R("CG-01-07", "Unnecessary aggression",
      "Against weaker opponents he starts attacks that do not work when a "
      "sound quiet move was there.",
      PRIMITIVE,
      blocker="unsound_attack_class: needs an attack-initiation classifier."),
    R("CG-01-08", "Equal-opponent performance",
      "What his results and decision quality look like against opponents "
      "within 100 points, in one time control.",
      OBSERVATION, "opponent_even", "all_decisions", "avoidable_error_rate"),
    R("CG-01-09", "Winning-position complacency",
      "Once he is clearly winning, his avoidable-error rate goes up "
      "compared with his balanced positions.",
      READY, "winning", "balanced", "avoidable_error_rate_when_available",
      confound="winning positions are harder to convert, so a higher "
              "error rate there may be difficulty, not complacency. The "
              "contract's MUST NOT FIRE names 'Hard conversion' "
              "explicitly. Needs a conversion-difficulty control.",
      min_effect_pp=4.0),
    R("CG-01-10", "Material-advantage carelessness",
      "After winning material he stops watching piece safety.",
      PRIMITIVE,
      blocker="material_balance: cheap to derive from fen_before, but no "
              "stored field carries it and the loader does not read FENs."),
    R("CG-01-11", "Confidence recovery",
      "After a blunder, whether his decision quality comes back to what "
      "it is further away from one in the same games.",
      OBSERVATION, "after_own_blunder", "long_after_own_blunder",
      "best_move_rate", direction="equivalent", min_effect_pp=5.0),
    R("CG-01-12", "Decision hesitation",
      "He spends longer on ordinary, non-critical decisions than on the "
      "critical ones.",
      PRIMITIVE,
      blocker="is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5)."),

    # ---- 02  Impulsiveness and patience  (14) ---------------------------
    R("CG-02-01", "Impulsive move",
      "Moves he plays unusually fast for him carry a higher avoidable-"
      "error rate than his normal-pace moves.",
      READY, "rushed", "normal_pace", "avoidable_error_rate"),
    R("CG-02-02", "Critical-position rushing",
      "At decisions the analysis marks critical, the ones he rushes go "
      "wrong more often than the critical ones he does not rush.",
      PRIMITIVE,
      blocker="is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5)."),
    R("CG-02-03", "Capture temptation",
      "When he plays a capture, it is an avoidable error more often than "
      "when he plays a non-capture.",
      READY, "played_capture", "played_non_capture", "avoidable_error_rate",
      confound="a forced recapture is a capture. The contract's MUST NOT "
              "FIRE names 'forced capture'. Needs CG-02-05's is_recapture "
              "to exclude them."),
    R("CG-02-04", "Check temptation",
      "When he gives check, it is an avoidable error more often than when "
      "he does not.",
      READY, "played_check", "played_non_check", "avoidable_error_rate",
      confound="a forced or mate-delivering check is a check. The "
              "contract's MUST NOT FIRE names 'forced mate' and 'sound "
              "forcing check'. Needs a forced-move exclusion."),
    R("CG-02-05", "Automatic recapture",
      "He recaptures straight away when a better in-between move existed.",
      PRIMITIVE,
      blocker="is_recapture: needs the previous ply's capture square; the "
              "loader does not carry opponent moves."),
    R("CG-02-06", "Premature attack",
      "He attacks before the preparation the attack needed.",
      PRIMITIVE, blocker="attack_initiation_class (same as CG-01-07)."),
    R("CG-02-07", "Premature sacrifice",
      "His sacrifices are avoidable errors more often than his other "
      "moves are.",
      READY, "sacrifice", "all_decisions", "avoidable_error_rate"),
    R("CG-02-08", "Premature pawn break",
      "He breaks in the centre before the break is supported.",
      PRIMITIVE, blocker="pawn_break_class: no stored field marks a break."),
    R("CG-02-09", "Impatient simplification",
      "He releases tension or trades into a worse position when holding "
      "was safe.",
      PRIMITIVE, blocker="tension_release_class."),
    R("CG-02-10", "Quiet-position impatience",
      "In calm positions he manufactures complications that do not work.",
      PRIMITIVE, blocker="unsound_complication_class."),
    R("CG-02-11", "Unnecessary forcing moves",
      "When he plays a forcing move and the best move was not forcing, he "
      "errs more often than when both he and the best move were quiet.",
      READY, "forcing_when_best_was_not", "quiet_when_best_was_quiet",
      "avoidable_error_rate"),
    R("CG-02-12", "Overthinking",
      "The extra time he spends on his slowest moves buys no extra "
      "accuracy over his normal-pace moves.",
      READY, "slow", "normal_pace", "best_move_rate", direction="lower",
      confound="players think longer on harder positions, so slower moves "
              "scoring worse may be difficulty, not overthinking. The "
              "contract's MUST NOT FIRE names 'A difficult decision "
              "deserving time'. Needs pre-move difficulty, itself "
              "blocked."),
    R("CG-02-13", "Plan abandonment",
      "He drops a working plan with nothing on the board forcing him to.",
      PRIMITIVE, blocker="plan_continuity_class."),
    R("CG-02-14", "Repetitive maneuvering",
      "He shuffles the same pieces without improving anything.",
      PRIMITIVE,
      blocker="maneuver_repetition: derivable from the move list, but the "
              "loader keeps no per-piece move history."),

    # ---- 03  Pressure handling and resilience  (15) ---------------------
    R("CG-03-01", "Time-pressure collapse",
      "His decision quality falls when his own clock is genuinely low.",
      LOADER, blocker=_CLOCK_STORED),
    R("CG-03-02", "Positional-pressure collapse",
      "When he is somewhat worse but not lost, his avoidable-error rate "
      "is higher than in balanced positions.",
      READY, "slightly_worse", "balanced", "avoidable_error_rate_when_available",
      confound="worse positions are harder, so a higher error rate there "
              "may be difficulty, not collapse. The contract's MUST NOT "
              "FIRE names 'simple disadvantage without further "
              "deterioration'. Needs a viable-defence check.",
      min_effect_pp=4.0),
    R("CG-03-03", "Complexity overload",
      "His errors rise disproportionately in positions with several real "
      "branches.",
      PRIMITIVE,
      blocker="pre_move_difficulty, and Mohit's ruling of 2026-11-30 "
              "forbids defining it from the resulting error."),
    R("CG-03-04", "Post-blunder collapse",
      "In the ten plies after his own blunder, he errs more often than he "
      "does further away from one in the same games.",
      READY, "after_own_blunder", "long_after_own_blunder",
      "avoidable_error_rate",
      confound="after a blunder the position is worse, and worse "
              "positions already carry a higher error rate (measured by "
              "CG-03-02 on the same players). Needs the comparison "
              "matched on evaluation."),
    R("CG-03-05", "Post-blunder recovery",
      "After his own blunder he still finds the best move as often as he "
      "does further away from one.",
      READY, "after_own_blunder", "long_after_own_blunder",
      "best_move_rate", direction="equivalent", min_effect_pp=5.0,
      confound="after a blunder more replies are forced, which raises the "
              "best-move rate without any recovery. The contract's MUST "
              "NOT FIRE names 'Only forced moves'. Needs a forced-move "
              "exclusion."),
    R("CG-03-06", "Material-loss response",
      "His pace and quality change after he actually loses material.",
      PRIMITIVE, blocker="material_balance (same as CG-01-10)."),
    R("CG-03-07", "King-attack response",
      "Facing a real threat to his king, he answers it or misses it.",
      PRIMITIVE, blocker="king_threat_prover."),
    R("CG-03-08", "Defensive resilience",
      "In clearly worse positions he still finds the best move as often "
      "as in balanced ones.",
      READY, "losing", "balanced", "best_move_rate",
      confound="in lost positions more replies are forced. Same exclusion "
              "as CG-03-05."),
    R("CG-03-09", "Must-win performance",
      "How he plays when the situation genuinely requires a win.",
      DATA, blocker="event standings and stated goals are not captured."),
    R("CG-03-10", "Critical-moment performance",
      "At decisions the analysis marks critical, he finds the best move "
      "less often than at ordinary ones.",
      PRIMITIVE,
      blocker="is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5)."),
    R("CG-03-11", "Endgame pressure",
      "His avoidable-error rate is higher in the endgame than in the "
      "middlegame.",
      READY, "endgame", "middlegame", "avoidable_error_rate"),
    R("CG-03-12", "Comeback ability",
      "He turns a sustained bad position back into a playable one.",
      EPISODE, blocker="chances = games with an established losing state; fires on a recovery that held to the end"),
    R("CG-03-13", "Counterplay resilience",
      "When worse, he finds active resources instead of waiting.",
      PRIMITIVE, blocker="move_activity_class (same as CG-01-02)."),
    R("CG-03-14", "Premature resignation",
      "He resigns while the position was still realistically playable.",
      EPISODE,
      blocker="chances = games the USER lost by resignation; fires when "
              "the final evaluation was better than -500cp. `termination` "
              "says the GAME ended by resignation, NOT who resigned, so "
              "the result and colour must narrow it.",
      confound="the -500cp threshold is NOT locked. Measured on 788 games "
              "the user lost by resignation, the premature share runs "
              "16.4% at -100cp, 32.5% at -500cp and 76.5% at -1200cp, so "
              "the verdict moves with the choice. One player reads 98%, "
              "which needs explaining before this is quoted."),
    R("CG-03-15", "Excessive risk after setback",
      "After a setback he chooses the sharper, worse continuation.",
      PRIMITIVE, blocker="risk_class."),

    # ---- 04  Tilt, consistency and session behaviour  (15) --------------
    R("CG-04-01", "Loss-streak deterioration",
      "His decision quality drops across a run of consecutive losses.",
      READY, "after_loss_streak", "not_after_loss",
      "avoidable_error_rate", direction="higher",
      confound="the contract's MUST NOT FIRE excludes 'stronger "
               "opponents' and 'changed time control'. The engine holds "
               "time control fixed but NOT opponent strength, so a losing "
               "run against stronger opposition would read as "
               "deterioration."),
    R("CG-04-02", "Win-streak deterioration",
      "His error rate rises during a winning run even though he keeps "
      "winning.",
      READY, "after_win_streak", "not_after_win",
      "avoidable_error_rate", direction="higher",
      confound="the contract's MUST NOT FIRE excludes 'harder opponents'; "
               "opponent strength is not held fixed."),
    R("CG-04-03", "Revenge-queue pattern",
      "He starts the next game unusually quickly after a loss, compared "
      "with his own normal gap between games.",
      SESSION,
      blocker="the metric is an INTERVAL, not a move rate: the median gap "
              "before a game after a loss against his own normal gap. "
              "player_game_sequence supplies gap_before_minutes; the "
              "engine has no game-level interval metric yet."),
    R("CG-04-04", "Possible tilt episode",
      "Several signals -- rushing, worsening quality, fast requeue -- "
      "cluster together after a setback.",
      COMPOSITE, blocker="waits on CG-04-01, CG-04-03 and CG-02-01."),
    R("CG-04-05", "Session fatigue pattern",
      "His quality declines as a sitting gets longer.",
      READY, "late_in_session", "early_in_session",
      "avoidable_error_rate", direction="higher",
      confound="MEASURED UNSTABLE 2026-11-30. Run at 30/60/120-minute "
              "session gaps the verdict FLIPS SIGN: 1 of 8 players at "
              "+0.62pp, then 0 of 8 at -0.27pp, then 0 of 8 at -0.08pp. "
              "The sign depends on a convention, so this cannot be quoted "
              "at all."),
    R("CG-04-06", "Warm-up effect",
      "His first games of a sitting differ from his later ones.",
      OBSERVATION, "first_in_session", "late_in_session",
      "avoidable_error_rate", direction="higher",
      confound="same session-boundary convention as CG-04-05, which was "
              "MEASURED UNSTABLE: see that row."),
    R("CG-04-07", "Marathon-session decline",
      "In unusually long sittings he plays worse than in his short ones.",
      READY, "in_long_session", "in_short_session",
      "avoidable_error_rate", direction="higher",
      confound="MEASURED UNSTABLE 2026-11-30. Run at 30/60/120-minute "
              "session gaps the effect swings forty-fold -- +0.03pp (2 of "
              "8 players), +1.23pp (3 of 8), +0.26pp (2 of 8). The only "
              "detector in this family that fired, and its size is set by "
              "the convention rather than the player."),
    R("CG-04-08", "Break effectiveness",
      "His quality improves after an observable break.",
      READY, "after_break", "late_in_session",
      "best_move_rate", direction="higher",
      confound="MEASURED UNSTABLE 2026-11-30. Run at 30/60/120-minute "
              "session gaps the verdict FLIPS SIGN: 1 of 8 at -0.37pp, "
              "then 0 of 8 at +0.09pp, then 0 of 8 at +0.38pp. The "
              "240-minute break length is a second convention on top of "
              "the first."),
    R("CG-04-09", "Opening repetition after loss",
      "After losing to a specific opening mistake he plays the same "
      "mistake again.",
      SESSION, blocker="needs per-opening history ordered in time."),
    R("CG-04-10", "Rating-loss recovery pattern",
      "After a measurable rating drop his pace, risk or frequency changes.",
      LOADER, blocker=_RATING_SERIES_DERIVABLE),
    R("CG-04-11", "Time-control switching",
      "He switches time control after setbacks more than he otherwise "
      "would.",
      SESSION, blocker="needs the ordered game sequence."),
    R("CG-04-12", "Performance volatility",
      "His game-to-game quality swings more than sampling noise explains.",
      SESSION, blocker="needs per-game quality as a series."),
    R("CG-04-13", "Time-of-day performance",
      "He plays differently at different local times of day.",
      DATA,
      blocker="local timezone unknown. played_at_utc is stored, but the "
              "contract forbids firing on an unknown timezone."),
    R("CG-04-14", "Session sweet spot",
      "A particular session length goes with his best play.",
      LOADER,
      blocker="sittings are derivable and nothing groups them. Every one "
              "of the 26,766 games carries played_at_utc, so the gaps "
              "between games give the sittings. Verified against prod "
              "2026-12-03."),
    R("CG-04-15", "Abandonment pattern",
      "He abandons or disconnects repeatedly in one particular context.",
      SESSION,
      blocker="termination is stored; needs grouping by context."),

    # ---- 18  Time management  (18) --------------------------------------
    R("CG-18-01", "Average thinking time",
      "How long he actually takes over a move, by time control.",
      OBSERVATION, "all_decisions", "all_decisions", "median_seconds"),
    R("CG-18-02", "Critical-move time allocation",
      "He gives critical decisions less time than ordinary ones.",
      PRIMITIVE,
      blocker="is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5)."),
    R("CG-18-03", "Easy-move time waste",
      "He burns his slowest thinks on decisions that are not critical.",
      PRIMITIVE,
      blocker="is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5)."),
    R("CG-18-04", "Difficult-move rushing",
      "At critical decisions he rushes more often than at ordinary ones.",
      PRIMITIVE,
      blocker="is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5)."),
    R("CG-18-05", "Opening time consumption",
      "How much time he actually uses in the opening.",
      OBSERVATION, "opening", "middlegame", "median_seconds"),
    R("CG-18-06", "Middlegame time consumption",
      "How much time he actually uses in the middlegame.",
      OBSERVATION, "middlegame", "endgame", "median_seconds"),
    R("CG-18-07", "Endgame time reserve",
      "How much clock he has left when the endgame starts.",
      LOADER, blocker=_CLOCK_STORED),
    R("CG-18-08", "Self-created time trouble",
      "He reaches a low clock because of his own earlier spending.",
      LOADER, blocker=_CLOCK_STORED),
    R("CG-18-09", "Time-trouble effectiveness",
      "How well he plays when the clock is genuinely short.",
      LOADER, blocker=_CLOCK_STORED),
    R("CG-18-10", "Increment utilization",
      "In increment games he uses the added time to keep a usable clock.",
      LOADER,
      blocker="the increment is recoverable and is not parsed. time_control "
              "holds a category such as 'blitz' on all but 286 of 26,764 "
              "games, but 6,011 PGNs carry base and increment in the "
              "TimeControl tag. Verified against prod 2026-12-03."),
    R("CG-18-11", "Flagging vulnerability",
      "He loses on time repeatedly in positions that were still playable.",
      SESSION,
      blocker="termination is stored; needs the game-level pairing with "
              "the final evaluation."),
    R("CG-18-12", "Speed-versus-accuracy relationship",
      "How his accuracy at his fastest moves compares with his slowest.",
      OBSERVATION, "rushed", "slow", "best_move_rate"),
    R("CG-18-13", "Fast-move reliability",
      "His fast moves find the best move less often than his normal-pace "
      "moves.",
      READY, "rushed", "normal_pace", "best_move_rate", direction="lower"),
    R("CG-18-14", "Slow-move reliability",
      "His slow moves find the best move more often than his normal-pace "
      "moves.",
      READY, "slow", "normal_pace", "best_move_rate"),
    R("CG-18-15", "Time-advantage exploitation",
      "With a real clock lead he converts it without taking board risk.",
      LOADER, blocker=_OPPONENT_CLOCK_STORED),
    R("CG-18-16", "Time-disadvantage resilience",
      "With a real clock deficit he keeps his decision quality.",
      LOADER, blocker=_OPPONENT_CLOCK_STORED),
    R("CG-18-17", "Clock-awareness pattern",
      "He changes pace appropriately as his clock runs down.",
      LOADER, blocker=_CLOCK_STORED),
    R("CG-18-18", "Optimal personal thinking time",
      "The band of move times that goes with his best decisions.",
      SESSION,
      blocker="needs a multi-bucket curve, not a two-group comparison."),

    # ---- 19  Advantage conversion and survival  (16) --------------------
    R("CG-19-01", "Winning-position conversion",
      "Once clearly winning, he reaches a board win.",
      EPISODE, blocker="chances = games with an established winning state; fires when the game was won"),
    R("CG-19-02", "Material-advantage conversion",
      "He converts a real material lead.",
      SESSION, blocker="needs episodes plus material_balance."),
    R("CG-19-03", "Positional-advantage conversion",
      "He turns a stable positional edge into something concrete.",
      SESSION, blocker="needs an EDGE band in the episode extractor. The object exists and runs as of 2026-12-01 (CG-19-01 and nine others read it), but its bands are winning >= 300, balanced < 100 and losing <= -300, so 100..300 and -300..-100 are UNSETTLED and never become established states. Adding a band changes what every episode row sees and needs its own measurement."),
    R("CG-19-04", "Initiative conversion",
      "He turns temporary pressure into a lasting gain before it fades.",
      SESSION, blocker="needs episodes plus an initiative measure."),
    R("CG-19-05", "Opening advantage conversion",
      "An edge he had leaving the opening is still there later.",
      SESSION, blocker="needs an EDGE band in the episode extractor. The object exists and runs as of 2026-12-01 (CG-19-01 and nine others read it), but its bands are winning >= 300, balanced < 100 and losing <= -300, so 100..300 and -300..-100 are UNSETTLED and never become established states. Adding a band changes what every episode row sees and needs its own measurement. Also needs a phase boundary for \"leaving the opening\"; the episode object carries move numbers, so that half is available."),
    R("CG-19-06", "Advantage leakage",
      "A run of small concessions erodes an advantage he had.",
      EPISODE, blocker="chances = games with an established winning state; fires at >=300cp bled while still winning"),
    R("CG-19-07", "Winning-to-losing collapse",
      "A winning position becomes a losing one through his own moves.",
      EPISODE, blocker="chances = games with an established winning state; fires on an attributed fall to established losing"),
    R("CG-19-08", "Winning-to-drawn failure",
      "A winning position becomes a draw through an avoidable choice.",
      EPISODE, blocker="chances = games with an established winning state; fires when the game was drawn"),
    R("CG-19-09", "Draw-to-loss failure",
      "A balanced position becomes losing through an avoidable choice.",
      EPISODE, blocker="chances = games with an established balanced state; fires on an attributed fall to established losing",
      confound="the denominator is near-universal: 3,685 of 3,708 games "
              "hold an established balanced state, because games start "
              "equal. The 38.2% rate therefore reads close to 'did he "
              "ever get badly worse'. The 2%-45% per-player spread shows "
              "it still discriminates, but the chance needs narrowing to "
              "a genuine mid-game equilibrium."),
    R("CG-19-10", "Losing-to-drawn recovery",
      "He saves a lost position into a draw.",
      EPISODE, blocker="chances = games with an established losing state; fires on a rise to established balanced"),
    R("CG-19-11", "Losing-to-winning comeback",
      "He turns a lost position into a winning one and takes the chance.",
      EPISODE, blocker="chances = games with an established losing state; fires on a rise to established winning"),
    R("CG-19-12", "Opponent-mistake exploitation",
      "When the opponent errs, he plays the move that collects it.",
      SESSION,
      blocker="needs the opponent's rows, which the loader filters out."),
    R("CG-19-13", "Missed second chance",
      "Offered a renewed chance after missing one, he misses it again.",
      SESSION, blocker="NO LONGER BLOCKED on the object: the episode extractor runs as of 2026-12-01 and this row is expressible on it -- two or more established winning episodes in one game, neither converted. It needs the adapter written, not a new primitive."),
    R("CG-19-14", "Game-closing efficiency",
      "In a won game he finishes without taking needless risk.",
      EPISODE, blocker="chances = won games that were established winning; fires when the win never wobbled",
      confound="the numerator is weak: last state winning and no reversal "
              "is not the contract's 'minimises avoidable risk through "
              "conversion'. 85.5% fires, which is close to measuring 'won "
              "a won game'."),
    R("CG-19-15", "Practical survival",
      "In a worse but playable position he keeps real chances alive.",
      SESSION, blocker="needs an EDGE band in the episode extractor. The object exists and runs as of 2026-12-01 (CG-19-01 and nine others read it), but its bands are winning >= 300, balanced < 100 and losing <= -300, so 100..300 and -300..-100 are UNSETTLED and never become established states. Adding a band changes what every episode row sees and needs its own measurement."),
    R("CG-19-16", "Advantage volatility",
      "Several real swings happen inside one game.",
      EPISODE, blocker="chances = games with any established state; fires at two or more winning/losing reversals"),

    # ---- 21  Context-specific performance (observations)  (22) ----------
    R("CG-21-01", "White performance",
      "How he plays as White compared with as Black.",
      OBSERVATION, "as_white", "as_black", "avoidable_error_rate"),
    R("CG-21-02", "Black performance",
      "How he plays as Black compared with as White.",
      OBSERVATION, "as_black", "as_white", "avoidable_error_rate"),
    R("CG-21-03", "Bullet performance",
      "How he plays in bullet.",
      OBSERVATION, "tc_bullet", "all_decisions", "avoidable_error_rate",
      min_slice=60, min_baseline=60),
    R("CG-21-04", "Blitz performance",
      "How he plays in blitz.",
      OBSERVATION, "tc_blitz", "all_decisions", "avoidable_error_rate"),
    R("CG-21-05", "Rapid performance",
      "How he plays in rapid.",
      OBSERVATION, "tc_rapid", "all_decisions", "avoidable_error_rate"),
    R("CG-21-06", "Classical performance",
      "How he plays in classical.",
      OBSERVATION, "tc_classical", "all_decisions", "avoidable_error_rate"),
    R("CG-21-07", "Stronger opponents",
      "How he plays against opponents 200+ points above him.",
      OBSERVATION, "opponent_stronger", "opponent_even",
      "avoidable_error_rate"),
    R("CG-21-08", "Weaker opponents",
      "How he plays against opponents 200+ points below him.",
      OBSERVATION, "opponent_weaker", "opponent_even",
      "avoidable_error_rate"),
    R("CG-21-09", "Open positions",
      "How he plays with the centre open.",
      PRIMITIVE, blocker="pawn_structure_class: open / closed / semi-open."),
    R("CG-21-10", "Closed positions",
      "How he plays with the centre locked.",
      PRIMITIVE, blocker="pawn_structure_class."),
    R("CG-21-11", "Semi-open positions",
      "How he plays with the centre partly open.",
      PRIMITIVE, blocker="pawn_structure_class."),
    R("CG-21-12", "Tactical positions",
      "How he plays where forcing options genuinely exist.",
      OBSERVATION, "had_forcing_options", "no_forcing_options",
      "avoidable_error_rate"),
    R("CG-21-13", "Strategic positions",
      "How he plays where no forcing option exists.",
      OBSERVATION, "no_forcing_options", "had_forcing_options",
      "avoidable_error_rate"),
    R("CG-21-14", "Complex positions",
      "How he plays where several real branches compete.",
      PRIMITIVE,
      blocker="pre_move_difficulty, not derived from the error (ruling 5)."),
    R("CG-21-15", "Simple positions",
      "How he plays where the choice is genuinely manageable.",
      PRIMITIVE, blocker="pre_move_difficulty (same as CG-21-14)."),
    R("CG-21-16", "Symmetrical positions",
      "How he plays with mirrored structures.",
      PRIMITIVE, blocker="structure_symmetry_class."),
    R("CG-21-17", "Asymmetrical positions",
      "How he plays with structural imbalance.",
      PRIMITIVE, blocker="structure_symmetry_class."),
    R("CG-21-18", "Queenless positions",
      "How he plays once both queens are off.",
      PRIMITIVE,
      blocker="queens_on_board: one line from fen_before, but the loader "
              "does not read FENs."),
    R("CG-21-19", "Opposite-side castling",
      "How he plays when the kings castle on opposite wings.",
      PRIMITIVE, blocker="castling_sides: derivable from the move history."),
    R("CG-21-20", "Tournament performance",
      "How he plays in verified tournament games.",
      LOADER,
      blocker="a tournament flag is recoverable and is not stored as a "
              "field. 427 of 26,764 PGNs name a tournament, arena or swiss "
              "in the Event tag, so the import can derive one. Verified "
              "against prod 2026-12-03; the earlier wording said event "
              "format is not captured, which is false for the format. The "
              "STANDINGS are genuinely absent and this row needs only the "
              "format."),
    R("CG-21-21", "Casual versus rated",
      "How his rated games compare with his casual ones.",
      DATA,
      blocker="rated/casual metadata is not stored on games, and is not "
              "recoverable: 0 of 26,764 PGNs carry a Rated tag. Verified "
              "against prod 2026-12-03. An import change on both "
              "platforms, not an algorithm."),
    R("CG-21-22", "Familiar versus unfamiliar openings",
      "How he plays openings he has met before versus new ones.",
      SESSION,
      blocker="needs each opening's prior exposure count, in time order."),

    # ---- 22  Rating and development  (13) -------------------------------
    R("CG-22-01", "Rating trend",
      "His rating is moving in one direction over enough dated games.",
      LOADER, blocker=_RATING_SERIES_DERIVABLE),
    R("CG-22-02", "Rating volatility",
      "His rating or measured performance swings more than noise.",
      LOADER, blocker=_RATING_SERIES_DERIVABLE),
    R("CG-22-03", "Rating plateau",
      "Over an active stretch neither rating nor measured skill moves.",
      LOADER, blocker=_RATING_SERIES_DERIVABLE),
    R("CG-22-04", "Rating regression",
      "A sustained decline beyond ordinary variation.",
      LOADER, blocker=_RATING_SERIES_DERIVABLE),
    R("CG-22-05", "Performance rating",
      "What his results imply about his strength, with uncertainty.",
      SESSION, blocker="needs results against reliable opponent ratings."),
    R("CG-22-06", "Skill-rating mismatch",
      "One measured skill is far from the benchmark for his rating band.",
      SESSION,
      blocker="needs a peer benchmark across players; 55 users have 40+ "
              "analysed games, so the cohort exists but is not built."),
    R("CG-22-07", "Hidden strength",
      "One measured skill is well above what his rating would suggest.",
      SESSION, blocker="needs the same peer benchmark."),
    R("CG-22-08", "Primary rating bottleneck",
      "The one trainable weakness costing him the most.",
      COMPOSITE, blocker="waits on validated per-weakness opportunity rates."),
    R("CG-22-09", "Secondary rating bottleneck",
      "The next distinct trainable weakness after the first is separated.",
      COMPOSITE, blocker="waits on CG-22-08."),
    R("CG-22-10", "Rating readiness",
      "Several validated skills approach the benchmark for a higher band.",
      COMPOSITE, blocker="waits on CG-22-06."),
    R("CG-22-11", "Potential improvement range",
      "A conditional scenario, reported only when the assumptions hold.",
      COMPOSITE,
      blocker="abstains by default; the contract requires supported "
              "assumptions and forbids an invented range."),
    R("CG-22-12", "Cross-time-control skill transfer",
      "A skill that improved in one time control shows up in another.",
      SESSION, blocker="needs per-skill series by time control."),
    R("CG-22-13", "Plateau cause candidates",
      "During a confirmed plateau, which weaknesses plausibly explain it.",
      COMPOSITE, blocker="waits on CG-22-03."),
]


BY_ID: Dict[str, Row] = {r.detector_id: r for r in ROWS}


def runnable() -> List[Row]:
    """Rows the conditioned-rate engine can evaluate today."""
    return [r for r in ROWS if r.status in (READY, OBSERVATION)]


def status_counts() -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in ROWS:
        out[r.status] = out.get(r.status, 0) + 1
    return out


def to_definition(row: "Row"):
    """Turn a catalogue Row into the engine's Definition.

    The Row and the Definition were written separately -- the Row carries
    the catalogue's sentence and its blockers, the Definition carries what
    the engine needs -- and nothing converted between them, so a caller
    outside this file could not run a row at all. The detector bus found
    that the hard way: 39 player-scope adapters registered against rows
    they could never evaluate, caught by a positive control rather than by
    a crash, because the adapter swallowed the ImportError as "engine
    unavailable".

    Raises ValueError for a row the engine cannot run, so a blocked row
    fails loudly here instead of quietly reporting no finding.
    """
    from services.behaviour_conditioned_rate import Definition

    if not row.slice_key or not row.metric_key:
        raise ValueError(
            "%s has no slice or metric: it is a configuration, not a "
            "runnable definition" % row.detector_id)
    if row.blocker:
        raise ValueError("%s is blocked: %s"
                         % (row.detector_id, " ".join(row.blocker.split())))

    kwargs = dict(
        detector_id=row.detector_id,
        name=row.name,
        sentence=row.sentence,
        slice_key=row.slice_key,
        baseline_key=row.baseline_key,
        metric_key=row.metric_key,
        direction=row.direction,
        min_slice=row.min_slice,
        min_baseline=row.min_baseline,
    )
    if row.min_effect_pp is not None:
        kwargs["min_effect_pp"] = row.min_effect_pp
    fields = getattr(Definition, "__dataclass_fields__", {})
    return Definition(**{k: v for k, v in kwargs.items() if k in fields})
