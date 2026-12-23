"""Home's move talk follows coach memory's method, and Home 3 says in one line
what carries over from last week (coordinator, 14 Dec: method and week words).

Methods (services/home_two_student): explain_idea says the rule before the
board; own_game_positions says he finds it in puzzles, asks without the rule
and ends only on a game; play_out_the_line always plays the better line after
his answer, or explains the idea when no line is proved; decision_talk asks
about his plan; training_game says how often we have looked at this, from
coach memory, and ends only on a game.

Week (services/home_three.week_line): "going better" only when this week's
own games (coach memory's `this_week`) kept every chance and were played after
the topic's last talk; otherwise the "still with us" line.
"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import coaching_relationship as cr  # noqa: E402
from services import home_three as h3  # noqa: E402
from services import home_two_student as h2  # noqa: E402
from services import progress_two as p2  # noqa: E402

DAY = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
FEN = "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
GAME = {"game_id": "g1", "user_color": "white", "played_at_utc": DAY, "platform": "lichess"}
ROW = {"game_id": "g1", "ply": 7, "move_number": 4, "color": "white", "fen_before": FEN,
       "move_uci": "f3e5", "missed_pattern": "piece_safety", "subtype": "simple_hang",
       "severity": "critical", "cp_loss": 300}
REASON = {"kind": "better", "said": "d3 was better.", "best_san": "d3", "best_uci": "d2d3",
          "line": ["d3"], "arrows": [], "habit": ""}
# The same reason with what the better move does, proved (moment_reason.better_why).
WHY = {**REASON, "better_why": "it guards the pawn on e4"}


def _one(method=None, **more):
    one = p2.moments_from([GAME], [ROW], most=1, order="age")[0]
    return {**one, "method": method, **more}


def _said(turns):
    return " ".join(line for t in turns if t["kind"] == "say" for line in t["lines"])


def _reply(one, choice="missed"):
    return h2._reply(one, {"turn_id": h2.ASK, "choice": choice})


def _ends_only_on_a_game(turns):
    last = turns[-1]
    return last["kind"] == "ask" and [c["id"] for c in last["choices"]] == ["play"]


# -- the methods -----------------------------------------------------------
def test_no_method_is_the_talk_as_it_was():
    plain = _one()
    assert h2.turns_for(plain) == h2.turns_for({**plain, "method": "something_else"})
    assert _reply(plain) == h2.reply_turns(plain, "missed", "")


def test_explain_idea_says_the_rule_before_the_board():
    turns = h2.turns_for(_one("explain_idea"))
    ids = [t["id"] for t in turns]
    assert ids.index(h2.METHOD_IDEA) < ids.index("s1")
    idea = turns[ids.index(h2.METHOD_IDEA)]
    assert idea["lines"] == ["Before we look at your game, here is the idea.",
                             h2.habit(_one("explain_idea"))]


def test_own_game_positions_opens_on_his_games_and_never_on_the_rule():
    one = _one("own_game_positions", reason=REASON)
    opening = h2.turns_for(one)
    assert opening[0]["lines"][1] == (
        "You have got this right on your own before. "
        "In your games it still slips, so let us look at yours.")
    # It may have been a game with the coach, not a puzzle: never claim one.
    assert "puzzle" not in opening[0]["lines"][1]
    assert h2.METHOD_IDEA not in [t["id"] for t in opening]
    ask = next(t for t in opening if t["id"] == h2.ASK)
    assert ask["text"] == "When you played Nxe5, what were you looking at?"
    turns = _reply(one)
    # Nothing else in this reply says why (the better move is not proved to do
    # anything), so the rule stays: never a reply with no teaching (22 Dec).
    assert h2.habit(one) in _said(turns)
    assert h2.LESSON not in [t["id"] for t in turns]
    assert _ends_only_on_a_game(turns)
    # With the better move's proved why said, the rule he knows is not said again.
    why = _one("own_game_positions", reason=WHY)
    turns = _reply(why)
    assert "d3 was better: it guards the pawn on e4." in _said(turns)
    assert h2.habit(why) not in _said(turns)
    assert _ends_only_on_a_game(turns)


def test_play_out_the_line_always_plays_the_better_line_after_his_answer():
    one = _one("play_out_the_line", reason=REASON)
    for choice in ("missed", "unsure", "plan"):
        turns = _reply(one, choice)
        lesson = [t for t in turns if t["id"] == h2.LESSON]
        assert len(lesson) == 1, choice
        assert lesson[0]["arrows"] == [["d2", "d3", "green"]]
        # The board shows it; the coach does not say it again.
        assert "d3 was better." not in _said(turns), choice


def test_play_out_the_line_with_no_proved_line_explains_the_idea():
    one = _one("play_out_the_line")
    assert h2.method_of(one) == "explain_idea"
    assert h2.METHOD_IDEA in [t["id"] for t in h2.turns_for(one)]


def test_decision_talk_asks_about_his_plan_and_offers_plans():
    ask = next(t for t in h2.turns_for(_one("decision_talk")) if t["id"] == h2.ASK)
    assert ask["text"] == "When you played Nxe5, what was your plan?"
    assert [c["label"] for c in ask["choices"]] == ["I was taking their pawn", "I am not sure"]
    # His tapped plan comes back in his words.
    turns = _reply(_one("decision_talk"), "aim_take")
    assert turns[0]["said"] == "I was taking their pawn"


def test_training_game_says_how_often_and_ends_only_on_a_game():
    for before, words in ((2, "We have looked at this twice."),
                          (3, "We have looked at this three times."),
                          (0, "We have looked at this before."),
                          (None, "We have looked at this before.")):
        one = _one("training_game", talked_before=before)
        turns = _reply(one)
        assert f"{words} This time, let us try it in a game." in _said(turns)
        # No other why in this reply: the rule stays (22 Dec).
        assert h2.habit(one) in _said(turns)
        assert _ends_only_on_a_game(turns)
        why = _one("training_game", talked_before=before, reason=WHY)
        turns = _reply(why)
        assert "d3 was better: it guards the pawn on e4." in _said(turns)
        assert h2.habit(why) not in _said(turns)
        assert _said(turns).endswith(f"{words} This time, let us try it in a game.")


def test_the_count_is_said_in_words_never_digits():
    assert h2.looked_before(1) == "We have looked at this once."
    assert h2.looked_before(10) == "We have looked at this ten times."
    assert h2.looked_before(14) == "We have looked at this many times."
    assert not any(ch.isdigit() for n in range(0, 20) for ch in h2.looked_before(n))


# -- the method and the count come from coach memory -----------------------
class _Topics:
    def __init__(self, docs):
        self.docs = docs

    async def find_one(self, query, *_a, **_k):
        return next((d for d in self.docs if d.get("topic_key") == query.get("topic_key")), None)

    def find(self, query, *_a, **_k):
        rows = [d for d in self.docs if d.get("user_id") == query.get("user_id")]

        class _C:
            async def to_list(self, length=None):
                return rows
        return _C()


class _Games:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, *_a, **_k):
        ids = set(query["game_id"]["$in"])
        rows = [r for r in self.rows if r["game_id"] in ids]

        class _C:
            async def to_list(self, length=None):
                return rows
        return _C()


class _PlanWeeks:
    """player_plan_weeks: the plan card's week row (one per week)."""
    def __init__(self, rows=()):
        self.rows = list(rows)

    async def find_one(self, query, *_a, **_k):
        return next((r for r in self.rows if r.get("user_id") == query.get("user_id")
                     and r.get("week_start") == query.get("week_start")), None)


class _Db:
    def __init__(self, topics, games=(), plan_weeks=()):
        self.coaching_topics = _Topics(topics)
        self.games = _Games(list(games))
        self.player_plan_weeks = _PlanWeeks(plan_weeks)

    def __getitem__(self, name):
        return getattr(self, name)


def test_memory_of_move_reads_the_method_and_counts_other_talks():
    events = [
        {"type": "discussed", "ref": {"kind": "game", "id": "g0:5"}},
        {"type": "discussed", "ref": {"kind": "game", "id": "g0:5"}},
        {"type": "discussed", "ref": {"kind": "game", "id": "g2:9"}},
        {"type": "discussed", "ref": {"kind": "game", "id": "g1:7"}},
        {"type": "selected", "method": "explain_idea", "ref": {"kind": "game", "id": "g1:7"}},
        {"type": "selected", "method": "training_game", "ref": {"kind": "game", "id": "g1:7"}},
    ]
    db = _Db([{"user_id": "u1", "topic_key": "piece_safety", "events": events}])
    assert asyncio.run(h2.memory_of_move(db, "u1", "g1", 7, "piece_safety")) == ("training_game", 2)
    assert asyncio.run(h2.memory_of_move(db, "u1", "g1", 7, "king_safety")) == (None, 0)


# -- the week line on Home 3 -----------------------------------------------
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def _topic(key, events, since):
    return {"user_id": "u1", "topic_key": key, "events": events,
            "watch": {"since": since}, "state": "monitoring"}


def _advice(at):
    return {"type": "advice_given", "at": at, "surface": "home_2"}


def _check(at, games, chances=1, handled=1, missed=0):
    """One watch check, as coach memory writes it (b69b1c5c2)."""
    return {"type": "reassessed", "at": at, "surface": "watch", "games": games,
            "counts": {"new_chances": chances, "new_handled": handled, "new_missed": missed}}


def _line(events, since, games=(), item=None):
    """The week line. `item` stands in for coach memory's carry item in its
    new shape (this_week, games_showed); without it the real week_carry
    reads the events."""
    db = _Db([_topic("piece_safety", events, since)], games)
    if item is None:
        return asyncio.run(h3.week_line(db, "u1", now=NOW))
    was = cr.week_carry
    cr.week_carry = lambda *_a, **_k: {"carry": [{"key": "piece_safety", "postponed": False, **item}]}
    try:
        return asyncio.run(h3.week_line(db, "u1", now=NOW))
    finally:
        cr.week_carry = was


ALL_KEPT = {"weeks": 2, "games_showed": "applied", "this_week": {"chances": 3, "handled": 3, "missed": 0}}
ALL_MISSED = {"weeks": 1, "games_showed": "repeated", "this_week": {"chances": 2, "handled": 0, "missed": 2}}


def test_nothing_carried_means_no_line():
    assert asyncio.run(h3.week_line(_Db([]), "u1", now=NOW)) is None


def test_two_weeks_on_a_topic_is_still_with_us():
    start = NOW - timedelta(days=10)
    assert _line([_advice(start)], start) == "Still with us from last week: keeping your pieces safe."


def test_the_first_week_with_nothing_shown_says_nothing():
    start = NOW - timedelta(days=2)
    assert _line([_advice(start)], start) is None


def test_going_better_when_this_weeks_games_were_all_kept_after_the_last_talk():
    talk = NOW - timedelta(days=10)
    played = [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=3)}]
    events = [_advice(talk), _check(NOW - timedelta(days=2), ["g5"])]
    assert _line(events, talk, played, ALL_KEPT) == (
        "Keeping your pieces safe is going better in your games this week.")


def test_games_from_before_the_last_talk_give_the_still_with_us_line():
    talk = NOW - timedelta(days=10)
    played = [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=6)}]
    events = [_advice(talk), _check(NOW - timedelta(days=5), ["g5"]),
              {"type": "discussed", "at": NOW - timedelta(days=4), "ref": {"kind": "game", "id": "g5:20"}}]
    assert _line(events, talk, played, ALL_KEPT) == "Still with us from last week: keeping your pieces safe."


def test_a_check_older_than_a_week_is_not_this_weeks_games():
    talk = NOW - timedelta(days=20)
    played = [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=12)}]
    events = [_advice(talk), _check(NOW - timedelta(days=11), ["g5"])]
    assert _line(events, talk, played, ALL_KEPT) == "Still with us from last week: keeping your pieces safe."


def test_a_topic_whose_chances_were_all_missed_came_back():
    talk = NOW - timedelta(days=3)
    played = [{"game_id": "g6", "played_at_utc": NOW - timedelta(days=1)}]
    events = [_advice(talk), _check(NOW - timedelta(hours=20), ["g6"], 2, 0, 2)]
    assert _line(events, talk, played, ALL_MISSED) == (
        "Keeping your pieces safe came back in your games this week.")


def test_a_mixed_week_or_no_chance_is_never_going_better():
    talk = NOW - timedelta(days=10)
    played = [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=3)}]
    events = [_advice(talk), _check(NOW - timedelta(days=2), ["g5"], 2, 1, 1)]
    for shown, week in (("mixed", {"chances": 2, "handled": 1, "missed": 1}),
                        ("no_chance", {"chances": 0, "handled": 0, "missed": 0})):
        item = {"weeks": 2, "games_showed": shown, "this_week": week}
        assert _line(events, talk, played, item) == "Still with us from last week: keeping your pieces safe."


def test_one_kept_chance_is_not_going_better_and_one_miss_is_not_came_back():
    talk = NOW - timedelta(days=10)
    played = [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=3)}]
    events = [_advice(talk), _check(NOW - timedelta(days=2), ["g5"])]
    still = "Still with us from last week: keeping your pieces safe."
    for chances in (1, 2):
        kept = {"weeks": 2, "games_showed": "applied",
                "this_week": {"chances": chances, "handled": chances, "missed": 0}}
        assert _line(events, talk, played, kept) == still
    one_miss = {"weeks": 2, "games_showed": "repeated", "this_week": {"chances": 1, "handled": 0, "missed": 1}}
    assert _line(events, talk, played, one_miss) == still


def test_the_old_verdict_applied_does_not_say_going_better():
    """Coach-memory window, 14 Dec: the watch writes "applied" when ANY chance
    since the advice was kept, so a week of misses still said it. Without
    this week's own counts there is no "going better"."""
    talk = NOW - timedelta(days=10)
    played = [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=3)}]
    events = [_advice(talk),
              {"type": "reassessed", "at": NOW - timedelta(days=2), "games": ["g5"],
               "counts": {"chances": 6, "handled": 1, "missed": 5}},
              {"type": "applied", "at": NOW - timedelta(days=2), "games": ["g5"]},
              {"type": "repeated", "at": NOW - timedelta(days=2), "games": ["g5"]}]
    assert _line(events, talk, played) == "Still with us from last week: keeping your pieces safe."
    assert _line(events, talk, played, {"weeks": 2, "games_showed": "applied", "this_week": None}) == (
        "Still with us from last week: keeping your pieces safe.")


def test_the_week_line_has_no_digits_and_never_says_the_coaching_did_it():
    talk = NOW - timedelta(days=10)
    played = [{"game_id": "g5", "played_at_utc": NOW - timedelta(days=3)}]
    line = _line([_advice(talk), _check(NOW - timedelta(days=2), ["g5"])], talk, played, ALL_KEPT)
    assert not any(ch.isdigit() for ch in line)
    assert "because" not in line and "thanks" not in line.lower()


def test_a_broken_read_gives_no_line_not_an_error():
    class _Broken:
        def __getitem__(self, name):
            raise RuntimeError("down")
    assert asyncio.run(h3.week_line(_Broken(), "u1", now=NOW)) is None


def test_week_line_uses_coach_memory_names():
    assert h3.carry_title("piece_safety") == "Keeping your pieces safe"
    assert h3.carry_title("not_a_topic") is None
    assert cr.COLLECTION == "coaching_topics"
