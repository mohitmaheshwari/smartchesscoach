"""Controls for the evaluation-episode extractor.

The failure this guards against is the one every category-19 contract names
in its own MUST NOT FIRE clause: treating an evaluation spike as a state.
A spike and a collapse look identical to careless code, so each is planted
here and the extractor has to tell them apart.
"""

from services.game_evaluation_episodes import (
    BALANCED, LOSING, WINNING, extract, from_moves)


def _flat(value, n):
    return [float(value)] * n


def test_positive_control_a_real_collapse_is_found_and_attributed():
    # Four decisions clearly winning, one catastrophic move, four clearly lost.
    evals = _flat(600, 4) + _flat(-700, 4)
    losses = [10.0, 10.0, 10.0, 1300.0, 10.0, 10.0, 10.0, 10.0]
    ep = extract(evals, losses)
    assert ep.states == [WINNING, LOSING]
    assert ep.went(WINNING, LOSING)
    assert ep.went(WINNING, LOSING, attributed=True)
    assert ep.transitions[0].worst_cp_loss == 1300.0


def test_negative_control_a_one_ply_spike_establishes_nothing():
    # A single decision at +600 inside an otherwise balanced game.
    evals = _flat(0, 3) + [600.0] + _flat(0, 3)
    ep = extract(evals, _flat(10, 7))
    assert WINNING not in ep.states, ep.states
    assert ep.transitions == []


def test_negative_control_noise_inside_one_band_makes_no_transition():
    evals = [10.0, -40.0, 60.0, -20.0, 90.0, -70.0, 30.0, 0.0]
    ep = extract(evals, _flat(20, 8))
    assert set(ep.states) == {BALANCED}
    assert ep.transitions == []


def test_negative_control_a_sustained_win_is_not_a_transition():
    ep = extract(_flat(800, 10), _flat(5, 10))
    assert ep.states == [WINNING]
    assert ep.transitions == []
    assert ep.reversals == 0


def test_an_unattributed_collapse_is_recorded_but_not_blamed():
    """The opponent played well; no decision of his cost anything.

    CG-19-07 fires on a collapse "after preventable player decisions", so
    this transition must exist in the record and must NOT be attributed.
    """
    evals = _flat(600, 3) + _flat(-600, 3)
    ep = extract(evals, _flat(12, 6))
    assert ep.went(WINNING, LOSING)
    assert not ep.went(WINNING, LOSING, attributed=True)
    assert ep.transitions[0].attributed_to_player is False


def test_a_comeback_is_found_in_the_other_direction():
    evals = _flat(-800, 3) + _flat(50, 3) + _flat(700, 3)
    ep = extract(evals, _flat(10, 9))
    assert ep.states == [LOSING, BALANCED, WINNING]
    assert ep.went(LOSING, BALANCED)
    assert ep.went(BALANCED, WINNING)


def test_reversals_count_only_winning_losing_swings():
    evals = _flat(600, 2) + _flat(-600, 2) + _flat(600, 2) + _flat(-600, 2)
    ep = extract(evals, _flat(400, 8))
    assert ep.reversals == 3
    # balanced <-> winning is a change of state but not a reversal
    calm = extract(_flat(0, 3) + _flat(600, 3), _flat(10, 6))
    assert calm.reversals == 0


def test_leakage_needs_a_sequence_that_actually_ends_the_advantage():
    """CG-19-06: "a SEQUENCE of independent avoidable concessions ERODES an
    established advantage", and its MUST NOT FIRE excludes "One forced
    tactic". The first implementation checked none of that and fired on
    75.8% of winning games.
    """
    # three concessions AND the winning state ends -> leakage
    evals = _flat(600, 4) + _flat(0, 3)
    losses = [120.0, 140.0, 160.0, 130.0, 10.0, 10.0, 10.0]
    assert extract(evals, losses).leak_episodes == 1

    # same concessions but the advantage never ends -> not leakage
    held = extract(_flat(600, 7), losses)
    assert held.leak_episodes == 0

    # one catastrophe doing all the work -> a tactic, not leakage
    tactic = extract(_flat(600, 4) + _flat(0, 3),
                     [10.0, 10.0, 10.0, 1400.0, 10.0, 10.0, 10.0])
    assert tactic.leak_episodes == 0

    # two concessions is not a sequence
    two = extract(_flat(600, 4) + _flat(0, 3),
                  [120.0, 140.0, 10.0, 10.0, 10.0, 10.0, 10.0])
    assert two.leak_episodes == 0


def test_mate_scores_do_not_masquerade_as_leaked_centipawns():
    """Top deciles of summed cp_loss inside winning episodes were 10,090 and
    18,693 on real data -- mate scores, not centipawns."""
    ep = extract(_flat(600, 4) + _flat(0, 3),
                 [120.0, 140.0, 160.0, 29000.0, 10.0, 10.0, 10.0])
    assert ep.leak_episodes == 0
    assert ep.leaked_cp_while_winning == 420.0


def test_the_band_between_bands_establishes_nothing():
    # +150 is better than balanced but not winning: no state at all.
    ep = extract(_flat(150, 6), _flat(10, 6))
    assert ep.episodes == []


def test_missing_evaluations_do_not_crash_or_invent_a_state():
    ep = extract([None, None, None, None], [None, None, None, None])
    assert ep.episodes == []
    assert ep.transitions == []
    assert ep.decisions == 4


def test_from_moves_flips_the_sign_for_black_and_drops_opponent_rows():
    """eval_before is white-relative; a black player winning reads NEGATIVE.

    Verified on 288 decisive games 2026-11-30. Getting this backwards turns
    every collapse into a comeback, so it is a control, not a unit test.
    """
    rows = []
    for i in range(4):
        rows.append({"eval_before": -700, "cp_loss": 10,
                     "move_number": i + 1, "is_opponent_move": False})
        rows.append({"eval_before": -700, "cp_loss": 999,
                     "move_number": i + 1, "is_opponent_move": True})

    as_black = from_moves(rows, user_is_white=False)
    assert as_black.states == [WINNING], as_black.states
    assert as_black.decisions == 4          # opponent rows excluded

    as_white = from_moves(rows, user_is_white=True)
    assert as_white.states == [LOSING], as_white.states
