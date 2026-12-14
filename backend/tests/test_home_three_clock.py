"""Home 3's "what to play" line: Home 1's signed words, only for a clock the
student still plays (coordinator, 14 Dec: their last 10 games)."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import home_three as h3  # noqa: E402
from services import play_advice as pa  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
ADVICE = {"clocks": ["3+2"], "instead": "5+3",
          "headline": "Your 3+2 games go badly, mostly on the clock.",
          "detail": "Your 5+3 games go better. Play 5+3 instead.", "measured": {}}


def _game(i, base, inc):
    return {"game_id": f"g{i}", "result": "1-0", "user_color": "white",
            "pgn": f'[TimeControl "{base}+{inc}"]\n\n1. e4 1-0',
            "played_at_utc": NOW - timedelta(days=i)}


def _recent(games, skipped=()):
    return h3.recent_clocks(pa.clock_rows(games, list(skipped)))


def test_a_clock_he_still_plays_gets_home_ones_words():
    recent = _recent([_game(i, 180, 2) for i in range(10)])
    assert recent == {"3+2"}
    assert h3.clock_for_now(ADVICE, recent) == {"headline": ADVICE["headline"], "detail": ADVICE["detail"]}


def test_a_clock_he_has_left_says_nothing():
    # Ten newest games at 5+3; the 3+2 games are older.
    games = [_game(i, 300, 3) for i in range(10)] + [_game(i, 180, 2) for i in range(10, 30)]
    assert h3.clock_for_now(ADVICE, _recent(games)) is None


def test_only_the_newest_ten_count():
    games = [_game(i, 300, 3) for i in range(9)] + [_game(9, 180, 2)] + [_game(10, 60, 0)]
    recent = _recent(games)
    assert recent == {"5+3", "3+2"}
    assert h3.clock_for_now(ADVICE, recent) is not None


def test_skipped_games_count_as_games_he_plays():
    skipped = [{"base_seconds": 180, "increment_seconds": 2, "result": "loss", "ending": "time",
                "rated": True, "played_at_utc": NOW - timedelta(hours=1)}]
    games = [_game(i, 300, 3) for i in range(1, 10)]
    assert "3+2" in _recent(games, skipped)


def test_no_advice_no_line():
    assert h3.clock_for_now(None, {"3+2"}) is None
    assert h3.clock_for_now({"headline": ""}, {"3+2"}) is None
