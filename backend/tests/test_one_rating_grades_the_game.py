"""One number grades a student's moves, and the badge and the words agree.

Two faults, one report (report_2026-12-14).

THE BADGE AND THE WORDS DISAGREED. The card's badge asked quality_for_loss,
which knows the student's band. The words asked shared_coaching_v5's own
fixed ladder (<30 good, <100 inaccuracy, <250 mistake), which did not.
Measured over 14 cp values: the two disagreed for at least one band at 13 of
them. The tester read "Inaccuracy" on the badge and "This was a mistake"
underneath it -- that is cp_loss 100-130 for an 800.

THE NUMBER ITSELF WAS WRONG. One end screen said "your 1200" beside "usual
level 1407" while Home said 1321: three surfaces, three answers, because
three places each worked the rating out their own way. The register is now
resolved once at session start by resolve_coaching_rating and stored on the
session; routes.coach_play.coaching_rating_of is the only read.

Run directly:
    python -m pytest tests/test_one_rating_grades_the_game.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routes.coach_play import coaching_rating_of  # noqa: E402
from services.realtime_coaching_feedback import quality_for_loss  # noqa: E402


def old_fixed_ladder(cp):
    """shared_coaching_v5.py:944-951 as it stood before this change."""
    if cp < 30:
        return "good"
    if cp < 100:
        return "inaccuracy"
    if cp < 250:
        return "mistake"
    return "blunder"


def words_severity(cp_loss, rating):
    """What generate_move_coaching now calls a user move."""
    return quality_for_loss(max(0, cp_loss or 0), int(rating or 1200))


# ─── THE BADGE AND THE WORDS ──────────────────────────────────────


def test_the_badge_and_the_words_now_agree_at_every_band():
    """The badge is quality_for_loss. So are the words. There is nothing
    left for them to disagree about."""
    for rating in (600, 800, 1000, 1200, 1400, 1600, 1900, 2200):
        for cp in range(0, 600, 5):
            badge = quality_for_loss(cp, rating)
            assert words_severity(cp, rating) == badge, (rating, cp)


def test_the_testers_move_no_longer_contradicts_itself():
    """Badge "Inaccuracy", words "This was a mistake" -- an 800 at 110cp."""
    assert quality_for_loss(110, 800) == "inaccuracy"
    assert old_fixed_ladder(110) == "mistake", "this is what it used to say"
    assert words_severity(110, 800) == "inaccuracy"


def test_an_800_and_a_1900_are_no_longer_graded_alike():
    """The same move, two students. Before, both got the fixed ladder's
    answer whatever their band."""
    for cp in (35, 110, 260):
        assert old_fixed_ladder(cp) == old_fixed_ladder(cp)  # band-blind
    assert words_severity(35, 800) == "inaccuracy"
    assert words_severity(35, 1900) == "mistake"
    assert words_severity(110, 800) == "inaccuracy"
    assert words_severity(110, 1900) == "blunder"
    assert words_severity(260, 800) == "mistake"
    assert words_severity(260, 1900) == "blunder"


def test_a_move_that_gained_is_not_graded_as_a_loss():
    """quality_for_loss reads its argument as a loss whatever the sign, so a
    negative cp_loss has to be clamped or a move that GAINED score comes back
    a blunder. The old ladder called anything under 30 good, negatives
    included."""
    for rating in (800, 1200, 1900):
        assert words_severity(-50, rating) == "good", rating
        assert words_severity(0, rating) == "good", rating


def test_the_words_layer_no_longer_has_a_ladder_of_its_own():
    import inspect

    from services import shared_coaching_v5

    source = inspect.getsource(shared_coaching_v5.generate_move_coaching)
    assert "quality_for_loss" in source
    for dead in ("cp_loss < 30", "cp_loss < 100", "cp_loss < 250"):
        assert dead not in source, dead


def test_the_opponents_move_is_still_not_graded():
    """is_user_move=False is "context", not a grade. Only the student's own
    moves get a severity."""
    import inspect

    from services import shared_coaching_v5

    source = inspect.getsource(shared_coaching_v5.generate_move_coaching)
    assert 'severity = "context"' in source


# ─── ONE NUMBER, RESOLVED ONCE ────────────────────────────────────


def test_the_register_is_what_grades_not_the_opponents_strength():
    """They are different numbers on purpose. A 1490-rapid player whose
    strength resolved to 984 was being addressed as a beginner."""
    assert coaching_rating_of({"coaching_rating": 1490, "user_rating": 984}) == 1490


def test_an_older_session_still_grades_somehow():
    """Sessions started before the register was stored have only the one
    number. Grading them at a blind 1200 would be worse."""
    assert coaching_rating_of({"user_rating": 1407}) == 1407


def test_nothing_at_all_is_the_old_default():
    for empty in ({}, None, {"coaching_rating": 0}, {"coaching_rating": None}):
        assert coaching_rating_of(empty) == 1200, empty


def test_a_broken_value_does_not_crash_a_game():
    assert coaching_rating_of({"coaching_rating": "abc", "user_rating": 1500}) == 1500
    assert coaching_rating_of({"coaching_rating": [1, 2]}) == 1200


def test_every_grading_and_voice_site_reads_the_register():
    """The sites that grade a move or choose how to speak. If one of them
    goes back to session_doc["user_rating"] the student gets two answers
    again."""
    import inspect

    import routes.coach_play as route

    source = inspect.getsource(route)
    assert source.count("coaching_rating_of(session_doc)") >= 9

    # The end screen, the live card, the Socratic words, the PWC2 badge and
    # the stored grade all take the register as a keyword.
    for call in (
        "user_rating=coaching_rating_of(session_doc),",
    ):
        assert source.count(call) >= 8, call


def test_the_register_is_resolved_by_the_canonical_resolver():
    import inspect

    from coach_play import coach_game_session

    source = inspect.getsource(coach_game_session)
    assert "resolve_coaching_rating" in source
    assert "coaching_rating=coaching_rating," in source


def test_the_resolver_cannot_be_overwritten_by_the_strength_read():
    """The old "register never drops below the imported rating" guard was
    there because the register was a copy of user_rating. It is not a copy
    now, and the guard would have let move_quality overwrite the resolved
    number."""
    import inspect

    from coach_play import coach_game_session

    source = inspect.getsource(coach_game_session)
    assert "if coaching_rating < int(user_rating):" not in source
