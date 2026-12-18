"""Evidence beats the rating for knowledge ideas too (17 Dec, 9C/9D).

A knowledge idea below the student's level used to be presumed known and out
of his window whatever his evidence said; only tactics took `missed`. Now a
knowledge idea in `missed` is his to learn, in the picker's own order. Ideas
not in `missed`, and tactics, keep their rules."""
from datetime import datetime, timezone

from services import curriculum_map as cm
from services.curriculum_map import IdeaStanding, StudentState

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
ROOK = "skill:endgame_active_rook"
PHILIDOR = "skill:endgame_philidor"
LEVEL = 1895          # far above both endgame ideas (high < 1895)


def _ideas():
    return cm.curriculum_map()


def test_a_missed_knowledge_idea_is_not_presumed_and_is_offered_in_games():
    ideas = _ideas()
    assert ideas[ROOK].family == "knowledge" and ideas[ROOK].high < LEVEL
    assert not cm._presumed(ideas[ROOK], None, LEVEL, missed=[ROOK])
    assert cm._in_window(ideas[ROOK], LEVEL, missed=[ROOK])
    assert ROOK in [i.id for i in cm.ready_ideas(ideas, {}, LEVEL, "knowledge", missed={ROOK})]
    pick = cm.next_new(ideas, {}, LEVEL, now=NOW, family_order=("knowledge",), missed=[ROOK])
    assert pick["id"] == ROOK
    assert pick["reason_code"] == "in_games"
    assert pick["reason_text"] == cm.REASONS["in_games"]


def test_a_knowledge_idea_not_missed_is_still_presumed_and_not_offered():
    ideas = _ideas()
    assert cm._presumed(ideas[PHILIDOR], None, LEVEL, missed=[ROOK])
    assert not cm._in_window(ideas[PHILIDOR], LEVEL, missed=[ROOK])
    pick = cm.next_new(ideas, {}, LEVEL, now=NOW, family_order=("knowledge",))
    assert not pick["id"].startswith("skill:endgame_")
    # With only the active rook missed, Philidor is not offered alongside it.
    ready = [i.id for i in cm.ready_ideas(ideas, {}, LEVEL, "knowledge", missed={ROOK})]
    assert PHILIDOR not in ready


def test_tactics_keep_their_rule():
    ideas = _ideas()
    far = next(i for i in ideas.values() if i.family == "tactic" and i.high < LEVEL - cm.FLOOR_BELOW)
    assert cm._presumed(far, None, LEVEL)
    assert not cm._presumed(far, None, LEVEL, missed=[far.id])
    assert cm._in_window(far, LEVEL, missed=[far.id]) == (far.low <= LEVEL + cm.CEILING_ABOVE)


def test_an_idea_in_progress_is_never_presumed_either_way():
    ideas = _ideas()
    started = IdeaStanding(state=StudentState.LEARNING, first_tries=1, first_practised=NOW, last_practised=NOW)
    assert not cm._presumed(ideas[PHILIDOR], started, LEVEL)
    assert not cm._presumed(ideas[PHILIDOR], started, LEVEL, missed=[PHILIDOR])
