"""The eleven EPISODE rows: they answer, at the right scope, with a
denominator that is the games where the question arises.

WHY THEY WERE SILENT. All eleven are defined in
data/conditioned_rate_definitions.py with status="EPISODE" and with no
slice_key and no metric_key, and the conditioned-rate registration loop
skips any row missing either. The catalogue recorded the blocker as
"needs an adapter registration", which understated it: an episode
question is not a slice-against-baseline rate, so the existing adapter
could never have served them.

WHY NOT scope="game". DetectorSpec accepts that scope and the bus has
no run_game_detectors, so a game-scope row would count as registered
and be unable to answer -- the same trap that kept CG-08-21 silent all
along. They are registered at player scope, where a runner exists.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import detector_catalogue                        # noqa: E402,F401
from services.behaviour_conditioned_rate import (              # noqa: E402
    GameFacts, MoveFacts, PlayerData)
from services.detector_bus import (PlayerContext,              # noqa: E402
                                   registry, run_player_detectors)
from services.detector_episode_rows import (MIN_GAMES,         # noqa: E402
                                            _episodes_for)
from services.game_evaluation_episodes import (BALANCED,       # noqa: E402
                                               LOSING, WINNING)

ROWS = ["CG-03-12", "CG-03-14", "CG-19-01", "CG-19-06", "CG-19-07",
        "CG-19-08", "CG-19-09", "CG-19-10", "CG-19-11", "CG-19-13",
        "CG-19-14", "CG-19-16"]


def _game(pd, gid, evals, *, colour="white", result="win",
          termination="normal", cp=0.0):
    """One game: a player-relative evaluation per decision of his."""
    pd.games[gid] = GameFacts(
        game_id=gid, time_control="blitz", result=result,
        user_color=colour, termination=termination,
        won=(result == "win"), lost=(result == "loss"))
    for i, ev in enumerate(evals):
        pd.moves.append(MoveFacts(game_id=gid, move_number=i + 1,
                                  eval_before=ev, cp_loss=cp))


def _run(pd, only=None):
    return run_player_detectors(
        PlayerContext(user_id="t", player_data=pd), only=only or ROWS)


# ---------------------------------------------------------------------------
# registration
# ---------------------------------------------------------------------------

def test_all_twelve_are_registered_at_player_scope():
    reg = registry()
    for did in ROWS:
        assert did in reg, did
        assert reg[did].scope == "player", did
        assert reg[did].quality_id.startswith("episode:"), did


def test_none_of_them_is_registered_at_game_scope():
    """There is no run_game_detectors on the bus, so a game-scope row
    would be registered and unable to answer."""
    reg = registry()
    assert not [d for d, s in reg.items() if s.scope == "game"]


# ---------------------------------------------------------------------------
# the sign convention, which crossed two different ones
# ---------------------------------------------------------------------------

def test_a_black_game_is_not_sign_flipped():
    """THE REGRESSION.

    `game_evaluation_episodes.from_moves` takes STORED move_evaluations
    rows, whose eval_before is white-relative, and flips for black.
    PlayerData is a different object: behaviour_conditioned_rate, which
    owns MoveFacts, tests `eval_before >= 300` for winning with no flip.
    Routing PlayerData through from_moves double-flipped every black
    game, turning his winning positions into losing ones.

    Here the same winning numbers are given to a BLACK game, and the
    established state must still be winning.
    """
    pd = PlayerData(user_id="t")
    _game(pd, "g1", [600, 650, 700, 720], colour="black", result="win")
    pairs = _episodes_for(pd)
    assert len(pairs) == 1
    _, eps = pairs[0]
    assert eps.reached(WINNING), eps.states
    assert not eps.reached(LOSING)


def test_a_white_game_reads_the_same_way():
    pd = PlayerData(user_id="t")
    _game(pd, "g1", [600, 650, 700, 720], colour="white", result="win")
    _, eps = _episodes_for(pd)[0]
    assert eps.reached(WINNING)


# ---------------------------------------------------------------------------
# the denominator is the games where the question arises
# ---------------------------------------------------------------------------

def test_a_thin_denominator_reports_its_size_instead_of_a_rate():
    """A rate over two games is not a measurement, and saying so is the
    answer. The row returns the count and what it needed."""
    pd = PlayerData(user_id="t")
    for i in range(2):
        _game(pd, "w%d" % i, [600, 650, 700], result="win")
    for i in range(6):
        _game(pd, "q%d" % i, [0, 10, 20], result="draw")
    got = (_run(pd, ["CG-19-01"])["fired"] or {}).get("CG-19-01")
    assert got and got["insufficient_evidence"] is True
    assert got["games_where_the_question_arises"] == 2
    assert got["needed"] == MIN_GAMES


def test_the_denominator_is_not_all_his_games():
    """CG-19-01 asks "once clearly winning, does he convert". Six games
    where he was winning and six where he never was: the denominator is
    six, not twelve. Counting all twelve would measure how often he GETS
    winning positions, which is a different claim."""
    pd = PlayerData(user_id="t")
    for i in range(6):
        _game(pd, "w%d" % i, [600, 650, 700], result="win")
    for i in range(6):
        _game(pd, "b%d" % i, [0, 10, 20], result="loss")
    got = (_run(pd, ["CG-19-01"])["fired"] or {}).get("CG-19-01")
    assert got["of_games_where_it_could"] == 6
    assert got["games_read"] == 12
    assert got["games"] == 6 and got["rate"] == 100.0


def test_a_win_on_the_clock_is_not_a_conversion():
    """CG-19-01's own refusal: "timeout win without board conversion"."""
    pd = PlayerData(user_id="t")
    for i in range(6):
        _game(pd, "t%d" % i, [600, 650, 700], result="win",
              termination="win on time")
    got = (_run(pd, ["CG-19-01"])["fired"] or {}).get("CG-19-01")
    assert got["of_games_where_it_could"] == 6
    assert got["games"] == 0


# ---------------------------------------------------------------------------
# one answer read end to end
# ---------------------------------------------------------------------------

def test_a_collapse_from_winning_to_losing_is_attributed_to_him():
    """CG-19-07 fires only when one of HIS decisions inside the window
    cost at least ATTRIBUTE_CP, so a collapse he did not cause is
    recorded and not attributed."""
    pd = PlayerData(user_id="t")
    for i in range(6):
        _game(pd, "c%d" % i, [600, 650, -600, -650], result="loss",
              cp=400.0)
    for i in range(6):
        _game(pd, "n%d" % i, [600, 650, -600, -650], result="loss",
              cp=5.0)
    got = (_run(pd, ["CG-19-07"])["fired"] or {}).get("CG-19-07")
    assert got["of_games_where_it_could"] == 12
    assert got["games"] == 6, "only the six he caused should count"


def test_the_resignation_row_carries_its_confound():
    """CG-03-14's blocker is real and travels with the answer: a stored
    termination says a game ended in resignation, never WHO resigned."""
    pd = PlayerData(user_id="t")
    for i in range(6):
        _game(pd, "r%d" % i, [0, 10, 20], result="loss",
              termination="resignation")
    got = (_run(pd, ["CG-03-14"])["fired"] or {}).get("CG-03-14")
    assert got and "confound" in got
    assert "who" in got["confound"].lower()


# ---------------------------------------------------------------------------
# none of them is silent
# ---------------------------------------------------------------------------

def test_a_second_chance_that_came_back_and_was_missed_again():
    """CG-19-13, whose blocker read "needs episodes" until the extractor
    ran. Winning, slipped to balanced, winning again, still lost: two
    established winning episodes in one game and no win."""
    pd = PlayerData(user_id="t")
    for i in range(6):
        _game(pd, "s%d" % i, [600, 650, 20, 30, 600, 650],
              result="loss", cp=400.0)
    for i in range(6):
        _game(pd, "o%d" % i, [600, 650, 700], result="win", cp=20.0)
    got = (_run(pd, ["CG-19-13"])["fired"] or {}).get("CG-19-13")
    assert got["of_games_where_it_could"] == 6,         "only the games where the chance came back should count"
    assert got["games"] == 6 and got["rate"] == 100.0


def test_every_row_answers_rather_than_saying_nothing():
    """Registered is not answering. Three rows the board called `wired`
    turned out to be structurally unable to fire today, so this asserts
    that each of the eleven returns something on a player with enough
    games of every shape."""
    pd = PlayerData(user_id="t")
    for i in range(6):
        _game(pd, "w%d" % i, [600, 650, 700], result="win", cp=20.0)
        _game(pd, "l%d" % i, [-600, -650, -700], result="loss", cp=400.0)
        _game(pd, "d%d" % i, [0, 10, -20], result="draw", cp=20.0)
        _game(pd, "s%d" % i, [600, 650, -600, -650, 20, 30],
              result="loss", cp=400.0, termination="resignation")
    out = _run(pd)
    assert not out["errors"], out["errors"]
    for did in ROWS:
        payload = (out["fired"] or {}).get(did)
        assert payload is not None, "%s answered nothing" % did
        assert ("rate" in payload) or payload.get("insufficient_evidence"), \
            "%s returned neither a rate nor a reason" % did
