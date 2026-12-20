"""The clock panel speaks in words, never numbers (R148, Game Review 9F).

Mohit, 25 Sep: no numbers, ever, in anything a student reads. The time
profile keeps its numbers for tests; `words` is all the panel shows. This
file walks EVERY sentence the server can send, not one example. Cut-offs and
the cohort counts behind them: chessguru_tasks/FOUNDATION/m9/
time_profile_numbers_note.md.
"""
import itertools
import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services import time_management_service as tm  # noqa: E402
from tests.test_time_management_service import _game, _pgn, _slow_game  # noqa: E402

# Digits and number words: "one or two" is a number too (coordinator, 18 Dec).
NUMBER = re.compile(r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twice|dozen)\b", re.I)


def _shown(words):
    """Everything the panel renders: all of `words` except the link target."""
    moments = [{k: v for k, v in m.items() if k != "href"} for m in words.get("moments") or []]
    return json.dumps({**{k: v for k, v in words.items() if k != "moments"}, "moments": moments})


def test_no_sentence_in_any_table_has_a_digit():
    tables = [tm.FLAG_WORDS, tm.SAMPLE_WORDS, tm.PACE_WORDS, tm.LONG_THINK_WORDS,
              tm.THINK_LENGTH_WORDS, tm.WHERE_WORDS]
    for table in tables:
        for text in table.values():
            assert not NUMBER.search(text), text
    for text in (tm.NOT_ENOUGH_WORDS, tm.LONG_THINK_NOTE, tm.LONGEST_WORDS):
        assert not NUMBER.search(text), text


def test_every_combination_the_server_can_send_has_no_digit():
    seen = set()
    for flag, sample, pace, long_key, length, where in itertools.product(
            tm.FLAG_WORDS, tm.SAMPLE_WORDS, tm.PACE_WORDS, tm.LONG_THINK_WORDS,
            tm.THINK_LENGTH_WORDS, tm.WHERE_WORDS):
        text = " ".join([tm.FLAG_WORDS[flag], tm.SAMPLE_WORDS[sample], tm.PACE_WORDS[pace],
                         tm.LONG_THINK_WORDS[long_key], tm.LONG_THINK_NOTE,
                         tm.LONGEST_WORDS.format(length=tm.THINK_LENGTH_WORDS[length]),
                         tm.WHERE_WORDS[where]])
        assert not NUMBER.search(text)
        seen.add(text)
    assert len(seen) == 3 * 2 * 3 * 4 * 4 * 3


def test_random_profiles_never_show_a_digit_and_every_key_is_reached():
    rng = random.Random(148)
    reached = {"flag": set(), "pace": set(), "long": set(), "length": set(), "where": set()}
    for _ in range(3000):
        games = rng.randint(tm.MIN_GAMES_FOR_PROFILE, 60)
        timeouts = rng.randint(0, games)
        sample = timeouts or games
        with_long = rng.randint(0, sample)
        moments = [{"game_id": f"g{i}", "move_number": rng.randint(2, 90),
                    "seconds": rng.randint(60, 5000), "lost_on_time": rng.random() < .5}
                   for i in range(rng.randint(0, 10))]
        profile = {"timeout_losses": timeouts, "games_with_clock_data": games,
                   "sample": "timeout_losses" if timeouts else "all_games", "sample_size": sample,
                   "pct_clock_by_move_10": rng.uniform(0, 100), "pct_clock_by_move_20": rng.uniform(0, 100),
                   "games_with_long_think": with_long, "median_long_thinks": rng.randint(0, 9),
                   "worst_think_seconds": rng.randint(1, 5000), "burn_moments": moments}
        if profile["pct_clock_by_move_20"] < profile["pct_clock_by_move_10"]:
            profile["pct_clock_by_move_20"] = profile["pct_clock_by_move_10"]
        words = tm.time_profile_words(profile)
        assert not NUMBER.search(_shown(words)), words
        reached["flag"].add(tm.flag_key(timeouts, games))
        reached["pace"].add(tm.pace_key(profile["pct_clock_by_move_10"], profile["pct_clock_by_move_20"]))
        reached["long"].add(tm.long_think_key(with_long, sample, profile["median_long_thinks"]))
        reached["length"].add(tm.think_length(profile["worst_think_seconds"]))
        reached["where"].update(tm.where_in_game(m["move_number"]) for m in moments)
    assert reached["flag"] == set(tm.FLAG_WORDS) and reached["pace"] == set(tm.PACE_WORDS)
    assert reached["long"] == set(tm.LONG_THINK_WORDS) and reached["length"] == set(tm.THINK_LENGTH_WORDS)
    assert reached["where"] == set(tm.WHERE_WORDS)


def test_cut_offs_are_the_plain_meaning_of_the_words():
    assert tm.flag_key(0, 40) == "none" and tm.flag_key(1, 40) == "some"
    assert tm.flag_key(19, 40) == "some" and tm.flag_key(20, 40) == "many"     # half or more: many
    assert tm.pace_key(50, 50) == "later" and tm.pace_key(10, 50.1) == "middle"  # most = more than half
    assert tm.pace_key(50.1, 90) == "opening"
    assert tm.long_think_key(3, 8, 1) == "none" and tm.long_think_key(4, 8, 1) == "one"
    assert tm.long_think_key(4, 8, 2) == "few" and tm.long_think_key(8, 8, 3) == "many"
    assert tm.think_length(59) == "under_a_minute" and tm.think_length(60) == "over_a_minute"
    assert tm.think_length(179) == "over_a_minute" and tm.think_length(180) == "few_minutes"
    assert tm.think_length(599) == "few_minutes" and tm.think_length(600) == "many_minutes"
    assert tm.where_in_game(10) == "opening" and tm.where_in_game(11) == "middle"
    assert tm.where_in_game(30) == "middle" and tm.where_in_game(31) == "late"


def test_a_real_profile_carries_words_and_keeps_its_numbers():
    profile = tm.build_time_profile([_slow_game(f"g{i}") for i in range(tm.MIN_GAMES_FOR_PROFILE)])
    assert profile["worst_think_seconds"] == 120          # numbers stay in the reply
    words = profile["words"]
    assert words["summary"].startswith(tm.FLAG_WORDS["many"])
    assert words["longest"] == "Your longest think took a long time."
    assert words["long_thinks"] == tm.LONG_THINK_WORDS["one"] and words["long_thinks_note"]
    # The 120s drop is between the readings after own moves 2 and 3, so it is
    # move 3: the link opens that move on the game page.
    assert words["moments"][0] == {"where": "In the opening", "length": "a long time",
                                   "lost_on_time": True, "href": "/game/g0?move=3"}
    assert not NUMBER.search(_shown(words))


def test_not_enough_games_says_so_with_no_number():
    profile = tm.build_time_profile([_game(["0:15:00"] * 9, ["0:15:00"] * 9)])
    assert profile["eligible"] is False and profile["games_needed"] == tm.MIN_GAMES_FOR_PROFILE
    assert profile["words"] == {"not_enough": tm.NOT_ENOUGH_WORDS}


def test_the_increment_comes_from_the_pgn_tag_not_the_category():
    # Stored time_control is the category ("rapid") for most games; the tag
    # holds 900+10. Each drop of 5s with +10 back is 15s spent, not 5s.
    w = ["0:15:00"] + ["0:14:55", "0:14:50", "0:14:45", "0:14:40", "0:14:35", "0:14:30",
                       "0:14:25", "0:14:20", "0:14:15"]
    game = _game(w, ["0:15:00"] * len(w), tc="rapid")
    game["pgn"] = '[TimeControl "900+10"]\n' + game["pgn"]
    s = tm.summarise_game(game)
    assert s["seconds_used"] == 15 * 9


def test_a_daily_game_is_not_read_as_a_think():
    w = ["0:15:00", "0:14:55", "0:12:55", "0:12:50", "0:12:45", "0:12:40",
         "0:12:35", "0:12:30", "0:12:25", "0:12:20", "0:12:15"]
    game = _game(w, ["0:15:00"] * len(w), tc="daily")
    game["pgn"] = '[TimeControl "1/86400"]\n' + _pgn(w, ["0:15:00"] * len(w))
    assert tm.summarise_game(game) is None
    assert tm.summarise_game(_game(w, ["0:15:00"] * len(w))) is not None   # same clocks, a timed game
