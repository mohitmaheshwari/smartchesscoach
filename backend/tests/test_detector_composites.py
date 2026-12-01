"""The 25 composite profiles, and the one rule they all share.

The category is called "Composite profiles (multi-signal only)", and
every one of the 25 MUST NOT FIRE clauses says a version of "not from
one signal": not a low rating, not one reversal, not many checks and
captures, not an endgame win rate. So the single most important test
here is asserted for ALL 25 at once rather than trusted to 25
hand-written rules each remembering it.

The second concern is evidence. A composite reads other detectors, and
most of its inputs are not built yet. It must SKIP with the missing ids
named, never quietly return "no", because an unbuilt input reading as a
profile that does not apply is how a pipeline gap becomes a clean bill
of health.
"""

from __future__ import annotations

import csv
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_bus import (                              # noqa: E402
    CompositeContext, registry, run_composite_detectors)
import services.detector_catalogue                               # noqa: E402,F401
from services.detector_composites import COMPOSITES              # noqa: E402

CATALOGUE = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "data", "detector_catalogue_v1.csv")


def _catalogue_ids():
    with io.open(CATALOGUE, encoding="utf-8-sig") as fh:
        return {r["detector_id"].strip(): r["detector"].strip()
                for r in csv.DictReader(fh)}


def _ctx(fired, evaluated=None):
    """A context where `fired` fired and `evaluated` ran at all."""
    ev = set(evaluated) if evaluated is not None else set(fired)
    return CompositeContext(user_id="t",
                            verdicts={i: {"ok": True} for i in fired},
                            evaluated=ev)


def _all_inputs(c):
    return [i for g in c.groups for i in g]


def test_all_twenty_five_are_registered_as_composites():
    reg = registry()
    assert len(COMPOSITES) == 25
    for c in COMPOSITES:
        assert c.detector_id in reg, "%s not on the bus" % c.detector_id
        assert reg[c.detector_id].scope == "composite"


def test_every_composite_input_is_a_real_catalogue_id():
    """An input that is not a catalogue row can never fire, so the
    composite would be silent forever and look merely unlucky."""
    ids = _catalogue_ids()
    bad = []
    for c in COMPOSITES:
        for i in c.inputs():
            if i not in ids:
                bad.append((c.detector_id, i))
    assert not bad, "inputs that are not catalogue ids: %s" % bad


def test_the_registered_name_matches_the_catalogue_row():
    ids = _catalogue_ids()
    for c in COMPOSITES:
        assert c.detector_id in ids
        want = ids[c.detector_id].lower()
        got = c.name.lower()
        assert want.split("(")[0].strip() in got or got in want, (
            c.detector_id, ids[c.detector_id], c.name)


def test_NO_composite_can_fire_on_a_single_signal():
    """THE rule of the whole category, asserted for all 25.

    For each composite, fire exactly one of its inputs -- every one in
    turn -- with ALL inputs marked as evaluated so evidence is never the
    reason it stays quiet. Nothing may fire.
    """
    for c in COMPOSITES:
        inputs = _all_inputs(c)
        for one in inputs:
            ctx = _ctx([one], evaluated=inputs)
            out = c.evaluate(ctx)
            fired = bool(out) and not (isinstance(out, dict)
                                       and out.get("_skipped"))
            assert not fired, (
                "%s fired on the single signal %s, and the category is "
                "multi-signal only" % (c.detector_id, one))


def test_two_signals_from_the_SAME_group_do_not_satisfy_a_two_group_rule():
    """"X coexists with Y" is what the groups are for. A bare count of
    two would be satisfied by two fires from the same side."""
    checked = 0
    for c in COMPOSITES:
        if len(c.groups) < 2:
            continue
        big = max(c.groups, key=len)
        if len(big) < 2:
            continue
        checked += 1
        ctx = _ctx(list(big)[:2], evaluated=_all_inputs(c))
        out = c.evaluate(ctx)
        fired = bool(out) and not (isinstance(out, dict)
                                   and out.get("_skipped"))
        assert not fired, (
            "%s fired on two signals from one group" % c.detector_id)
    assert checked >= 15, "expected most composites to be multi-group"


def test_one_from_each_group_DOES_fire_which_is_the_positive_control():
    """Without this, a composite that never fires would pass every test
    above."""
    for c in COMPOSITES:
        # one from each group first, so the coexistence rule is met,
        # then top up to min_total from wherever inputs remain
        pick = []
        for g in c.groups:
            pick.extend(list(g)[:max(1, c.min_per_group)])
        for i in _all_inputs(c):
            if len(pick) >= max(2, c.min_total):
                break
            if i not in pick:
                pick.append(i)
        assert len(pick) >= max(2, c.min_total), (
            "%s cannot be satisfied by its own inputs: needs %d, has %d"
            % (c.detector_id, c.min_total, len(_all_inputs(c))))
        ctx = _ctx(pick, evaluated=_all_inputs(c))
        out = c.evaluate(ctx)
        assert out and not out.get("_skipped"), (
            "%s did NOT fire on one signal from each group (%s)"
            % (c.detector_id, pick))
        assert out["signal_count"] >= 2


def test_a_forbidden_signal_vetoes_the_profile():
    checked = 0
    for c in COMPOSITES:
        if not c.forbids:
            continue
        checked += 1
        pick = [list(g)[0] for g in c.groups]
        ok = c.evaluate(_ctx(pick, evaluated=_all_inputs(c)))
        assert ok and not ok.get("_skipped"), c.detector_id
        vetoed = c.evaluate(_ctx(pick + [c.forbids[0]],
                                 evaluated=_all_inputs(c) + list(c.forbids)))
        fired = bool(vetoed) and not (isinstance(vetoed, dict)
                                      and vetoed.get("_skipped"))
        assert not fired, "%s was not vetoed by %s" % (c.detector_id,
                                                       c.forbids[0])
    assert checked >= 5, "expected several composites to carry a veto"


def test_a_composite_SKIPS_when_its_inputs_did_not_run():
    """Not a quiet no. An unbuilt input must never read as a profile
    that does not apply."""
    for c in COMPOSITES:
        out = c.evaluate(CompositeContext(user_id="t"))
        assert isinstance(out, dict) and out.get("_skipped"), (
            "%s returned %r with no inputs evaluated; it must skip"
            % (c.detector_id, out))
        assert "Missing" in out["_skipped"]


def test_an_errored_input_counts_as_not_run_not_as_a_no():
    """An exception is an absence of evidence. Four chess_brain adapters
    were counted as silent for 1,381 decisions by getting this wrong."""
    ctx = CompositeContext.from_runs(
        "u", {"fired": {}, "skipped": {}, "errors": {"CG-07-02": "boom"}})
    assert not ctx.was_evaluated("CG-07-02")
    ctx2 = CompositeContext.from_runs(
        "u", {"fired": {}, "skipped": {"CG-07-02": "slice too small"},
              "errors": {}})
    assert ctx2.was_evaluated("CG-07-02")


def test_a_measured_null_is_evaluated_but_is_not_a_fire():
    ctx = CompositeContext.from_runs(
        "u", {"fired": {"CG-01-09": {"_null": True, "mde_pp": 4.0}},
              "skipped": {}, "errors": {}})
    assert ctx.was_evaluated("CG-01-09")
    assert not ctx.fired("CG-01-09")


def test_the_bus_runs_composites_and_separates_the_three_outcomes():
    out = run_composite_detectors(CompositeContext(user_id="t"))
    assert set(out) == {"fired", "skipped", "errors"}
    assert not out["errors"], out["errors"]
    # with nothing evaluated, all 25 must skip rather than quietly pass
    assert len(out["skipped"]) == 25, out["skipped"]
    assert not out["fired"]


def test_every_composite_states_why_it_is_shaped_as_it_is():
    for c in COMPOSITES:
        assert c.why and len(c.why) > 30, c.detector_id
        assert c.group_names, "%s has unnamed groups" % c.detector_id
        assert len(c.group_names) == len(c.groups), c.detector_id
