"""One verdict per habit on Home 3 (§33, coordinator-approved 14 Dec).

1. The plan card's piece-safety step is judged by coach memory's judge() on
   the same destination_safety_exact rows coach memory counts.
2. Home 3's week line never points the other way from the plan card's
   last-week verdict on the same topic: never "came back" next to "kept",
   never "going better" next to "showed up again" or "not enough to tell".
"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import coaching_relationship as cr  # noqa: E402
from services import home_three as h3  # noqa: E402
from services import player_plan_week as ppw  # noqa: E402
from tests.test_home_method_week import (  # noqa: E402
    ALL_KEPT, ALL_MISSED, NOW, _advice, _check, _Db, _topic)

STEP = ppw.PIECE_SAFETY_STEP
KING_STEP = "habit:gap:king_safety:ignored_king_attack"
FORK_STEP = "habit:gap:missed_tactic:missed_fork"
START = datetime(2026, 11, 30, tzinfo=timezone.utc)


# -- 1. the piece-safety step reads coach memory's counter ------------------
def _game(gid, day, platform="lichess"):
    return {"game_id": gid, "is_analyzed": True, "user_color": "white", "platform": platform,
            "played_at_utc": START + timedelta(days=day)}


def _row(gid, ply, handled, color="white"):
    return {"game_id": gid, "ply": ply, "color": color,
            "destination_safety_exact": {"eligible": True, "outcome": "handled" if handled else "miss"}}


BEFORE = [_game("b1", -6), _game("b2", -4)]
BEFORE_ROWS = [_row("b1", 9, False), _row("b1", 15, True), _row("b2", 11, False), _row("b2", 21, False)]


def _verdict(games, rows):
    return ppw.piece_safety_verdict(games, BEFORE, BEFORE_ROWS + rows)


def test_more_kept_than_before_over_two_games_is_kept():
    games = [_game("s1", 1), _game("s2", 3)]
    v = _verdict(games, [_row("s1", 9, True), _row("s1", 19, True), _row("s2", 13, True)])
    assert v["status"] == "kept" and v["measured"]["verdict"] == "improving"
    assert v["measured"]["counter"] == "coach_memory"


def test_many_kept_in_a_row_is_kept_even_with_no_before():
    games = [_game("s1", 1), _game("s2", 2), _game("s3", 3)]
    rows = [_row("s1", 9, True), _row("s1", 19, True), _row("s2", 9, True), _row("s3", 9, True), _row("s3", 25, True)]
    v = ppw.piece_safety_verdict(games, [], rows)
    assert v["status"] == "kept" and v["measured"]["verdict"] == "resolved"


def test_mostly_missed_since_the_step_began_is_not_yet():
    games = [_game("s1", 1), _game("s2", 3)]
    v = _verdict(games, [_row("s1", 9, True), _row("s2", 13, False), _row("s2", 17, False)])
    assert v["status"] == "not_yet" and v["measured"]["verdict"] == "mixed"
    v = _verdict(games, [_row("s1", 9, False), _row("s2", 13, False)])
    assert v["status"] == "not_yet" and v["measured"]["verdict"] == "repeated"


def test_one_miss_among_more_kept_than_before_is_improving_so_kept():
    """The old rate test's "better" allowed a miss too."""
    games = [_game("s1", 1), _game("s2", 3)]
    v = _verdict(games, [_row("s1", 9, True), _row("s2", 13, False), _row("s2", 17, True)])
    assert v["status"] == "kept" and v["measured"]["verdict"] == "improving"


def test_one_clean_game_is_too_few_to_tell():
    v = _verdict([_game("s1", 1)], [_row("s1", 9, True), _row("s1", 19, True)])
    assert v["status"] == "no_chance" and v["measured"]["verdict"] == "applied"


def test_no_chance_is_never_kept():
    v = _verdict([_game("s1", 1), _game("s2", 2)], [])
    assert v["status"] == "no_chance" and v["measured"]["verdict"] == "no_chance"


def test_coach_games_and_the_opponents_moves_do_not_count():
    games = [_game("s1", 1, platform="coach"), _game("s2", 2)]
    v = _verdict(games, [_row("s1", 9, True), _row("s1", 13, True), _row("s2", 10, False, color="black")])
    assert v["measured"]["chances"] == 0 and v["status"] == "no_chance"


def test_only_the_piece_step_uses_the_counter():
    games = [_game("s1", 1)]
    rows = [_row("s1", 9, True)]
    old = ppw.habit_verdict(KING_STEP, START, None, games, [], chance_rows=rows)
    assert "counter" not in old["measured"]
    # No chance rows (the read failed or was not made): the old rate test.
    assert "counter" not in ppw.habit_verdict(STEP, START, None, games, [])["measured"]
    assert ppw.habit_verdict(STEP, START, None, games, [], chance_rows=rows)["measured"]["counter"] == "coach_memory"


def test_chance_rows_are_read_only_for_the_piece_step():
    games = [_game("s1", 1), {"game_id": "s2", "is_analyzed": False}]
    assert ppw._chance_query("u1", {"step_key": KING_STEP}, games) is None
    assert ppw._chance_query("u1", None, games) is None
    assert ppw._chance_query("u1", {"step_key": STEP}, games) == {
        "user_id": "u1", "game_id": {"$in": ["s1"]}, "destination_safety_exact.eligible": True}


class _Find:
    def __init__(self, rows):
        self.rows, self.queries = rows, []

    def find(self, query, *_a, **_k):
        self.queries.append(query)
        rows = [r for r in self.rows if r["game_id"] in set(query["game_id"]["$in"])]

        class _C:
            async def to_list(self, length=None):
                return rows
        return _C()


class _Weeks:
    def __init__(self, rows):
        self.rows, self.written = rows, []

    async def find_one(self, query, *_a, sort=None, **_k):
        if isinstance(query.get("week_start"), dict):
            older = [r for r in self.rows if r["week_start"] < query["week_start"]["$lt"]]
            return max(older, key=lambda r: r["week_start"]) if older else None
        found = [r for r in self.rows + self.written if r["week_start"] == query["week_start"]]
        return found[-1] if found else None

    def find(self, *_a, **_k):
        rows = self.rows

        class _C:
            async def to_list(self, length=None):
                return rows
        return _C()

    async def update_one(self, query, update, upsert=False):
        self.written.append(update["$setOnInsert"])


class _PlanDb:
    def __init__(self, weeks, rows):
        self.move_observations = _Find(rows)
        self.weeks = _Weeks(weeks)

    def __getitem__(self, name):
        return self.weeks if name == ppw.COLLECTION else getattr(self, name)


def test_ensure_week_judges_the_piece_step_with_its_chance_rows():
    """The Sunday build, end to end on the plan's own code path."""
    prev = {"user_id": "u1", "week_start": "2026-11-30", "step_key": STEP, "step": {"key": STEP},
            "step_started": START, "baseline": {"rate": 0.5, "hit_games": 2}, "verdict": None}
    games = BEFORE + [_game("s1", 1), _game("s2", 3)]
    rows = BEFORE_ROWS + [_row("s1", 9, True), _row("s2", 13, False)]
    db = _PlanDb([prev], rows)
    plan = {"steps": [{"key": STEP}, {"key": KING_STEP}]}
    row = asyncio.run(ppw.ensure_week(db, "u1", "2026-12-07", plan, games, {}, [], None,
                                      now=datetime(2026, 12, 7, 8, tzinfo=timezone.utc)))
    assert row["verdict"]["status"] == "not_yet" and row["verdict"]["measured"]["counter"] == "coach_memory"
    assert row["step_key"] == STEP                       # not yet: the same step again
    assert len(db.move_observations.queries) == 1


# -- 2. the page never shows two opposite lines ------------------------------
WEEK_START = "2026-12-14"          # NOW is a Monday


def _week_line(shown, plan_step, plan_status, replaced=False, topic="piece_safety"):
    """Home 3's week line with coach memory's carry item for `shown`, next
    to a plan card row whose last-week verdict is `plan_status`."""
    talk = NOW - timedelta(days=10)
    played = [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=3)}]
    item = {"applied": ALL_KEPT, "repeated": ALL_MISSED,
            "still": {"weeks": 2, "games_showed": "no_chance",
                      "this_week": {"chances": 0, "handled": 0, "missed": 0}}}[shown]
    counts = (3, 3, 0) if shown == "applied" else (2, 0, 2) if shown == "repeated" else (0, 0, 0)
    events = [_advice(talk), _check(NOW - timedelta(days=2), ["g5"], *counts)]
    plan_rows = []
    if plan_status:
        verdict = {"status": plan_status, **({"replaced": True} if replaced else {})}
        plan_rows = [{"user_id": "u1", "week_start": WEEK_START, "step_key": plan_step,
                      "previous_step_key": plan_step, "verdict": verdict}]
    db = _Db([_topic(topic, events, talk)], played, plan_rows)
    was = cr.week_carry
    cr.week_carry = lambda *_a, **_k: {"carry": [{"key": topic, "postponed": False, **item}]}
    try:
        line = asyncio.run(h3.week_line(db, "u1", now=NOW))
    finally:
        cr.week_carry = was
    card = ppw.verdict_words(plan_rows[0]) if plan_rows else None
    return line, card


CROSS_TOPIC = []                   # pairs about two topics; printed by the render script
KEPT = ppw.VERDICT_WORDS["kept"]
NOT_YET = ppw.VERDICT_WORDS["not_yet"]


def _opposite(line, card):
    """The two lines point opposite ways (same topic is the caller's test)."""
    line, card = line or "", card or ""
    came_back = "came back" in line
    better = "going better" in line
    return (came_back and card == KEPT) or (better and card in (NOT_YET, ppw.HABIT_TOO_FEW_WORDS,
                                                                 ppw.VERDICT_WORDS["no_chance"]))


def test_every_pair_on_one_page():
    """Both lines as Home 3 shows them (week line above, plan card's last
    week below), for every pair of week-line kind and card verdict."""
    seen = []
    for shown in ("applied", "repeated", "still"):
        for step in (STEP, KING_STEP, FORK_STEP, "opening:white:e4"):
            for status in (None, "kept", "not_yet", "no_chance"):
                for replaced in (False, True):
                    if replaced and status in (None, "kept"):
                        continue
                    topic = h3.plan_step_topic(step) or "piece_safety"
                    line, card = _week_line(shown, step, status, replaced, topic=topic)
                    seen.append((shown, step, status, replaced, line, card))
                    same = h3.plan_step_topic(step) == h3._game_topic(topic)
                    # "came back" next to "kept" never, whatever the topics.
                    assert not ("came back" in (line or "") and card == KEPT), (shown, step, status, line, card)
                    if same:
                        assert not _opposite(line, card), (shown, step, status, replaced, line, card)
                    else:
                        CROSS_TOPIC.append((shown, step, status, replaced, line, card))
    # Every pair that can clash was actually rendered, with both lines there.
    assert any(r[4] and "came back" in r[4] for r in seen)
    assert any(r[4] and "going better" in r[4] for r in seen)
    assert any(r[5] == KEPT for r in seen) and any(r[5] == NOT_YET for r in seen)


def test_the_clashing_pairs_fall_back_to_still_with_us():
    still = "Still with us from last week: keeping your pieces safe."
    assert _week_line("repeated", STEP, "kept")[0] is None          # first week: no fallback line
    assert _week_line("applied", STEP, "not_yet") == (still, NOT_YET)
    assert _week_line("applied", STEP, "no_chance") == (still, ppw.HABIT_TOO_FEW_WORDS)
    # They agree, or are about another topic: the week line stands.
    assert _week_line("applied", STEP, "kept")[0] == "Keeping your pieces safe is going better in your games this week."
    assert _week_line("repeated", STEP, "not_yet")[0] == "Keeping your pieces safe came back in your games this week."
    # "Came back" next to "kept" on another topic falls back too (one voice);
    # "came back" next to another topic's "not yet" stands.
    assert _week_line("repeated", KING_STEP, "kept")[0] is None      # first week: no fallback line
    assert _week_line("repeated", KING_STEP, "not_yet")[0] == "Keeping your pieces safe came back in your games this week."
    # A replaced step says nothing about last week's step: no clash.
    assert _week_line("applied", STEP, "not_yet", replaced=True)[0] == \
        "Keeping your pieces safe is going better in your games this week."


def test_the_king_and_tactic_steps_guard_their_own_topics():
    assert h3.plan_step_topic(KING_STEP) == "king_safety"
    assert h3.plan_step_topic(FORK_STEP) == "missed_tactic"
    assert h3.plan_step_topic("opening:white:e4") is None
    assert h3.plan_step_topic("knowledge:development") is None
    line, card = _week_line("repeated", KING_STEP, "kept", topic="king_safety")
    # The king step can never say "kept" (cannot count, 15 Dec).
    assert card == ppw.CANNOT_COUNT_WORDS and (line is None or "came back" not in line)
    line, card = _week_line("applied", FORK_STEP, "not_yet", topic="fork")
    assert card == NOT_YET and (line is None or "going better" not in line)


def test_an_unread_plan_card_gives_no_claim_either_way():
    class _BrokenPlan(_Db):
        def __getitem__(self, name):
            if name == ppw.COLLECTION:
                raise RuntimeError("down")
            return super().__getitem__(name)

    talk = NOW - timedelta(days=10)
    db = _BrokenPlan([_topic("piece_safety", [_advice(talk), _check(NOW - timedelta(days=2), ["g5"], 3, 3, 0)], talk)],
                     [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=3)}])
    was = cr.week_carry
    cr.week_carry = lambda *_a, **_k: {"carry": [{"key": "piece_safety", "postponed": False, **ALL_KEPT}]}
    try:
        assert asyncio.run(h3.week_line(db, "u1", now=NOW)) == "Still with us from last week: keeping your pieces safe."
    finally:
        cr.week_carry = was


def test_came_back_never_sits_next_to_kept_on_any_topic():
    """Week line about piece safety, card about another step: every pair."""
    weeks2 = dict(ALL_MISSED, weeks=2)
    for step in (KING_STEP, FORK_STEP, "opening:white:e4", "knowledge:development", STEP):
        shown = ppw.CANNOT_COUNT_WORDS if step == KING_STEP else KEPT    # the king step is never "kept"
        line, card = _week_line("repeated", step, "kept")
        assert card == shown and line is None, step
        was = ALL_MISSED.copy()
        ALL_MISSED.update(weeks2)
        try:
            line, card = _week_line("repeated", step, "kept")
        finally:
            ALL_MISSED.clear()
            ALL_MISSED.update(was)
        assert (line, card) == ("Still with us from last week: keeping your pieces safe.", shown), step
    # "Going better" next to another topic's "not yet" is two topics, left as is.
    assert "going better" in _week_line("applied", "opening:white:e4", "not_yet")[0]
