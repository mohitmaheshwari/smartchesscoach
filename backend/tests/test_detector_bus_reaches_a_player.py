"""The 523-detector bus can now reach a player, and the gate still decides.

Why this file exists
--------------------
The catalogue bus RUNS. `move_observation_deriver._run_detector_bus` calls
every registered detector on every stored move and writes the verdicts to
`move_observations.detectors`. Measured on read-only prod 2026-12-04:
14,371 observations carry the field, 95 detectors have fired, 66,714 fires.

And nothing read it. Grepping every .py under backend/ outside tests and
scripts found zero readers of that field. The player path,
`game_story._moment_from`, reads `missed_pattern` + `subtype` and had never
looked at `detectors`. So no catalogue detector could reach a player at ANY
grade, and the promotion work could not have paid off even in principle.

`services/detector_bus_moments.py` is that missing read. These tests pin the
four ways it could go wrong, each of which would be worse than the silence
it replaces:

  1. speaking when the gate said no;
  2. speaking without English, i.e. showing an id to a player;
  3. praising a move the detector flagged, by reading a payload it does not
     understand as good news;
  4. displacing the eight detectors that already speak.

Measured after wiring, on real prod rows: of 143 observations where a mate
shape fired with no existing subtype, 33 are claimable (111 are `took=True`
-- the player DID mate, correctly silent -- and 6 are `outcome=delivered`),
and 20 of 76 games gained a shown line. Board-checked 8 of 8 claims with
python-chess: the claimed mate depth matched the position and the played
move did not mate.
"""
from __future__ import annotations

import json

import pytest

from services import detector_bus_moments as dbm
from services.detector_quality import (
    QualityGrade,
    QualitySurface,
    is_authorized,
)
from services.game_story import build_game_story

# CG-09-01 -> shape:mate_in_one. Authorised caption-grade by a measurement in
# detector_evidence, which services/detector_catalogue.py now installs.
DETECTOR_ID = "CG-09-01"
QUALITY_ID = "shape:mate_in_one"
ENGLISH = "Checkmate was there in one move"


def _observation(fired=None, **patch):
    """One stored move row, shaped as the deriver writes it."""
    obs = {
        "user_id": "u1",
        "game_id": "g1",
        "move_number": 31,
        "ply": 62,
        "color": "white",
        "move_san": "Qc8+",
        "move_uci": "d7c8",
        "fen_before": "6k1/3Q4/8/8/8/8/8/6K1 w - - 0 31",
        # The two fields the OLD path reads. Null here is the whole point:
        # these are the moves the story used to pass over in silence.
        "subtype": None,
        "missed_pattern": None,
        "severity": None,
        "detectors": {"fired": fired if fired is not None
                      else {DETECTOR_ID: {"mate_in": 1, "took": False,
                                          "best_move": "d7d8",
                                          "move": "d7c8"}},
                      "skipped": {}, "errors": {}},
    }
    obs.update(patch)
    return obs


def _story(observation, is_showable=None):
    if is_showable is None:
        def is_showable(quality_id):
            if not quality_id:
                return True
            return is_authorized(quality_id, QualitySurface.CAPTION)
    return build_game_story(
        observations=[observation],
        move_evaluations=[],
        user_color="white",
        recurring_ids=[],
        is_showable=is_showable,
        outcome="loss",
    )


def _rendered(story) -> str:
    """Only the fields a PLAYER reads, flattened.

    NOT the whole story. `story["moments"]` keeps every moment including
    shadow-grade ones on purpose, for audit, so flattening the document
    finds the sentence even when the gate refused. The gate controls
    exactly these four fields.
    """
    return json.dumps(
        {key: story.get(key)
         for key in ("headline", "moments_showable", "home_lines",
                     "is_empty")},
        default=str,
    )


# ─── 1. it reaches a player at all ──────────────────────────────────────────

def test_a_bus_fire_becomes_a_claim():
    claim = dbm.bus_claim(_observation())
    assert claim is not None, (
        "the bus fire produced no claim, so the read is still missing"
    )
    assert claim["quality_id"] == QUALITY_ID
    assert claim["label_id"] == "mate_in_one"
    assert claim["display_name"] == ENGLISH


def test_the_claim_is_shown_to_a_player():
    """The honest unit of progress: a sentence on the card, not a grade."""
    story = _story(_observation())
    assert ENGLISH in _rendered(story), (
        "the bus claim did not reach any gated field, so nothing shipped"
    )
    assert (story["headline"] or {}).get("id") == "mate_in_one"
    assert story["moments_showable"]
    assert story["is_empty"] is False


def test_without_the_read_the_same_row_says_nothing():
    """What this change replaced: the row with its detectors field removed.

    This is the before picture, and it is the state every one of the 523
    detectors was in until today.
    """
    story = _story(_observation(detectors=None))
    assert not story["moments_showable"]
    assert story["is_empty"] is True


# ─── 2. the gate still rules ────────────────────────────────────────────────

def test_a_refusing_gate_silences_it_with_no_code_change():
    shut = _story(_observation(), is_showable=lambda _qid: False)
    assert ENGLISH not in _rendered(shut), (
        "the moment survived a refusing gate, so the grade is not "
        "load-bearing and this path has bypassed the gate"
    )
    assert not shut["moments_showable"]
    assert shut["is_empty"] is True


def test_a_shadow_detector_never_becomes_a_claim(monkeypatch):
    """Grade is checked inside the adapter, not only downstream.

    If it were checked only by the story's is_showable, a second consumer of
    bus_claim would get an unauthorised sentence with nothing stopping it.
    """
    monkeypatch.setattr(
        "services.detector_quality.is_authorized",
        lambda qid, surface: False,
    )
    assert dbm.bus_claim(_observation()) is None


def test_the_installed_grade_is_what_authorises_it():
    """Pins the wiring in detector_catalogue, not just the measurement file.

    Until 2026-12-04 install() was called by the board builder and by tests
    and by nothing in the app, so this id was shadow in production while the
    board reported it caption.
    """
    import services.detector_catalogue  # noqa: F401  (installs the evidence)

    from services.detector_quality import get_authorization

    auth = get_authorization(QUALITY_ID)
    assert auth.grade in (QualityGrade.CAPTION, QualityGrade.PLAN), (
        "shape:mate_in_one is %s, so detector_catalogue no longer installs "
        "the measurements" % auth.grade
    )
    assert is_authorized(QUALITY_ID, QualitySurface.CAPTION)


# ─── 3. it never praises, and never shows an id ─────────────────────────────

def test_a_move_that_took_the_mate_is_not_reported_as_a_miss():
    """111 of 143 real prod fires are this case. Getting it wrong would put
    'you missed a mate' on the move where he delivered one."""
    obs = _observation(fired={DETECTOR_ID: {"mate_in": 1, "took": True}})
    assert dbm.bus_claim(obs) is None
    assert _story(obs)["is_empty"] is True


def test_an_absent_took_flag_is_not_read_as_false():
    """Absent says nothing either way; reading it as a miss would claim a
    mistake on every position that merely CONTAINED the pattern."""
    obs = _observation(fired={DETECTOR_ID: {"mate_in": 1}})
    assert dbm.bus_claim(obs) is None


def test_a_delivered_outcome_is_not_a_miss():
    obs = _observation(
        fired={"CG-09-05": {"outcome": "delivered", "shape": "back_rank_mate"}})
    assert dbm.bus_claim(obs) is None


def test_a_detector_with_no_english_stays_silent(monkeypatch):
    """Showing a player `shape:double_attack_line` is worse than silence.

    game_story hides an unnamed moment already; this asserts the adapter
    does not manufacture a name to get around that.
    """
    monkeypatch.setattr(dbm, "_english", lambda subtype: None)
    assert dbm.bus_claim(_observation()) is None


def test_no_english_is_invented_outside_the_catalogue():
    """Names live in data/pattern_catalog.json and nowhere else.

    If this module grows its own name table, adding a detector's English
    becomes two edits in two files and the registry contract test stops
    being able to see it.
    """
    import inspect

    source = inspect.getsource(dbm)
    assert "pattern_catalog" in source
    assert ENGLISH not in source, (
        "a player-facing name is hardcoded in the adapter; put it in "
        "data/pattern_catalog.json"
    )


# ─── 4. it never displaces what already speaks ──────────────────────────────

def test_an_observation_the_old_system_classified_is_untouched():
    """The eight detectors that already speak must keep their sentence.

    Dedup is by this check and nothing else: if `missed_mate` classified the
    move, CG-09-01 saying 'mate in one' about the same move never arrives.
    """
    obs = _observation(subtype="missed_mate", missed_pattern="missed_tactic",
                       severity="critical")
    assert dbm.bus_claim(obs) is None
    story = _story(obs)
    assert (story["headline"] or {}).get("id") == "missed_mate"
    assert ENGLISH not in _rendered(story)


def test_a_positive_observation_is_untouched():
    obs = _observation(tactical_pattern_executed="fork")
    assert _story(obs)["moments_showable"], "the positive moment disappeared"
    assert ENGLISH not in _rendered(_story(obs))


def test_a_bus_claim_cannot_outrank_a_proved_critical_moment():
    """BUS_CLAIM_STRENGTH is below critical on purpose: nothing in the
    catalogue has earned a severity scale, only a grade."""
    from services.game_story import _SEVERITY_RANK

    assert dbm.BUS_CLAIM_STRENGTH < _SEVERITY_RANK["critical"]


# ─── the shape of the stored data, so a schema change is noticed ────────────

@pytest.mark.parametrize("fired", [None, {}, "not a dict", 7])
def test_a_malformed_detectors_field_is_silent_not_fatal(fired):
    assert dbm.bus_claim(_observation(
        detectors={"fired": fired} if fired is not None else None)) is None


def test_an_unregistered_detector_id_is_ignored():
    """A stored row can name a detector that has since been deleted."""
    assert dbm.bus_claim(
        _observation(fired={"CG-99-99": {"outcome": "missed"}})) is None
