"""Controls for the conditioned-rate engine.

Mohit's requirement of 2026-11-30: every critical measurement carries a
known positive and a known negative control. A statistical engine is the
easiest kind of code to get silently wrong -- it returns a plausible number
either way -- so these plant a signal and plant noise, and check the engine
can tell them apart.
"""

import random

import pytest

from services.behaviour_conditioned_rate import (
    Definition, GameFacts, MoveFacts, PlayerData, evaluate, resolve_slice)


def _player(stronger_blunders, stronger_total, even_blunders, even_total):
    """A player whose only difference between slices is the planted one."""
    games = {
        "g_strong": GameFacts(game_id="g_strong", rating_gap=300,
                              time_control="blitz", user_color="white"),
        "g_even": GameFacts(game_id="g_even", rating_gap=0,
                            time_control="blitz", user_color="white"),
    }
    moves = []
    for i in range(stronger_total):
        moves.append(MoveFacts(game_id="g_strong", move_number=i + 1,
                               cp_loss=400.0 if i < stronger_blunders else 0.0))
    for i in range(even_total):
        moves.append(MoveFacts(game_id="g_even", move_number=i + 1,
                               cp_loss=400.0 if i < even_blunders else 0.0))
    return PlayerData(user_id="u_test", games=games, moves=moves)


DEF = Definition(
    detector_id="TEST-01", name="planted", sentence="planted signal",
    slice_key="opponent_stronger", baseline_key="opponent_even",
    metric_key="blunder_rate", direction="higher",
    min_slice=60, min_baseline=60, trials=200)


def test_positive_control_a_planted_difference_fires():
    # 30% against stronger, 5% in even games: a real, large difference.
    pd = _player(60, 200, 20, 400)
    v = evaluate(DEF, pd, random.Random(1))
    assert v.fired, v.reason
    assert v.slice_rate == pytest.approx(30.0, abs=0.1)
    assert v.base_rate == pytest.approx(5.0, abs=0.1)
    assert v.p_value <= 0.05


def test_negative_control_identical_rates_stay_silent():
    # The same rate on both sides. Anything that fires here is broken.
    pd = _player(20, 200, 40, 400)
    v = evaluate(DEF, pd, random.Random(1))
    assert not v.fired
    assert v.slice_rate == pytest.approx(v.base_rate, abs=0.1)


def test_negative_control_the_wrong_direction_stays_silent():
    # Worse in the BASELINE, not the slice. "higher" must not fire.
    pd = _player(10, 200, 80, 400)
    v = evaluate(DEF, pd, random.Random(1))
    assert not v.fired
    assert "direction" in v.reason


def test_a_small_sample_refuses_rather_than_guesses():
    pd = _player(5, 10, 1, 10)
    v = evaluate(DEF, pd, random.Random(1))
    assert not v.fired
    assert v.reason.startswith("sample too small")


def test_noise_alone_does_not_fire_for_most_players():
    """The permutation test must hold the false-positive rate near alpha.

    Twelve players whose two slices are drawn from the SAME process. At
    alpha=0.05 a correct engine fires for roughly none of them; one that
    reports any difference as a finding fires for about half.
    """
    fired = 0
    for seed in range(12):
        rng = random.Random(seed)
        games = {
            "g_strong": GameFacts(game_id="g_strong", rating_gap=300,
                                  time_control="blitz"),
            "g_even": GameFacts(game_id="g_even", rating_gap=0,
                                time_control="blitz"),
        }
        moves = []
        for gid, n in (("g_strong", 250), ("g_even", 500)):
            for i in range(n):
                moves.append(MoveFacts(
                    game_id=gid, move_number=i + 1,
                    cp_loss=400.0 if rng.random() < 0.08 else 0.0))
        pd = PlayerData(user_id="u%d" % seed, games=games, moves=moves)
        if evaluate(DEF, pd, random.Random(99)).fired:
            fired += 1
    assert fired <= 2, "fired for %d of 12 pure-noise players" % fired


def test_the_closed_form_agrees_with_the_shuffling_it_replaced():
    """The analytic p-value is a speed-up, not a different question.

    `_one_sided_p` replaced a permutation loop that was O(trials x
    decisions). If the two disagree, the speed-up silently changed verdicts,
    so this reruns the shuffling on cases small enough to afford it and
    requires the answers to match.
    """
    from services.behaviour_conditioned_rate import _one_sided_p

    rng = random.Random(7)
    for x1, n1, x2, n2 in [(60, 200, 20, 400), (30, 200, 50, 400),
                           (25, 300, 30, 300), (90, 400, 60, 600)]:
        analytic = _one_sided_p(x1, n1, x2, n2)

        pool = [1] * x1 + [0] * (n1 - x1) + [1] * x2 + [0] * (n2 - x2)
        observed = x1 / n1 - x2 / n2
        hits = 0
        TRIALS = 3000
        for _ in range(TRIALS):
            rng.shuffle(pool)
            a, b = pool[:n1], pool[n1:]
            if (sum(a) / len(a) - sum(b) / len(b)) >= observed:
                hits += 1
        shuffled = hits / float(TRIALS)
        assert abs(analytic - shuffled) < 0.04, (
            "x1=%d/%d x2=%d/%d analytic=%.4f shuffled=%.4f"
            % (x1, n1, x2, n2, analytic, shuffled))

        # and they must agree on the decision itself at alpha=0.05
        assert (analytic <= 0.05) == (shuffled <= 0.05)


def test_a_decision_is_never_its_own_control():
    """all_decisions as a baseline must exclude the slice it is compared to."""
    pd = _player(60, 200, 20, 400)
    d = Definition(
        detector_id="TEST-02", name="overlap", sentence="",
        slice_key="opponent_stronger", baseline_key="all_decisions",
        metric_key="blunder_rate", min_slice=60, min_baseline=60, trials=50)
    v = evaluate(d, pd, random.Random(1))
    # 600 moves in total, 200 in the slice -> the baseline must be 400.
    assert v.base_den == 400


def test_compound_slices_are_a_conjunction():
    fn = resolve_slice("critical&rushed")
    g = GameFacts(game_id="g")
    yes = MoveFacts(game_id="g", is_critical=True, secs_ratio=0.2)
    no_a = MoveFacts(game_id="g", is_critical=False, secs_ratio=0.2)
    no_b = MoveFacts(game_id="g", is_critical=True, secs_ratio=1.0)
    assert fn(yes, g) and not fn(no_a, g) and not fn(no_b, g)


def test_an_unknown_slice_is_an_error_not_a_silent_pass():
    with pytest.raises(KeyError):
        resolve_slice("no_such_slice")


def test_every_runnable_definition_resolves():
    """A definition that names a slice or metric the engine lacks must not
    sit in the table looking healthy."""
    from data.conditioned_rate_definitions import runnable
    from services.behaviour_conditioned_rate import METRICS

    for row in runnable():
        resolve_slice(row.slice_key)
        resolve_slice(row.baseline_key)
        assert row.metric_key in METRICS, row.detector_id
        assert row.sentence and row.sentence[0].isupper(), row.detector_id


def test_the_catalogue_is_fully_accounted_for():
    from data.conditioned_rate_definitions import ROWS, BY_ID
    assert len(ROWS) == 125
    assert len(BY_ID) == 125
    for row in ROWS:
        if row.status in ("READY", "OBSERVATION"):
            assert row.slice_key and row.metric_key, row.detector_id
        else:
            assert row.blocker, "%s has no named blocker" % row.detector_id
