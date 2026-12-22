"""Lock the trait card to its rules.

Three of these are Mohit's standing instructions rather than mechanics: no
number ever reaches the student, the student is never called a name, and the
card says nothing at all rather than something thin.

The bar itself (30% on, 20% off) is Mohit's call of 22 Dec 2026 and is
asserted here so a later edit cannot quietly move it.
"""
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from services.behavioural_stats import (  # noqa: E402
    IMPULSE_SECONDS,
    MISTAKE_CP,
    behavioural_stats,
)
from services.player_trait_card import (  # noqa: E402
    FAST_MISTAKE_SHARE,
    KEEP_UNTIL,
    MIN_GAMES,
    MIN_MISTAKES,
    MIN_TIMED_MOVES,
    SHOW_AT,
    band_for,
    fast_moves,
    shows_card,
    trait_card,
    trait_counts,
)


def _obs(n, *, fast, mistake=False, game="g1", ply=1):
    """n observations, all fast or all slow, optionally all mistakes."""
    return [{
        "game_id": game,
        "ply": ply + i,
        "move_number": 1 + (ply + i) // 2,
        "move_san": "Nf3",
        "fen_before": "startpos",
        "time_spent_seconds": 1.0 if fast else 30.0,
        "cp_loss": MISTAKE_CP + 50 if mistake else 0,
    } for i in range(n)]


def _window(fast_moves_n, slow_moves_n, *, games=MIN_GAMES, mistakes=0,
            fast_mistakes=0):
    """A believable window: the right number of games, and enough timed moves."""
    rows = []
    for g in range(games):
        rows += _obs(max(1, fast_moves_n // games), fast=True, game=f"g{g}")
        rows += _obs(max(1, slow_moves_n // games), fast=False, game=f"g{g}")
    rows += _obs(fast_mistakes, fast=True, mistake=True, game="g0", ply=500)
    rows += _obs(max(0, mistakes - fast_mistakes), fast=False, mistake=True,
                 game="g0", ply=900)
    return rows


def _card(rows, *, showing=False):
    stats = behavioural_stats(rows)
    return trait_card(stats["impulse_rate"], trait_counts(rows), showing=showing)


# --------------------------------------------------------------------------
# Mohit's standing instructions
# --------------------------------------------------------------------------

def test_no_digit_ever_reaches_the_student():
    """No number in any rendered string. A percentage turns coaching into a
    report card; the audience is 600-1500."""
    seen = 0
    for fast, slow in ((200, 100), (300, 60), (160, 300)):
        card = _card(_window(fast, slow, mistakes=40, fast_mistakes=30))
        if card is None:
            continue
        seen += 1
        for line in card["lines"] + [card["text"], card["headline"]]:
            assert not re.search(r"\d", line), line
            assert "%" not in line, line
    assert seen >= 2, "fixtures produced too few cards to prove anything"


def test_the_student_is_never_called_a_name():
    """'You move fast', never 'you are impatient'. The coach names what they
    did, never what they are (Mohit, 15 Dec)."""
    banned = ("impatient", "impulsive", "reckless", "careless", "lazy",
              "you are a", "you're a")
    for fast, slow in ((200, 100), (300, 60)):
        card = _card(_window(fast, slow, mistakes=40, fast_mistakes=30))
        assert card is not None
        low = card["text"].lower()
        for word in banned:
            assert word not in low, (word, card["text"])


def test_words_stay_simple():
    """Short sentences, common words. Same caps as the punish-rate line."""
    for fast, slow in ((200, 100), (300, 60)):
        card = _card(_window(fast, slow, mistakes=40, fast_mistakes=30))
        assert card is not None
        for line in card["lines"]:
            for sentence in [s for s in re.split(r"[.!?]", line) if s.strip()]:
                words = sentence.split()
                assert len(words) <= 12, (len(words), sentence)
                for word in words:
                    assert len(word.strip(",;:")) <= 10, (word, sentence)


# --------------------------------------------------------------------------
# The bar Mohit set on 22 Dec
# --------------------------------------------------------------------------

def test_the_bar_is_the_one_mohit_set():
    assert (SHOW_AT, KEEP_UNTIL) == (0.30, 0.20)
    assert MIN_GAMES == 10


def test_a_student_below_the_bar_gets_nothing():
    """The badge lesson: a card everyone gets says nothing."""
    assert _card(_window(60, 400)) is None          # ~13%, well under
    assert _card(_window(100, 400)) is None         # ~20%, under SHOW_AT


def test_the_card_does_not_flicker():
    """The whole point of two lines. A student between the lines keeps the
    card if they had it and does not gain it if they did not."""
    between = _window(130, 400)                     # ~25%: between the lines
    rate = behavioural_stats(between)["impulse_rate"]
    assert KEEP_UNTIL <= rate < SHOW_AT, rate
    assert shows_card(rate, showing=True) is True
    assert shows_card(rate, showing=False) is False
    assert _card(between, showing=True) is not None
    assert _card(between, showing=False) is None


def test_really_slowing_down_takes_the_card_away():
    slow = _window(40, 400)
    rate = behavioural_stats(slow)["impulse_rate"]
    assert rate < KEEP_UNTIL, rate
    assert _card(slow, showing=True) is None


# --------------------------------------------------------------------------
# Thin evidence is answered with silence, not a softer card
# --------------------------------------------------------------------------

def test_too_few_games_says_nothing():
    rows = _window(300, 60, games=3)
    assert trait_counts(rows)["games"] < MIN_GAMES
    assert _card(rows) is None


def test_too_few_timed_moves_says_nothing():
    """A part-loaded window can show a wild rate off a handful of moves."""
    rows = _obs(20, fast=True)
    for i in range(MIN_GAMES):               # enough games, far too few moves
        rows += _obs(1, fast=True, game=f"g{i}")
    counts = trait_counts(rows)
    assert counts["games"] >= MIN_GAMES
    assert counts["timed_moves"] < MIN_TIMED_MOVES
    assert trait_card(0.9, counts) is None


def test_no_rate_at_all_says_nothing():
    assert trait_card(None, {"games": 20, "timed_moves": 900}) is None


# --------------------------------------------------------------------------
# The mistake sentence has to earn its place
# --------------------------------------------------------------------------

def test_the_mistake_line_is_left_out_when_the_games_do_not_carry_it():
    """Ten of eleven cohort students are nowhere near 'most', and one who
    clears the speed bar sits at one in ten. So this sentence is gated."""
    card = _card(_window(300, 60, mistakes=40, fast_mistakes=4))   # 10%
    assert card is not None
    assert card["mistake_share"] < FAST_MISTAKE_SHARE
    assert not any("mistake" in line.lower() for line in card["lines"])


def test_the_mistake_line_appears_when_it_is_true():
    card = _card(_window(300, 60, mistakes=40, fast_mistakes=30))   # 75%
    assert card is not None
    assert any("mistake" in line.lower() for line in card["lines"])


def test_too_few_mistakes_to_judge_leaves_the_line_out():
    card = _card(_window(300, 60, mistakes=4, fast_mistakes=4))     # 100% of 4
    assert card is not None
    assert card["mistake_share"] == 1.0
    assert int(MIN_MISTAKES) > 4
    assert not any("mistake" in line.lower() for line in card["lines"])


# --------------------------------------------------------------------------
# The claim is checkable
# --------------------------------------------------------------------------

def test_show_me_the_moves_returns_only_fast_moves_mistakes_first():
    rows = _window(300, 60, mistakes=40, fast_mistakes=30)
    moves = fast_moves(rows)
    assert moves, "a card with no moves behind it is not checkable"
    for m in moves:
        assert m["seconds"] <= IMPULSE_SECONDS, m
    flags = [m["was_mistake"] for m in moves]
    assert flags == sorted(flags, reverse=True), "mistakes must come first"


# --------------------------------------------------------------------------
# What is remembered between visits
# --------------------------------------------------------------------------

def test_state_is_read_from_the_events_the_store_already_keeps():
    from services.player_trait_card import state_of_topic
    assert state_of_topic(None) == {"showing": False, "dismissed": False}
    assert state_of_topic({"events": [{"type": "presented"}]})["showing"] is True
    # "That's not me" takes it off screen AND is remembered.
    waved = state_of_topic({"events": [{"type": "presented"},
                                       {"type": "dismissed"}]})
    assert waved == {"showing": False, "dismissed": True}


def test_not_me_is_recorded_as_an_event_the_store_already_knows():
    """No new event type, so the shared coach-memory vocabulary is untouched."""
    from services.coaching_relationship import EVENT_TYPES, valid_topic
    from services.player_trait_card import DISMISSED, TOPIC_KEY
    assert DISMISSED in EVENT_TYPES
    assert "presented" in EVENT_TYPES
    assert valid_topic(TOPIC_KEY), TOPIC_KEY


def test_a_waved_away_card_never_comes_back():
    import asyncio

    from services.player_trait_card import TOPIC_KEY, card_for

    class _Coll:
        def __init__(self, doc=None): self.doc = doc
        async def find_one(self, *a, **k): return self.doc

    class _DB:
        def __init__(self, doc): self._doc = doc
        def __getitem__(self, name): return _Coll(self._doc)

    db = _DB({"topic_key": TOPIC_KEY,
              "events": [{"type": "presented"}, {"type": "dismissed"}]})
    # No games are read at all once it is dismissed, so a db with no games
    # collection at all is the proof: it returned before touching them.
    assert asyncio.run(card_for(db, "u1")) is None


def test_bands_differ_and_both_are_spoken():
    assert band_for(0.35) == "fast"
    assert band_for(0.60) == "very_fast"
    a = _card(_window(160, 300, mistakes=40, fast_mistakes=30))
    b = _card(_window(380, 40, mistakes=40, fast_mistakes=30))
    assert a is not None and b is not None
    assert a["band"] != b["band"]
    assert a["text"] != b["text"]
