"""A king_safety step or topic says "cannot count" and never implies progress
(coordinator-approved 15 Dec).

1. Coach memory: an old king_safety topic whose history says "improving"
   gives no progress line: not in week_carry, carry_verdict, the week line
   or the parent line.
2. The plan card: the step habit:gap:king_safety:ignored_king_attack is never
   "kept". Its old test was fewer mistake-labelled games, which is absence.
"""
import asyncio
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import academy_service as svc  # noqa: E402
from services import coaching_relationship as cr  # noqa: E402
from services import home_three as h3  # noqa: E402
from services import player_plan_week as ppw  # noqa: E402
from tests.test_home_method_week import NOW, _Db  # noqa: E402

KING = "habit:gap:king_safety:ignored_king_attack"
PIECE = ppw.PIECE_SAFETY_STEP
FORK = "habit:gap:missed_tactic:missed_fork"
START = datetime(2026, 11, 30, tzinfo=timezone.utc)


# -- 1. coach memory --------------------------------------------------------
def _old_king_topic():
    """Counted from threat chances before Release 132: applied, improving."""
    talk = NOW - timedelta(days=12)
    check = {"type": "reassessed", "at": NOW - timedelta(days=2), "surface": "watch", "games": ["g5"],
             "counts": {"chances": 4, "handled": 4, "missed": 0,
                        "new_chances": 3, "new_handled": 3, "new_missed": 0}}
    events = [{"type": "advice_given", "at": talk, "surface": "home_2"}, check,
              {"type": "applied", "at": check["at"], "surface": "watch"},
              {"type": "improving", "at": check["at"], "surface": "watch"}]
    return {"user_id": "u1", "topic_key": "king_safety", "events": events,
            "watch": {"since": talk}, "state": "improving"}


def test_an_old_king_topic_gives_no_progress_line_anywhere():
    doc = _old_king_topic()
    item = cr.week_carry([doc], NOW)["carry"][0]
    assert item["key"] == "king_safety" and item["countable"] is False
    assert item["this_week"] is None and item["games_showed"] is None
    db = _Db([doc], [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=3)}])
    assert asyncio.run(h3.carry_verdict(db, "u1", item, [doc], NOW)) is None
    line = asyncio.run(h3.week_line(db, "u1", now=NOW))
    assert line is None or ("better" not in line and "came back" not in line)
    assert svc.carry_section("Asha", item) is None                      # no parent words for it


def test_the_watch_never_counts_king_safety():
    assert not cr.chance_field_exists("king_safety")
    row = {"responded_to_threat": True}
    assert cr.chance_outcome("king_safety", row) is None
    assert cr.chance_outcome("opponent_threats", row) == "handled"


# -- 2. the plan card -------------------------------------------------------
def test_which_steps_cannot_count():
    assert ppw.cannot_count(KING)
    for key in (PIECE, FORK, "opening:white:e4", "knowledge:development", None, "habit:gap"):
        assert not ppw.cannot_count(key), key


def _game(i):
    return {"game_id": f"g{i}", "is_analyzed": True, "played_at_utc": START + timedelta(hours=i)}


def test_the_king_step_is_never_kept_even_with_no_mistakes():
    """Ten clean games against a high rate before: the old test said kept."""
    games = [_game(i) for i in range(10)]
    v = ppw.habit_verdict(KING, START, {"rate": 0.5, "hit_games": 5}, games, [])
    assert v["status"] == "no_chance" and v["cannot_count"] is True


def test_the_card_says_cannot_count_even_for_a_row_stored_as_kept():
    row = {"previous_step_key": KING, "step_key": PIECE, "verdict": {"status": "kept"}}
    assert ppw.verdict_words(row) == ppw.CANNOT_COUNT_WORDS == \
        "Your games cannot show this one yet, so we keep this step."
    plan = {"steps": [{"key": PIECE}, {"key": KING}]}
    out = ppw.apply_week(plan, {**row, "step": {"key": PIECE}})
    assert out["last_week"] == {"status": "no_chance", "words": ppw.CANNOT_COUNT_WORDS}
    # A replaced step still says it was replaced; other steps are unchanged.
    assert ppw.verdict_words({**row, "verdict": {"status": "no_chance", "replaced": True}}) == ppw.REPLACED_WORDS
    assert ppw.verdict_words({"previous_step_key": FORK, "verdict": {"status": "kept"}}) == ppw.VERDICT_WORDS["kept"]
    assert not re.search(r"\d", ppw.CANNOT_COUNT_WORDS)


def test_the_king_step_stays_the_step():
    prev = {"week_start": "2026-11-30", "step_key": KING, "step": {"key": KING}, "step_started": START,
            "baseline": {"rate": 0.5, "hit_games": 5}}
    games = [_game(i) for i in range(10)]
    plan = {"steps": [{"key": KING}, {"key": PIECE}]}
    row = ppw.build_row("u1", "2026-12-07", plan, prev, [], games, {}, [], None,
                        datetime(2026, 12, 7, 8, tzinfo=timezone.utc))
    assert row["step_key"] == KING and row["verdict"]["status"] == "no_chance"
    assert ppw.verdict_words(row) == ppw.CANNOT_COUNT_WORDS
