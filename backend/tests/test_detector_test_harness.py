"""The harness must be able to fail, and the comparability check must be
able to say no. Both are asserted here with positive controls, because a
check that cannot return False is decoration.

These tests use a tiny hand-built bank so they need no engine and no
database, and they run in under a second.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_test_harness import (                   # noqa: E402
    Actor, Dials, METAMORPHIC, comparability, metamorphic, recipe_for,
    state_of, synthesize)
from services.detector_test_vocabulary import (                # noqa: E402
    ControlRole, EvalState, InjectionLayer)


def _bank(n_trunks=12, n_nodes=24):
    """A bank with a known shape: half the nodes winning, half not, and
    every node affording a 300cp error so eligibility never confounds."""
    trunks = []
    for t in range(n_trunks):
        nodes = []
        for i in range(n_nodes):
            winning = (i % 2 == 0)
            ev = 400 if winning else 0
            nodes.append({
                "ply": i * 2,
                "fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w "
                       "KQkq - 0 1",
                "phase": "middlegame",
                "legal": 20,
                "played_uci": "e2e4",
                "ranked": [{"uci": "e2e4", "cp": ev, "mate": None},
                           {"uci": "d2d4", "cp": ev - 150, "mate": None},
                           {"uci": "g1f3", "cp": ev - 400, "mate": None}],
                "available_loss": 400,
                "eligible": {"50": True, "100": True, "200": True,
                             "300": True},
                "is_critical": (i % 3 == 0),
                "facts": {"queens_on": True, "centre": "semi_open",
                          "castle_side": "", "symmetrical": True,
                          "locked_pawns": 0, "open_files": 0},
            })
        trunks.append({"game_id": "t%d" % t, "user_white": (t % 2 == 0),
                       "time_control": "blitz", "white_rating": 1400,
                       "black_rating": 1400, "opponent_rating": 1400,
                       "rating_gap": 0, "result": "1-0", "opening": "x",
                       "platform": "test", "played_at_utc": "",
                       "nodes": nodes})
    return {"trunks": trunks, "movetime_ms": 1, "multipv": 3}


def _rate(corpus, pred):
    rows = [m for m in corpus.player_data.moves if pred(m)]
    if not rows:
        return None
    return sum(1 for m in rows if (m.cp_loss or 0) >= 100) / len(rows)


def test_a_pushed_dial_concentrates_errors_in_that_context_only():
    fault = Dials(base_error=0.02, when_winning=0.90, severity_cp=100)
    c = synthesize(_bank(), Actor("a", ControlRole.EXTREME_ACTOR, fault),
                   0.90, n_games=12, seed=3)
    win = _rate(c, lambda m: (m.eval_before or 0) >= 200)
    other = _rate(c, lambda m: (m.eval_before or 0) < 200)
    assert win > 0.7, win
    assert other < 0.1, other


def test_the_weak_control_errs_a_lot_with_no_context_pattern():
    """Condition 1's point. If this control had the pattern too, firing
    on it would not prove the detector is a mistake-counter."""
    fault = Dials(base_error=0.02, when_winning=0.90, severity_cp=100)
    d = recipe_for(ControlRole.WEAK_CONTROL, fault, 0.90)
    c = synthesize(_bank(), Actor("w", ControlRole.WEAK_CONTROL, d),
                   0.90, n_games=12, seed=3)
    win = _rate(c, lambda m: (m.eval_before or 0) >= 200)
    other = _rate(c, lambda m: (m.eval_before or 0) < 200)
    assert 0.15 < win < 0.40, win
    assert 0.15 < other < 0.40, other
    assert abs(win - other) < 0.12, (win, other)


def test_the_inverted_actor_pushes_the_same_dial_the_other_way():
    fault = Dials(base_error=0.02, when_winning=0.90, severity_cp=100)
    d = recipe_for(ControlRole.INVERTED_ACTOR, fault, 0.90)
    assert d.when_winning is None
    assert d.when_losing == 0.90


def test_the_healthy_control_pushes_nothing():
    fault = Dials(base_error=0.02, when_winning=0.90, vs_weaker=0.80)
    d = recipe_for(ControlRole.HEALTHY_CONTROL, fault, 0.90)
    assert d.when_winning is None and d.vs_weaker is None
    assert d.base_error == 0.02


def test_the_insufficient_evidence_actor_is_capped_to_three_games():
    fault = Dials(base_error=0.02, when_winning=0.90)
    d = recipe_for(ControlRole.INSUFFICIENT_EVIDENCE_ACTOR, fault, 0.90)
    assert d.max_games == 3
    c = synthesize(_bank(), Actor("n", ControlRole.INSUFFICIENT_EVIDENCE_ACTOR,
                                  d), 0.90, n_games=12, seed=3)
    assert len(c.games) == 3


def test_a_rate_override_can_LOWER_a_rate_which_max_logic_cannot():
    """Three registered rows are about being BETTER in one context."""
    d = Dials(base_error=0.60, severity_cp=100,
              rate_overrides={"winning": 0.02})
    c = synthesize(_bank(), Actor("r", ControlRole.EXTREME_ACTOR, d),
                   0.90, n_games=12, seed=5)
    win = _rate(c, lambda m: (m.eval_before or 0) >= 200)
    other = _rate(c, lambda m: (m.eval_before or 0) < 200)
    assert win < 0.12, win
    assert other > 0.4, other


def test_shared_trunks_make_the_roles_comparable():
    fault = Dials(base_error=0.02, when_winning=0.90, severity_cp=100)
    cs = []
    for role in (ControlRole.EXTREME_ACTOR, ControlRole.HEALTHY_CONTROL,
                 ControlRole.WEAK_CONTROL, ControlRole.INVERTED_ACTOR):
        d = recipe_for(role, fault, 0.90)
        cs.append(synthesize(_bank(), Actor(role.value, role, d), 0.90,
                             n_games=12, seed=3))
    cmp = comparability(cs)
    assert cmp["all_comparable"], cmp["factors"]
    assert cmp["decision_spread"] == 0
    assert cmp["eligible_spread"] == 0


def test_comparability_says_NO_when_the_corpora_really_differ():
    """THE POSITIVE CONTROL. A check that cannot fail is decoration."""
    fault = Dials(base_error=0.02, when_winning=0.90, severity_cp=100)
    a = synthesize(_bank(), Actor("a", ControlRole.EXTREME_ACTOR, fault),
                   0.90, n_games=12, seed=3)
    # Same actor, fewer games: the contextual mix shifts.
    b = synthesize(_bank(), Actor("b", ControlRole.EXTREME_ACTOR,
                                  Dials(base_error=0.02, when_winning=0.90,
                                        severity_cp=100, max_games=3)),
                   0.90, n_games=12, seed=3)
    cmp = comparability([a, b])
    assert not cmp["all_comparable"] or cmp["decision_spread"] > 0, (
        "comparability failed to notice corpora of different sizes")
    assert cmp["decision_spread"] > 0


def test_state_of_maps_every_bus_outcome_to_exactly_one_state():
    assert state_of("D", {"errors": {"D": "boom"}})[0] is EvalState.ERROR
    assert state_of("D", {"fired": {"D": {"delta": 9.0}}})[0] is \
        EvalState.FIRE
    # a measured null WITH power is a real no-fire
    st, _, _ = state_of("D", {"fired": {"D": {"_null": True,
                                              "mde_pp": 5.0}}})
    assert st is EvalState.NO_FIRE
    # a measured null WITHOUT power is an abstention, never a no-fire
    st, _, _ = state_of("D", {"fired": {"D": {"_null": True,
                                              "mde_pp": None}}})
    assert st is EvalState.ABSTAIN
    assert state_of("D", {"skipped": {"D": "missing clocks"}})[0] is \
        EvalState.MISSING_DATA
    assert state_of("D", {"skipped": {"D": "not an endgame"}})[0] is \
        EvalState.NOT_APPLICABLE
    assert state_of("D", {})[0] is EvalState.NOT_EXECUTED


def test_remove_the_context_keeps_errors_and_removes_the_pattern():
    """The sharpest metamorphic relation: a conditioned-rate detector must
    go quiet while a mistake-counter will not."""
    fault = Dials(base_error=0.02, when_winning=0.90, severity_cp=100)
    before = synthesize(_bank(), Actor("b", ControlRole.EXTREME_ACTOR,
                                       recipe_for(ControlRole.EXTREME_ACTOR,
                                                  fault, 0.90)),
                        0.90, n_games=12, seed=3)
    after_d = metamorphic(fault, "remove_the_context", 0.90)
    after = synthesize(_bank(), Actor("a", ControlRole.EXTREME_ACTOR,
                                      after_d), 0.90, n_games=12, seed=3)
    w = _rate(after, lambda m: (m.eval_before or 0) >= 200)
    o = _rate(after, lambda m: (m.eval_before or 0) < 200)
    # the pattern is gone
    assert abs(w - o) < 0.12, (w, o)
    # and errors still happen, so a detector cannot pass by seeing none
    assert after.injected_errors > 0.1 * before.injected_errors


def test_rushed_but_correct_keeps_the_speed_and_drops_the_damage():
    fault = Dials(base_error=0.90, severity_cp=100, base_seconds=25.0)
    d = metamorphic(fault, "rushed_but_correct", 0.90)
    c = synthesize(_bank(), Actor("f", ControlRole.EXTREME_ACTOR, d),
                   0.90, n_games=12, seed=3)
    secs = [m.secs for m in c.player_data.moves]
    assert max(secs) <= 2.0, max(secs)
    assert (_rate(c, lambda m: True) or 0) < 0.10


def test_every_metamorphic_relation_states_its_expectation():
    for rel, (change, expect) in METAMORPHIC.items():
        assert change and expect, rel


def test_the_corpus_declares_it_wrote_only_the_moves_layer():
    c = synthesize(_bank(), Actor("x", ControlRole.HEALTHY_CONTROL,
                                  Dials()), 0.90, n_games=4, seed=1)
    assert c.layer is InjectionLayer.L0_MOVES


def test_the_real_sequence_module_fills_the_session_fields():
    """The old harness never set these, which is why six session and
    streak rows could not fire whatever the player did."""
    c = synthesize(_bank(n_trunks=30), Actor("s", ControlRole.HEALTHY_CONTROL,
                                             Dials()), 0.90, n_games=30,
                   seed=1)
    gs = list(c.player_data.games.values())
    assert any(g.index_in_session for g in gs), "no session positions"
    assert len({g.session_size for g in gs}) > 1, "one session size only"
    assert len({g.time_control for g in gs}) > 1, "one time control only"
    assert len({g.user_color for g in gs}) > 1, "one colour only"
    assert len({g.rating_gap for g in gs}) > 1, "one rating band only"
    assert any(g.gap_before_minutes for g in gs), "no breaks"


def test_rescaling_touches_only_the_declared_rate_dials():
    """A PREFIX IS A GUESS ABOUT MEANING, and it cost two passing rows.

    _scaled rescaled any float field whose name began with "late_", so
    adding `late_hour_share` -- a share of GAMES, not an error rate --
    made every extreme actor play 90% of its games at 23:00. The
    scheduler advances to the next occurrence of that hour, which put up
    to a day between games, which split every session into one game,
    which made `late_in_session` impossible, which made session fatigue
    and warm-up abstain.
    """
    from services.detector_test_harness import RATE_DIALS

    # every declared dial is a real field, or the list is lying
    assert not (RATE_DIALS - set(Dials.__dataclass_fields__))

    fault = Dials(base_error=0.02, late_in_session=0.90, severity_cp=100,
                  base_seconds=25.0)
    actor = recipe_for(ControlRole.EXTREME_ACTOR, fault, 0.55)
    assert actor.late_in_session == 0.55
    # the near-miss name must NOT be touched
    assert actor.late_hour_share == 0.0
    # nor anything that is not a rate
    assert actor.base_seconds == 25.0
    assert actor.severity_cp == 100
    assert actor.base_error == 0.02

    # and a dial the fault did NOT push stays unpushed
    assert actor.when_winning is None
    assert actor.vs_stronger is None


def test_the_weak_control_keeps_no_context_pattern_of_any_kind():
    """It kept rate_overrides, so the control defined by having no
    pattern still carried the behaviour and fired like the actor."""
    fault = Dials(base_error=0.35, rate_overrides={"vs_stronger": 0.02},
                  harsh_in_context="winning", late_hour_share=0.4,
                  requeue_fast_after_loss=0.03, terminate_as="timeout")
    w = recipe_for(ControlRole.WEAK_CONTROL, fault, 0.90)
    assert w.rate_overrides == {}
    assert w.harsh_in_context is None
    assert w.requeue_fast_after_loss is None
    assert w.terminate_as is None
    assert w.late_hour_share == 0.0
    assert w.base_error > 0.1, "a weak control must actually err a lot"


def test_the_inverted_actor_mirrors_a_rate_override():
    """It ignored them, so the inverted actor for a better-somewhere row
    was identical to the actor."""
    fault = Dials(base_error=0.35, rate_overrides={"vs_stronger": 0.02})
    inv = recipe_for(ControlRole.INVERTED_ACTOR, fault, 0.90)
    assert inv.rate_overrides == {"vs_weaker": 0.02}, inv.rate_overrides
    assert inv.rate_overrides != fault.rate_overrides


def test_factor_independence_catches_a_slice_confined_to_one_other_value():
    """THE POSITIVE CONTROL, and the bug it exists for.

    Formats were assigned by game index modulo four, and session sizes
    were 8 and 16 -- both multiples of four -- so the first game of every
    session was bullet. "first in session" and "bullet" were one slice,
    and same_time_control then emptied one arm of the warm-up row, which
    reported ABSTAIN across all six roles and looked like a detector with
    no power.

    comparability() could not see it: it compares factors ACROSS roles,
    and every role replays the same trunks, so the correlation is
    identical in all of them and passes.
    """
    from services.detector_test_harness import Corpus, factor_independence
    from services.behaviour_conditioned_rate import GameFacts, PlayerData

    FMT = ("bullet", "blitz", "rapid", "classical")

    def corpus(positional):
        import random
        r = random.Random(5)
        pd = PlayerData(user_id="x")
        for gi in range(200):
            fmt = FMT[gi % 4] if positional else FMT[r.randrange(4)]
            pd.games["g%03d" % gi] = GameFacts(
                game_id="g%03d" % gi, time_control=fmt,
                user_color="white", result="win", won=True, lost=False,
                rating_gap=0, index_in_session=gi % 8, session_size=8)
        return Corpus(actor=Actor("x", ControlRole.HEALTHY_CONTROL,
                                  Dials()), player_data=pd, games=[],
                      decisions=0, injected_errors=0, eligible=0)

    bad = factor_independence(corpus(True))
    assert not bad["independent"], "the check cannot fail; it is decoration"
    pairs = {p["slice"] + "|" + p["confined_to"] for p in
             bad["collapsed_pairs"]}
    assert any("time_control=blitz" in x and "first_in_session=False" in x
               for x in pairs), pairs

    good = factor_independence(corpus(False))
    assert good["independent"], good["collapsed_pairs"]


def test_a_constant_factor_is_not_reported_as_a_correlation():
    """A constant determines everything, which made the first version of
    this check report eight pairs on a fixture with one real problem."""
    from services.detector_test_harness import Corpus, factor_independence
    from services.behaviour_conditioned_rate import GameFacts, PlayerData
    import random

    r = random.Random(3)
    pd = PlayerData(user_id="x")
    for gi in range(200):
        pd.games["g%03d" % gi] = GameFacts(
            game_id="g%03d" % gi,
            time_control=("bullet", "blitz", "rapid", "classical")[
                r.randrange(4)],
            user_color="white",             # constant on purpose
            result=("win", "loss")[r.randrange(2)],
            won=True, lost=False, rating_gap=r.choice([220, -220, 10]),
            index_in_session=r.randrange(8), session_size=8)
    out = factor_independence(Corpus(
        actor=Actor("x", ControlRole.HEALTHY_CONTROL, Dials()),
        player_data=pd, games=[], decisions=0, injected_errors=0,
        eligible=0))
    for p in out["collapsed_pairs"]:
        assert "user_color" not in p["slice"], p
        assert "user_color" not in p["confined_to"], p
