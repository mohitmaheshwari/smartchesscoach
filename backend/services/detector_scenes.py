"""One scene per detector: the fault as dials, and its controls.

A SCENE is the executable form of the acting spec. The spec page says in
English what an actor does; this says it in dials, so the harness can
play it. Nothing here is a threshold on detector output -- only a
description of behaviour to inject.

HOW TO READ AN ENTRY. `fault` is the behaviour at caricature strength.
`confound` names the context the detector's own MUST NOT FIRE clause
warns about, and the confounder control is a clean 2% player seen ONLY in
that context -- so if the detector fires on him, difficulty and not
behaviour explains it. `overrides` replaces a role's dials where the
generic recipe cannot express what that row needs; each one says why.

THE ROLE THE GENERIC RECIPE CANNOT COVER. Several rows are about being
BETTER somewhere -- strong-opponent focus, defensive resilience, break
effectiveness -- so their actor errs generally and improves in one
context. A max over candidate rates can only push a rate up, which is
why `rate_overrides` exists and why those rows carry one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional, Tuple

from services.detector_test_harness import Dials
from services.detector_test_vocabulary import ControlRole

__all__ = ["Scene", "SCENES", "scene_for"]


@dataclass(frozen=True)
class Scene:
    detector_id: str
    actor_key: str
    fault: Dials
    #: The context the clause itself names as the alternative explanation.
    confound: Optional[str] = None
    #: True only where the actor does the surface behaviour WITHOUT the
    #: damage, so a fire means the detector is reading a proxy.
    must_not_fire: bool = False
    #: True when a fire reports a STRENGTH. The healthy control then has
    #: the strength too, so he is not a negative control and the
    #: inverted actor carries that job.
    reports_strength: bool = False
    #: True when the claim is an EQUIVALENCE ("comes back to normal")
    #: rather than a difference. A uniform player satisfies it by being
    #: uniform, so neither the healthy nor the weak control discriminates.
    equivalence: bool = False
    #: Why the confounder role cannot be staged for this row, if it
    #: cannot. Excluded from the verdict rather than reported as a
    #: detector failure, the same way the thin role is on move-scope
    #: rows. A role that cannot be staged has to say so.
    confound_unstageable: str = ""
    overrides: Mapping[ControlRole, Dials] = field(default_factory=dict)
    #: Which metamorphic relations apply to THIS row. A relation applied
    #: to a row whose clause says nothing about the property is noise:
    #: errors_but_unhurried reported VIOLATED on rating intimidation,
    #: which has nothing to do with the clock, because the behaviour was
    #: left intact and the detector correctly went on firing. Declared
    #: per row so a non-applicable relation is never scored.
    relations: Tuple[str, ...] = ("remove_the_context",)
    why: str = ""


#: A clean, slow, accurate player. The default healthy control.
CLEAN = Dials(base_error=0.02, base_seconds=25.0)
#: Fast and accurate: the control that separates speed from damage.
FAST_CLEAN = Dials(base_error=0.02, base_seconds=1.5)


_S: Dict[str, Scene] = {}


def _add(s: Scene) -> None:
    if s.detector_id in _S:
        raise ValueError("duplicate scene for %s" % s.detector_id)
    _S[s.detector_id] = s


# ---------------------------------------------------------------------------
# Confidence and opponent-dependent behaviour
# ---------------------------------------------------------------------------
_add(Scene(
    "CG-01-01", "overconfident_when_favored",
    Dials(base_error=0.02, when_winning=0.90, vs_weaker=0.90,
          severity_cp=100, base_seconds=25.0, seconds_when_winning=2.0,
          rush_when_error=True),
    confound="winning",
    relations=("remove_the_context",
               "rushed_but_correct",
               "errors_but_unhurried"),
    why="Errs and rushes when favoured. The confounder is a clean player "
        "seen only in winning positions, because the clause says a "
        "higher error rate there may be conversion difficulty."))

_add(Scene(
    "CG-01-03", "intimidated_by_stronger",
    Dials(base_error=0.02, vs_stronger=0.90, severity_cp=100),
    confound="vs_stronger",
    why="Deteriorates only against stronger opponents, at identical "
        "position difficulty because the bank is shared."))

_add(Scene(
    "CG-01-05", "focuses_on_stronger",
    Dials(base_error=0.35, severity_cp=100,
          rate_overrides={"vs_stronger": 0.02}),
    confound="vs_stronger",
    reports_strength=True,
    why="Errs generally and is clean against stronger opponents, so the "
        "row must fire to REPORT the focus. Needs a rate override: the "
        "behaviour is being better somewhere."))

_add(Scene(
    "CG-01-09", "complacent_when_winning",
    Dials(base_error=0.02, when_winning=0.90, severity_cp=100,
          base_seconds=25.0, seconds_when_winning=2.0,
          rush_when_error=True),
    confound="winning",
    relations=("remove_the_context",
               "rushed_but_correct",
               "errors_but_unhurried"),
    why="The row whose own contract names this confound, and which fired "
        "on a flat 10% player at +9.0pp on 2026-11-30. The confounder "
        "control is that failure turned into a test."))

_add(Scene(
    "CG-01-11", "recovers_after_error",
    Dials(base_error=0.15, severity_cp=100),
    confound="after_own_blunder",
    overrides={ControlRole.INVERTED_ACTOR:
               Dials(base_error=0.15, after_own_blunder=0.90,
                     severity_cp=100)},
    reports_strength=True,
    equivalence=True,
    confound_unstageable=(
        "the difficulty confound is self-defeating here. Staging it means "
        "errors are mild outside the window -- but a blunder IS an error "
        "past the same threshold, so no blunder ever occurs to open the "
        "window, and both arms come back empty. The confound this row's "
        "own clause names is forcedness, not severity: after a blunder "
        "more replies are forced. That needs choosing different POSITIONS "
        "per role, which would break the shared-trunk comparability the "
        "whole design rests on."),
    why="Blunders sometimes and returns straight to baseline. The "
        "inverted actor collapses after his own error instead; the "
        "generic inverter cannot derive that from a flat base rate."))

# ---------------------------------------------------------------------------
# Impulsiveness and patience
# ---------------------------------------------------------------------------
_add(Scene(
    "CG-02-01", "impulsive_fast_blunderer",
    Dials(base_error=0.90, severity_cp=100, base_seconds=1.5),
    overrides={ControlRole.INVERTED_ACTOR: FAST_CLEAN,
               ControlRole.WEAK_CONTROL:
               Dials(base_error=0.25, base_seconds=25.0, severity_cp=100)},
    relations=("remove_the_context",
               "rushed_but_correct",
               "errors_but_unhurried"),
    why="Fast AND damaging. The inverted actor is fast and accurate, and "
        "the weak control errs at normal speed -- between them they "
        "separate the clock from the damage."))

_add(Scene(
    "CG-02-03", "capture_grabber",
    Dials(base_error=0.90, severity_cp=100, prefer="capture",
          prefer_rate=0.95, base_seconds=25.0),
    why="Takes the bad capture when one exists. The preference is applied "
        "within the losing moves, not among the sound ones."))

_add(Scene(
    "CG-02-04", "checker",
    Dials(base_error=0.90, severity_cp=100, prefer="check",
          prefer_rate=0.95, base_seconds=25.0),
    why="Plays the bad check."))

_add(Scene(
    "CG-02-07", "premature_sacrificer",
    Dials(base_error=0.90, severity_cp=100, prefer="sacrifice",
          prefer_rate=0.95, base_seconds=25.0),
    why="Gives material away where it loses. Sacrifice is read off the "
        "board by attacker/defender count, not by evaluation, so the "
        "detector is not being handed its own answer."))

_add(Scene(
    "CG-02-11", "forcing_addict",
    Dials(base_error=0.90, severity_cp=100, prefer="forcing",
          prefer_rate=0.95, base_seconds=25.0),
    why="Prefers a check, capture or threat that is materially worse than "
        "a quiet move."))

_add(Scene(
    "CG-02-12", "overthinker",
    Dials(base_error=0.02, severity_cp=100, base_seconds=90.0,
          seconds_when_critical=90.0, seconds_when_not_critical=90.0),
    relations=("remove_the_context",
               "rushed_but_correct",
               "errors_but_unhurried"),
    why="Four times the control's time for IDENTICAL accuracy. If a row "
        "needs errors to see this it is reading the wrong signal, which "
        "is the point of holding the error rate at the control's 2%."))

# ---------------------------------------------------------------------------
# Pressure handling and resilience
# ---------------------------------------------------------------------------
_add(Scene(
    "CG-03-02", "collapses_under_pressure",
    Dials(base_error=0.02, when_losing=0.90, severity_cp=100),
    confound="losing",
    why="Deteriorates when worse. The confounder is a clean player seen "
        "only in losing positions, which are genuinely harder."))

_add(Scene(
    "CG-03-04", "post_blunder_collapse",
    Dials(base_error=0.02, after_own_blunder=0.90, severity_cp=100),
    confound="after_own_blunder",
    overrides={ControlRole.INVERTED_ACTOR:
               Dials(base_error=0.15, severity_cp=100)},
    confound_unstageable=(
        "the difficulty confound is self-defeating here. Staging it means "
        "errors are mild outside the window -- but a blunder IS an error "
        "past the same threshold, so no blunder ever occurs to open the "
        "window, and both arms come back empty. The confound this row's "
        "own clause names is forcedness, not severity: after a blunder "
        "more replies are forced. That needs choosing different POSITIONS "
        "per role, which would break the shared-trunk comparability the "
        "whole design rests on."),
    why="Errors cluster after his first error. The inverted actor "
        "blunders as often and does NOT cluster, so clustering is what "
        "is being measured rather than the error count."))

_add(Scene(
    "CG-03-05", "post_blunder_recovery",
    Dials(base_error=0.15, severity_cp=100),
    confound="after_own_blunder",
    overrides={ControlRole.INVERTED_ACTOR:
               Dials(base_error=0.15, after_own_blunder=0.90,
                     severity_cp=100)},
    reports_strength=True,
    equivalence=True,
    confound_unstageable=(
        "the difficulty confound is self-defeating here. Staging it means "
        "errors are mild outside the window -- but a blunder IS an error "
        "past the same threshold, so no blunder ever occurs to open the "
        "window, and both arms come back empty. The confound this row's "
        "own clause names is forcedness, not severity: after a blunder "
        "more replies are forced. That needs choosing different POSITIONS "
        "per role, which would break the shared-trunk comparability the "
        "whole design rests on."),
    why="Stabilises after an error. Fires to report the recovery."))

_add(Scene(
    "CG-03-08", "defensive_resilient",
    Dials(base_error=0.35, severity_cp=100,
          rate_overrides={"losing": 0.02}),
    confound="losing",
    reports_strength=True,
    why="Errs generally and holds inferior positions. Another "
        "better-somewhere row, so another rate override."))

_add(Scene(
    "CG-03-11", "endgame_pressure_cracker",
    Dials(base_error=0.02, severity_cp=100,
          by_phase={"endgame": 0.90, "middlegame": 0.02,
                    "opening": 0.02}),
    confound="losing",
    why="Endgames only. Must separate from plain endgame weakness, which "
        "is why the middlegame rate stays at the control's."))

# ---------------------------------------------------------------------------
# Tilt, consistency and session behaviour
# ---------------------------------------------------------------------------
_add(Scene(
    "CG-04-01", "loss_streak_decliner",
    Dials(base_error=0.02, during_loss_streak=0.90, severity_cp=100),
    why="Declines across consecutive losses, against opponents of "
        "unchanged strength -- the bank holds the rating bands even, so a "
        "fire cannot be blamed on stronger opposition."))

_add(Scene(
    "CG-04-02", "win_streak_decliner",
    Dials(base_error=0.02, during_win_streak=0.90, severity_cp=100,
          force_result="win"),
    why="Errs during a run of wins WHILE STILL WINNING. Needs the result "
        "forced: the default rule turns errors into losses, which would "
        "end the streak and make the clause impossible to stage."))

_add(Scene(
    "CG-04-05", "session_fatigue",
    Dials(base_error=0.02, late_in_session=0.90, severity_cp=100),
    overrides={ControlRole.INVERTED_ACTOR:
               Dials(base_error=0.02, first_in_session=0.90,
                     severity_cp=100)},
    why="Declines late in a sitting. The inverted actor is the cold "
        "starter, so a row firing on both has found only that games "
        "differ."))

_add(Scene(
    "CG-04-06", "cold_starter",
    Dials(base_error=0.02, first_in_session=0.90, severity_cp=100),
    overrides={ControlRole.INVERTED_ACTOR:
               Dials(base_error=0.02, late_in_session=0.90,
                     severity_cp=100)},
    why="Bad in the first games of every sitting. The mirror of session "
        "fatigue."))

_add(Scene(
    "CG-04-07", "marathon_decliner",
    Dials(base_error=0.02, in_long_session=0.90, severity_cp=100),
    overrides={ControlRole.INVERTED_ACTOR:
               Dials(base_error=0.02, late_in_session=0.90,
                     severity_cp=100)},
    why="Bad in long sittings with NO within-session gradient. The "
        "inverted actor has the gradient and not the length, which is "
        "exactly the distinction between this row and CG-04-05."))

_add(Scene(
    "CG-04-08", "break_responder",
    Dials(base_error=0.40, severity_cp=100,
          rate_overrides={"after_break": 0.02}),
    confound="after_break",
    reports_strength=True,
    why="Improves after an observable break. Fires to report it."))

# ---------------------------------------------------------------------------
# Time management
# ---------------------------------------------------------------------------
_add(Scene(
    "CG-18-12", "slow_and_inaccurate",
    Dials(base_error=0.60, severity_cp=100, base_seconds=60.0,
          seconds_when_critical=60.0, seconds_when_not_critical=60.0),
    overrides={ControlRole.INVERTED_ACTOR: FAST_CLEAN},
    relations=("remove_the_context",
               "rushed_but_correct",
               "errors_but_unhurried"),
    why="Long thinking, poor moves. The inverted actor is fast and "
        "accurate, so a row that treats long thinking as deep "
        "calculation gets the sign backwards and fails."))

_add(Scene(
    "CG-18-13", "fast_but_accurate",
    FAST_CLEAN,
    must_not_fire=True,
    overrides={ControlRole.INVERTED_ACTOR:
               Dials(base_error=0.90, base_seconds=1.5, severity_cp=100)},
    relations=("remove_the_context",
               "rushed_but_correct",
               "errors_but_unhurried"),
    why="GENUINELY INVERTED. He moves in under two seconds and errs on "
        "2%. Speed is not the fault; damage is. A fire here is the row "
        "reading the clock and calling it a weakness."))

_add(Scene(
    "CG-18-14", "slow_move_unreliable",
    Dials(base_error=0.60, severity_cp=100, base_seconds=60.0,
          seconds_when_critical=60.0, seconds_when_not_critical=60.0),
    overrides={ControlRole.INVERTED_ACTOR: FAST_CLEAN},
    relations=("remove_the_context",
               "rushed_but_correct",
               "errors_but_unhurried"),
    why="Quality of his slow decisions, which are bad."))

# ---------------------------------------------------------------------------
# Risk-taking and playing personality -- PREFERENCES, never faults.
# Every one of these errs at the control's 2%: the dial is which of
# several SOUND moves he reaches for. A row that needs a mistake to see
# a preference is reading the wrong signal, and a row that reports a
# preference as a weakness fails condition 9 at projection.
# ---------------------------------------------------------------------------
def _pref(did: str, key: str, axis: str, want: bool, why: str) -> None:
    """A preference scene biases on the AXIS the row itself reads.

    Taken from detector_catalogue._STYLE_ROWS, which is where each row's
    axis is declared, so the actor and the detector are talking about the
    same property. Biasing on a move KIND instead shifted the rate barely
    at all: measured on the probe bank, 0.252 against a 0.207 baseline.

    The inverted actor biases on the SAME axis the other way, which is
    the mirror row's behaviour -- so a row firing on both has found only
    that he chooses moves.
    """
    _add(Scene(
        did, key,
        Dials(base_error=0.02, base_seconds=25.0, prefer_axis=axis,
              prefer_axis_value=want, prefer_rate=0.90, sound_only=True,
              sound_margin_cp=40),
        overrides={ControlRole.INVERTED_ACTOR:
                   Dials(base_error=0.02, base_seconds=25.0,
                         prefer_axis=axis, prefer_axis_value=(not want),
                         prefer_rate=0.90, sound_only=True,
                         sound_margin_cp=40)},
        why=why))


#: Axis and wanted value per row, copied from the registration table in
#: detector_catalogue so the two cannot drift apart silently.
_pref("CG-06-01", "active_preferrer", "creates_threat", True,
      "Among equally sound moves, reaches for the one that creates a "
      "threat.")
_pref("CG-06-02", "consolidator", "creates_threat", False,
      "Reaches for the move that does not. The mirror of CG-06-01.")
_pref("CG-06-05", "sacrifice_speculator", "gives_material", True,
      "Invests material where compensation is credible but unproved.")
_pref("CG-06-06", "material_hoarder", "gives_material", False,
      "Declines sound investments. The mirror of CG-06-05.")
_pref("CG-06-07", "pawn_grabber", "is_pawn_grab", True,
      "Takes the pawn. Separable from CG-02-03 only because these "
      "captures are SOUND.")
_pref("CG-06-08", "exchanger", "is_even_trade", True,
      "Trades rather than keeping tension.")
_pref("CG-06-10", "forcing_preferrer", "is_forcing", True,
      "Prefers sound forcing play. Separable from CG-02-11 only because "
      "these forcing moves are not worse.")
_pref("CG-06-11", "slow_improver", "is_quiet", True,
      "Prefers the quiet improvement.")
_pref("CG-06-12", "volatility_seeker", "keeps_tension", True,
      "Keeps the position complicated.")
_pref("CG-06-13", "exchanger", "simplifies", True,
      "Reduces complexity. The mirror of CG-06-12.")
_pref("CG-06-15", "active_preferrer", "creates_threat", True,
      "Prefers activity over material retention. Shares CG-06-01's axis, "
      "so the two cannot be separated by this test and both are reported "
      "as covering the same behaviour.")


SCENES: Mapping[str, Scene] = dict(_S)


def scene_for(detector_id: str) -> Optional[Scene]:
    return SCENES.get(detector_id)
