"""Board Geometry lessons on the curriculum map (Mohit, 25 Dec: long diagonals,
ranks and files for everyone, in place of forks by default). One test per rule."""
from datetime import datetime, timedelta, timezone

import pytest

from services import board_geometry_service as bg
from services import curriculum_map as cm
from services import daily_plan as dp
from services.curriculum_map import IdeaStanding, StudentState, next_new

NOW = datetime(2026, 12, 26, 9, tzinfo=timezone.utc)
DIAG, RANK, FORK = "geometry:diagonal_lines", "geometry:rank_file_lines", "theme:fork"


def ago(days):
    return NOW - timedelta(days=days)


def alone(days=10):
    return IdeaStanding(state=StudentState.CAN_DO_ALONE, established_at=ago(days),
                        first_practised=ago(days + 2), last_practised=ago(days))


def session(module, *, mode="learning", status="completed", passed=True, days=2, correct=True):
    return {"module_id": module, "mode": mode, "status": status, "independent_passed": passed,
            "created_at": ago(days), "updated_at": ago(days), "completed_at": ago(days) if status == "completed" else None,
            "item_states": {"x": {"correct": correct}}}


def tactic_pick(standings, rating=1500, **kw):
    # Fork's prerequisite (free pieces) done alone long ago, as the cohort's
    # games give it: fork is ready, and not as "the next step".
    standings = {"theme:hanging_piece": alone(30), **standings}
    return next_new(cm.curriculum_map(), standings, rating, now=NOW, family_order=("tactic",), needs=frozenset(), **kw)


# --- the map -----------------------------------------------------------------
def test_map_has_both_geometry_lessons_after_how_their_pieces_move():
    m = cm.curriculum_map()
    assert m[DIAG].after == ("steps:bishop",) and m[RANK].after == ("steps:rook",)
    assert {m[DIAG].family, m[DIAG].kind, m[DIAG].lookable} == {"tactic", "geometry", False}
    assert m[DIAG].order < m[RANK].order
    assert "geometry:knight_shared_square" not in m      # only the two line lessons


# --- next_new: in fork's place -------------------------------------------------
def test_fork_from_his_games_gives_way_to_long_diagonals():
    pick = tactic_pick({}, missed=[FORK])
    assert pick["id"] == DIAG and pick["reason_code"] == "lines"
    assert pick["reason_text"] == cm.REASONS["lines"]
    assert "your games" not in pick["reason_text"]       # a claim about players, not him


def test_fork_chosen_by_his_coach_game_stays_fork():
    assert tactic_pick({}, missed=[FORK])["id"] == DIAG
    pick = tactic_pick({}, missed=[FORK], from_game=[FORK])
    assert pick["id"] == FORK and pick["reason_code"] == "this_game"


def test_ranks_and_files_after_diagonals_then_fork_comes_back():
    assert tactic_pick({DIAG: alone()}, missed=[FORK])["id"] == RANK
    assert tactic_pick({DIAG: alone(), RANK: alone()}, missed=[FORK])["id"] == FORK


def test_offered_at_every_level():
    for rating in (600, 1200, 2050):
        assert tactic_pick({}, rating=rating, missed=[FORK])["id"] == DIAG


def test_never_picked_over_another_idea_on_its_own():
    # Mate in two from his games (S03, S05, S07, S09, S10 on the cohort copy):
    # no fork pick, so no geometry lesson.
    pick = tactic_pick({}, missed=["theme:mate_in_two"])
    assert pick["id"] == "theme:mate_in_two"
    ready = {i.id for i in cm.ready_ideas(cm.curriculum_map(), {"theme:hanging_piece": alone(30)}, 1500,
                                          "tactic", needs=frozenset(), missed=["theme:mate_in_two"])}
    assert DIAG in ready                                 # ready, and still not picked


def test_started_geometry_lesson_is_continued():
    st = {DIAG: cm.standing_from_geometry([session("diagonal_lines", status="active", passed=False, days=1,
                                                   correct=False)])}
    pick = tactic_pick(st, missed=["theme:mate_in_two"])
    assert pick["id"] == DIAG and pick["reason_code"] == "continue"


def test_stalled_geometry_lesson_never_steps_back_to_a_rules_class():
    rows = [session("diagonal_lines", status="active", passed=False, days=d, correct=False) for d in (5, 4, 3)]
    pick = tactic_pick({DIAG: cm.standing_from_geometry(rows)})
    assert pick["id"] == DIAG and pick["reason_code"] == "another_way"


def test_skip_keeps_geometry_out():
    assert tactic_pick({}, missed=[FORK])["id"] == DIAG
    pick = tactic_pick({}, missed=[FORK], skip=(DIAG, RANK))
    assert pick["id"] == FORK


# --- standing: the lesson's own rule ------------------------------------------------
def test_standing_by_the_lessons_own_check():
    assert cm.standing_from_geometry([session("diagonal_lines")]).state == StudentState.CAN_DO_ALONE
    both = [session("diagonal_lines", days=3), session("diagonal_lines", mode="delayed", days=1)]
    assert cm.standing_from_geometry(both).state == StudentState.RELIABLE
    helped = cm.standing_from_geometry([session("diagonal_lines", passed=False)])
    assert helped.state == StudentState.CAN_DO_WITH_HELP and not helped.established


def test_build_standings_reads_geometry_sessions_not_memory_answers():
    topics = [{"topic_key": "lesson:" + DIAG, "events": [
        {"type": "practised", "answer": "right_alone", "surface": bg.MEMORY_SURFACE,
         "ref": {"kind": "geometry_item", "id": f"diagonal_lines:{i}"}, "at": ago(1)} for i in range(5)]}]
    out = cm.build_standings(cm.curriculum_map(), [], {}, {}, {}, (), topics, [session("rank_file_lines")])
    assert DIAG not in out                               # answers alone do not finish a lesson
    assert out[RANK].state == StudentState.CAN_DO_ALONE


# --- the day card row ------------------------------------------------------------------
def test_geometry_pick_opens_the_module_and_ticks_by_answers(monkeypatch):
    monkeypatch.setenv("BOARD_GEOMETRY_LEARNING", "true")
    task = dp.curriculum_theme_task({"id": DIAG, "reason_code": "lines", "reason_text": cm.REASONS["lines"]}, 1500)
    assert task["url"] == "/training/geometry/diagonal_lines?from=today"
    assert task["action"] == "lesson" and task["ticks"] == dp.LESSON_TICKS
    assert task["topic"] == bg.memory_topic("diagonal_lines") == "lesson:" + DIAG
    assert task["title"] == "Diagonal lines"


def test_switched_off_pages_mean_no_geometry(monkeypatch):
    monkeypatch.setenv("BOARD_GEOMETRY_LEARNING", "false")
    monkeypatch.setenv("DEV_MODE", "false")
    assert dp.curriculum_theme_task({"id": DIAG, "reason_text": "x"}, 1500) is None
    assert set(dp.geometry_off_ids(cm.curriculum_map())) == {DIAG, RANK}
    monkeypatch.setenv("BOARD_GEOMETRY_LEARNING", "true")
    assert dp.geometry_off_ids(cm.curriculum_map()) == ()


# --- answers into coach memory -----------------------------------------------------------
def test_help_state_is_none_only_on_an_unaided_stage_with_no_hint():
    assert bg.answer_help({"stage": "post_test"}, {}) == "none"
    assert bg.answer_help({"stage": "post_test"}, {"hint_level": 1}) == "hint"
    assert bg.answer_help({"stage": "attack_map"}, {}) == "idea_named"


@pytest.mark.asyncio
async def test_each_graded_answer_is_kept_under_the_lesson_topic(monkeypatch):
    from services import answer_memory as am

    kept = []

    async def fake_record(db, user_id, topic_key, **kw):
        kept.append((user_id, topic_key, kw))
        return ["introduced"]

    monkeypatch.setattr(am, "record_answer", fake_record)
    item = {"item_id": "diagonal-post", "stage": "post_test"}
    await bg.record_geometry_answer(object(), "u1", "diagonal_lines", item, True, {}, NOW)
    user, topic, kw = kept[0]
    assert (user, topic) == ("u1", "lesson:geometry:diagonal_lines")
    assert kw["item_id"] == "diagonal_lines:diagonal-post" and kw["correct"] is True
    assert kw["help_state"] == "none" and kw["surface"] == bg.MEMORY_SURFACE


@pytest.mark.asyncio
async def test_a_lesson_answer_reaches_coach_memory(monkeypatch):
    from services import answer_memory as am
    from test_board_geometry_learning import _DB

    kept = []

    async def fake_record(db, user_id, topic_key, **kw):
        kept.append((topic_key, kw["item_id"], kw["correct"], kw["help_state"]))
        return []

    monkeypatch.setattr(am, "record_answer", fake_record)
    db = _DB()
    started = await bg.start_lesson(db, "u1", "diagonal_lines", session_id="geo-1")
    await bg.process_action(db, "u1", started["session_id"], {"action": "continue"}, interaction_id="f")
    await bg.process_action(db, "u1", started["session_id"], {"squares": ["c6"]}, interaction_id="a1")
    assert kept == [("lesson:geometry:diagonal_lines", "diagonal_lines:diagonal-baseline", True, "none")]
