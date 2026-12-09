"""Real rating curves since a player joined.

The rules worth a test: the strip always carries its denominator, it never
leaks who the players are, and a gain is measured on one rating that the
player actually earned.
"""

import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import rating_journeys as rj  # noqa: E402


class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    def sort(self, *_a, **_k):
        return self

    def limit(self, n):
        self._rows = self._rows[:n]
        return self

    async def to_list(self, _n):
        return self._rows

    def __aiter__(self):
        async def gen():
            for r in self._rows:
                yield r

        return gen()


class _Users:
    def __init__(self, rows):
        self._rows = rows

    def find(self, *_a, **_k):
        return _Cursor(list(self._rows))


class _Games:
    def __init__(self, by_user):
        self._by_user = by_user

    def find(self, query, *_a, **_k):
        return _Cursor(list(self._by_user.get(query.get("user_id"), [])))


class _DB:
    def __init__(self, users, games):
        self.users = _Users(users)
        self.games = _Games(games)


def _ratings(values, platform="chess.com", time_control="rapid", **extra):
    return [
        {"user_rating": v, "platform": platform, "time_control": time_control, **extra}
        for v in values
    ]


def _one(games):
    """The strip for a single player with these games."""
    return asyncio.run(
        rj.build_rating_journeys(
            _DB([{"user_id": "u0", "created_at": "2026-01-01T00:00:00+00:00"}], {"u0": games})
        )
    )


def test_parses_a_string_created_at():
    """users.created_at is an ISO STRING and games.played_at_utc is a naive
    datetime. Treating the string as unparseable returned zero of
    everything, which has exactly the shape of a real finding."""
    got = rj._parse("2026-02-10T10:33:38.275473+00:00")
    assert isinstance(got, datetime)
    assert got.tzinfo is None          # comparable with a naive played_at_utc
    assert rj._parse(datetime(2026, 3, 1, tzinfo=timezone.utc)).tzinfo is None
    assert rj._parse(None) is None
    assert rj._parse("not a date") is None


def test_counts_the_fallers_as_well_as_the_risers():
    db = _DB(
        users=[{"user_id": f"u{i}", "created_at": "2026-01-01T00:00:00+00:00"} for i in range(3)],
        games={
            "u0": _ratings(list(range(1000, 1030))),   # up
            "u1": _ratings(list(range(1190, 1160, -1))),  # down
            "u2": _ratings([1101] * 30),               # flat
        },
    )
    out = asyncio.run(rj.build_rating_journeys(db))

    assert out["counts"]["measurable"] == 3
    assert out["counts"]["up"] == 1
    assert out["counts"]["down"] == 1
    assert out["counts"]["flat"] == 1


def test_a_player_with_too_few_games_is_counted_not_shown():
    db = _DB(
        users=[{"user_id": "u0", "created_at": "2026-01-01T00:00:00+00:00"}],
        games={"u0": _ratings([1000, 1100, 1200])},   # 3 < MIN_GAMES
    )
    out = asyncio.run(rj.build_rating_journeys(db))

    assert out["journeys"] == []
    assert out["counts"]["too_few_games"] == 1
    assert out["counts"]["measurable"] == 0


def test_it_returns_nothing_that_identifies_anybody():
    """A chess.com handle is public, but printing it beside our product
    name asserts this person uses ChessGuru. No consent field exists."""
    import json

    db = _DB(
        users=[{"user_id": "user_secret", "created_at": "2026-01-01T00:00:00+00:00"}],
        games={"user_secret": _ratings(list(range(900, 940)))},
    )
    out = asyncio.run(rj.build_rating_journeys(db))

    text = json.dumps(out)
    assert "user_secret" not in text
    for field in ["user_id", "username", "handle", "avatar", "name"]:
        assert field not in text


def test_the_curve_is_sampled_but_keeps_both_ends():
    db = _DB(
        users=[{"user_id": "u0", "created_at": "2026-01-01T00:00:00+00:00"}],
        games={"u0": _ratings(list(range(801, 1600)))},
    )
    out = asyncio.run(rj.build_rating_journeys(db))
    curve = out["journeys"][0]["curve"]

    assert len(curve) == rj.CURVE_POINTS
    assert curve[0] == 801
    assert curve[-1] == 1599
    assert out["journeys"][0]["delta"] == 798


def test_the_strip_is_capped_but_the_counts_are_not():
    db = _DB(
        users=[{"user_id": f"u{i}", "created_at": "2026-01-01T00:00:00+00:00"} for i in range(20)],
        games={f"u{i}": _ratings(list(range(1000, 1030 + i))) for i in range(20)},
    )
    out = asyncio.run(rj.build_rating_journeys(db))

    assert len(out["journeys"]) == rj.STRIP_SIZE
    assert out["counts"]["measurable"] == 20       # the denominator is everybody
    # biggest gain first
    deltas = [j["delta"] for j in out["journeys"]]
    assert deltas == sorted(deltas, reverse=True)


def test_two_sites_are_never_joined_into_one_gain():
    """The live page read +855 for a curve that swung 1271, 1658, 1311, 1734:
    two ratings on two scales, drawn as one line."""
    mixed = []
    for i in range(30):
        mixed += _ratings([1300 + i], platform="chess.com", time_control="rapid")
        mixed += _ratings([1700 + i], platform="lichess", time_control="rapid")
    mixed += _ratings([1730], platform="lichess", time_control="rapid")
    out = _one(mixed)

    j = out["journeys"][0]
    assert (j["site"], j["speed"]) == ("lichess", "rapid")      # most games
    assert (j["start"], j["end"], j["games"]) == (1700, 1730, 31)
    assert min(j["curve"]) >= 1700


def test_two_time_controls_are_never_joined_into_one_gain():
    out = _one(_ratings([114] * 12, time_control="blitz")
               + _ratings(range(713, 743), time_control="1800"))

    j = out["journeys"][0]
    assert (j["speed"], j["start"], j["end"]) == ("classical", 713, 742)


def test_two_usernames_are_never_joined_into_one_gain():
    out = _one(_ratings([901] * 12, username="first")
               + _ratings(range(1450, 1480), username="Second"))

    assert out["journeys"][0]["start"] == 1450


def test_the_pool_is_the_one_played_most_not_the_one_that_gained_most():
    out = _one(_ratings(range(1300, 1270, -1), time_control="rapid")
               + _ratings(range(1010, 1030), time_control="blitz"))

    assert out["journeys"] == []              # they went down where they play
    assert out["counts"]["down"] == 1


def test_a_start_the_site_assigned_is_not_a_start():
    """The +1215: Chess.com's 800 for a new account, then 1939."""
    out = _one(_ratings([800, 1939, 1976] + [1980] * 20))

    assert out["journeys"] == []
    assert out["counts"]["placeholder_start"] == 1
    assert out["counts"]["measurable"] == 0
    assert _one(_ratings([1500] + [1510] * 20, platform="lichess"))["journeys"] == []


def test_a_rating_still_settling_is_not_a_start_either():
    """Chess.com reports the rating AFTER the game, so the placeholder itself
    may never be seen. The hundred-point steps that follow it are."""
    out = _one(_ratings([963, 1104, 1190, 1260] + [1300 + i for i in range(30)]))

    assert out["journeys"] == []
    assert out["counts"]["placeholder_start"] == 1


def test_a_settled_player_is_kept():
    out = _one(_ratings([1004, 1012, 1003, 1030, 1021, 1060, 1052, 1070, 1061, 1080, 1290]))

    assert out["counts"]["placeholder_start"] == 0
    assert out["journeys"][0]["delta"] == 286


def test_a_game_whose_scale_is_unknown_is_never_used():
    out = _one(_ratings(range(1000, 1030), platform="coach", time_control="untimed")
               + _ratings(range(1000, 1030), time_control=""))

    assert out["journeys"] == []
    assert out["counts"]["too_few_games"] == 1


def test_only_gains_are_called_gains():
    """The page introduces these cards as the biggest gains."""
    assert _one(_ratings([1101] * 30))["journeys"] == []


def test_the_number_we_withdrew_is_not_served_from_the_cache():
    """A stale value is served before it is replaced, so the old one has to
    be stored somewhere this build does not look."""
    assert rj.CACHE_ID != "rating_journeys.v1"
