"""The allowed-mate detector now speaks to a player, and the gate decides.

Why this file exists
--------------------
`services/allowed_mate_detector.py` was written, measured, reviewed 55 times by
hand and promoted to CAPTION grade -- and until 2026-12-04 it had exactly ONE
caller in the product: `routes/admin_detector_review.py`, the admin queue. It
never said a word to a player. The grade made it look delivered.

So these tests do not check the detector (test_allowed_mate_is_proven_not_
inferred.py does that). They check the two joints that were missing:

  1. `classify_king_safety` emits the `allowed_mate_exact` subtype, with
     precedence over the proxy subtypes; and
  2. a story moment built from that observation is SHOWN, and is shown
     *because* the grade is caption -- flip the grade to shadow and the same
     moment disappears.

Measured when wired, over 3,000 prod analyses / 96,261 user moves: 429 fires
across 383 games. 351 of the 429 moves previously produced NO king_safety
subtype at all, so this is mostly new coverage; 78 displaced a weaker proxy
(71 ignored_king_attack, 4 king_in_center, 3 weakened_shelter).
"""
from __future__ import annotations

import pytest

from services.cognitive_gap_subtypes import classify_king_safety
from services.detector_quality import (
    QualityGrade,
    QualitySurface,
    is_authorized,
)

QUALITY_ID = "gap:king_safety:allowed_mate_exact"


# 1. f3 e5 2. g4 Qh4# -- white's g4 allows mate in one.
def _white_walks_into_mate() -> dict:
    return {
        "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2",
        "fen_after": "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2",
        "move": "g4", "move_uci": "g2g4", "move_number": 2,
        "eval_before": 20, "eval_after": -9000,
        "pv_after_played": ["Qh4#"],
        "is_opponent_move": False, "cp_loss": None,
    }


def test_the_subtype_is_emitted_at_all():
    """The joint that did not exist. Without it nothing downstream can fire."""
    subtype, severity = classify_king_safety(_white_walks_into_mate(), None, None)
    assert subtype == "allowed_mate_exact"
    assert severity == "critical"


def test_it_outranks_the_proxy_subtypes():
    """A proved mate must not be reported as 'a pawn moved near your king'.

    Built as a position that would ALSO satisfy a proxy: the real corpus had
    78 such moves, 71 of them previously labelled ignored_king_attack.
    """
    move = _white_walks_into_mate()
    # Give the proxy branches every chance: a quiet move with a real cp_loss.
    move["cp_loss"] = 400
    subtype, _ = classify_king_safety(move, None, None)
    assert subtype == "allowed_mate_exact", (
        "the mate must win precedence over every proxy in this classifier"
    )


def test_a_merely_worse_position_still_gets_the_claim():
    """Placement above the already-hopeless gate, pinned.

    `classify_king_safety` drops anything at -300 or worse, because a
    king-safety PROXY is meaningless when you are already losing. A proved
    forced mate is not a proxy. If this branch is ever moved below that gate,
    every player who was a pawn or two down when they walked into mate goes
    back to being told nothing.
    """
    move = _white_walks_into_mate()
    move["eval_before"] = -500  # losing, but nowhere near mated
    subtype, _ = classify_king_safety(move, None, None)
    assert subtype == "allowed_mate_exact"


def test_it_still_refuses_a_position_that_was_already_mated():
    """The gate that matters is the detector's own, and it is stricter."""
    move = _white_walks_into_mate()
    move["eval_before"] = -9000  # already in the net before moving
    subtype, _ = classify_king_safety(move, None, None)
    assert subtype != "allowed_mate_exact"


def test_black_gets_it_too():
    """1. e4 g5 2. d4 f5 3. Qh5# -- the eval is stored white-relative."""
    move = {
        "fen_before": "rnbqkbnr/pppppp1p/8/6p1/3PP3/8/PPP2PPP/RNBQKBNR b KQkq d3 0 2",
        "fen_after": "rnbqkbnr/ppppp2p/8/5pp1/3PP3/8/PPP2PPP/RNBQKBNR w KQkq f6 0 3",
        "move": "f5", "move_uci": "f7f5", "move_number": 3,
        "eval_before": -20, "eval_after": 9000,
        "pv_after_played": ["Qh5#"],
        "is_opponent_move": False, "cp_loss": None,
    }
    subtype, _ = classify_king_safety(move, None, None)
    assert subtype == "allowed_mate_exact"


# --------------------------------------------------------- reaching the card
def _observation() -> dict:
    return {
        "missed_pattern": "king_safety",
        "subtype": "allowed_mate_exact",
        "severity": "critical",
        "move_number": 2,
        "ply": 3,
        "move_san": "g4",
        "move_uci": "g2g4",
        "fen_before": _white_walks_into_mate()["fen_before"],
        "color": "white",
    }


def _story(is_showable):
    from services.game_story import build_game_story

    return build_game_story(
        observations=[_observation()],
        move_evaluations=[_white_walks_into_mate()],
        user_color="white",
        recurring_ids=[],
        is_showable=is_showable,
        outcome="loss",
    )


def _rendered(story) -> str:
    """Only the fields a PLAYER reads, flattened.

    Deliberately not the whole story. `story["moments"]` keeps every moment
    including shadow-grade ones, on purpose -- analysis_worker's comment says
    so: "A Shadow moment is still STORED, so the story stays auditable before
    anything is published." A test that flattened the whole document therefore
    found the sentence even with the gate refusing, and the first draft of
    this file did exactly that and reported a false pass risk.

    The gate was measured to control precisely four fields: `headline`,
    `moments_showable`, `home_lines` and `is_empty`. Those are the surface.
    """
    import json

    return json.dumps(
        {key: story.get(key)
         for key in ("headline", "moments_showable", "home_lines")},
        default=str,
    )


def test_the_moment_carries_the_graded_quality_id():
    """The id is SYNTHESIZED from pattern+subtype, never read from storage.

    This is why the 798,405 stored observations with `quality_id: None` do not
    mean the gate is off -- a correction to an earlier reading of mine.
    `game_story._moment_from` builds `f"gap:{pattern}:{subtype}"` itself.
    """
    from services.game_story import _moment_from

    moment = _moment_from(_observation())
    assert moment is not None
    assert moment["detector_quality_id"] == QUALITY_ID
    assert moment["display_name"], "a moment with no English name is hidden"


def test_the_grade_is_what_decides_whether_a_player_sees_it():
    """The gate, exercised in both directions on the same moment.

    A test that only asserted "it shows" would pass just as well if the gate
    were bypassed entirely, which is the failure this whole file is about.
    """
    open_story = _story(lambda qid: True)
    shut_story = _story(lambda qid: False)

    assert "Allowed a forced mate" in _rendered(open_story)
    assert "Allowed a forced mate" not in _rendered(shut_story), (
        "the moment survived a refusing gate, so the grade is not load-bearing"
    )

    # What the player actually gets: this becomes the game's HEADLINE, not a
    # footnote, and a line on the home page.
    assert (open_story["headline"] or {}).get("id") == "allowed_mate_exact"
    assert open_story["moments_showable"]
    assert open_story["home_lines"]
    assert open_story["is_empty"] is False

    # And refused, the story falls back to having nothing to say -- it does
    # not leak a partial version of the claim.
    assert not shut_story["moments_showable"]
    assert shut_story["is_empty"] is True


def test_the_live_grade_actually_admits_it_today():
    """Not a hypothetical gate -- the real authorization table."""
    from services.detector_quality import get_authorization

    assert get_authorization(QUALITY_ID).grade == QualityGrade.CAPTION
    assert is_authorized(QUALITY_ID, QualitySurface.CAPTION) is True

    story = _story(
        lambda qid: is_authorized(qid, QualitySurface.CAPTION) if qid else True
    )
    assert "Allowed a forced mate" in _rendered(story), (
        "with the shipped grade and the shipped gate, the sentence must be "
        "on the card"
    )


def test_dropping_the_grade_to_shadow_silences_it_with_no_code_change():
    """The revert path. Promotion must stay a one-word decision.

    If this ever fails, something downstream has started showing the moment
    without asking the gate, and the authorization table has become decoration.
    """
    import services.detector_quality as dq

    original = dq._AUTHORIZATIONS[QUALITY_ID]
    shadowed = dq.Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=original.evidence_ref,
        rationale=original.rationale,
        limitations=original.limitations,
    )
    patched = dict(dq._AUTHORIZATIONS)
    patched[QUALITY_ID] = shadowed
    saved = dq._AUTHORIZATIONS
    dq._AUTHORIZATIONS = patched
    try:
        dq.get_authorization.cache_clear()
    except AttributeError:
        pass
    try:
        story = _story(
            lambda qid: dq.is_authorized(qid, QualitySurface.CAPTION)
            if qid else True
        )
        assert "Allowed a forced mate" not in _rendered(story)
    finally:
        dq._AUTHORIZATIONS = saved
        try:
            dq.get_authorization.cache_clear()
        except AttributeError:
            pass
