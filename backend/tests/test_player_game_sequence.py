"""Controls for the game-sequence positioner.

Ordering code fails quietly: an off-by-one in a streak, or a session that
starts one game late, still produces a full table of plausible numbers. So
each property is planted and checked.
"""

from datetime import datetime, timedelta, timezone

from services.player_game_sequence import (
    parse_played_at, played_at_of, positions)

T0 = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)


def _g(n, minutes, result="1-0", colour="white", rating=1500):
    return {"game_id": "g%d" % n,
            "played_at_utc": (T0 + timedelta(minutes=minutes)).strftime(
                "%Y-%m-%d %H:%M:%S"),
            "result": result, "user_color": colour, "user_rating": rating}


def test_games_are_ordered_by_date_not_by_input_order():
    got = positions([_g(3, 60), _g(1, 0), _g(2, 30)])
    assert [got["g1"].index, got["g2"].index, got["g3"].index] == [0, 1, 2]


def test_a_gap_at_or_over_the_threshold_starts_a_new_session():
    # 0, +10, +70 minutes with a 60-minute convention: two sessions.
    got = positions([_g(1, 0), _g(2, 10), _g(3, 70)],
                    session_gap_minutes=60.0)
    assert got["g1"].session_id == got["g2"].session_id
    assert got["g3"].session_id != got["g1"].session_id
    assert got["g1"].session_size == 2
    assert got["g3"].session_size == 1
    assert got["g1"].first_in_session and not got["g2"].first_in_session
    assert got["g3"].first_in_session


def test_the_session_boundary_is_a_parameter_and_changes_the_answer():
    """The gap distribution has no trough, so the convention must be
    visible and adjustable -- not baked in."""
    games = [_g(1, 0), _g(2, 10), _g(3, 40)]
    loose = positions(games, session_gap_minutes=60.0)
    tight = positions(games, session_gap_minutes=20.0)
    assert loose["g3"].session_id == loose["g1"].session_id
    assert tight["g3"].session_id != tight["g1"].session_id


def test_a_streak_describes_what_came_BEFORE_the_game():
    # white loses three in a row, then plays a fourth game.
    games = [_g(n, n * 10, result="0-1") for n in range(1, 5)]
    got = positions(games)
    assert got["g1"].losses_before == 0
    assert got["g2"].losses_before == 1
    assert got["g3"].losses_before == 2
    assert got["g4"].losses_before == 3
    assert all(got["g%d" % n].wins_before == 0 for n in range(1, 5))


def test_a_win_resets_the_loss_streak_and_the_other_way_round():
    games = [_g(1, 0, result="0-1"), _g(2, 10, result="0-1"),
             _g(3, 20, result="1-0"), _g(4, 30, result="1-0")]
    got = positions(games)
    assert got["g3"].losses_before == 2 and got["g3"].wins_before == 0
    assert got["g4"].losses_before == 0 and got["g4"].wins_before == 1


def test_a_draw_clears_both_streaks():
    games = [_g(1, 0, result="0-1"), _g(2, 10, result="0-1"),
             _g(3, 20, result="1/2-1/2"), _g(4, 30, result="0-1")]
    got = positions(games)
    assert got["g3"].losses_before == 2
    assert got["g4"].losses_before == 0 and got["g4"].wins_before == 0


def test_colour_decides_who_won():
    black_wins = [_g(1, 0, result="0-1", colour="black"),
                  _g(2, 10, result="0-1", colour="black")]
    got = positions(black_wins)
    assert got["g2"].wins_before == 1
    assert got["g2"].losses_before == 0


def test_an_undated_game_is_dropped_rather_than_guessed():
    games = [_g(1, 0), {"game_id": "nodate", "result": "1-0",
                        "user_color": "white"}, _g(2, 10)]
    got = positions(games)
    assert set(got) == {"g1", "g2"}


def test_the_gap_before_the_first_game_is_unknown_not_zero():
    got = positions([_g(1, 0), _g(2, 25)])
    assert got["g1"].gap_before_minutes is None
    assert got["g2"].gap_before_minutes == 25.0


def test_late_in_session_needs_a_session_long_enough_to_have_a_late():
    short = positions([_g(1, 0), _g(2, 5)])
    assert not short["g2"].late_in_session       # size 2, no "late"
    long_ = positions([_g(n, n * 5) for n in range(1, 7)])
    assert long_["g6"].late_in_session
    assert not long_["g1"].late_in_session


def test_rating_change_is_measured_against_the_previous_dated_game():
    got = positions([_g(1, 0, rating=1500), _g(2, 10, rating=1512),
                     _g(3, 20, rating=1498)])
    assert got["g1"].rating_change_before is None
    assert got["g2"].rating_change_before == 12.0
    assert got["g3"].rating_change_before == -14.0


def test_played_at_utc_is_preferred_and_strings_parse():
    assert parse_played_at("2026-07-01 18:08:23") is not None
    assert parse_played_at("2026-07-01T18:08:23+00:00") is not None
    assert parse_played_at("") is None
    assert parse_played_at(None) is None
    # played_at_utc wins even when another field is present and different
    game = {"played_at_utc": "2026-07-01 18:08:23",
            "date_played": "2020-01-01T00:00:00+00:00"}
    assert played_at_of(game).year == 2026


def test_every_new_slice_resolves_and_reads_the_sequence_fields():
    from services.behaviour_conditioned_rate import GameFacts, resolve_slice
    from services.behaviour_conditioned_rate import MoveFacts

    m = MoveFacts(game_id="g")
    # index 7 of a 9-game sitting is in the back third; index 5 is the
    # middle, and `late_in_session` correctly rejects it.
    tilted = GameFacts(game_id="g", losses_before=3, wins_before=0,
                       index_in_session=7, session_size=9,
                       gap_before_minutes=2.0)
    calm = GameFacts(game_id="g", losses_before=0, wins_before=0,
                     index_in_session=0, session_size=2,
                     gap_before_minutes=600.0)
    for key, on_tilted, on_calm in [
            ("after_loss_streak", True, False),
            ("no_streak", False, True),
            ("late_in_session", True, False),
            ("first_in_session", False, True),
            ("in_long_session", True, False),
            ("in_short_session", False, True),
            ("after_quick_requeue", True, False),
            ("after_break", False, True)]:
        fn = resolve_slice(key)
        assert fn(m, tilted) is on_tilted, key
        assert fn(m, calm) is on_calm, key
