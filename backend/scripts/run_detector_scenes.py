"""Run every authored scene: six roles, a sensitivity sweep, metamorphic
relations, and a verdict with its reasons attached.

This is the executable form of Mohit's ten conditions of 2026-12-01.

  PASS 1, mandatory smoke test. Every scene at caricature strength, all
  six roles. A detector that cannot see its own caricature is broken,
  and nothing further is worth measuring about it.

  PASS 2, sensitivity (condition 3). Only for rows that passed pass 1,
  because a detection floor is meaningless for something that never
  detects. Each passer is re-run at falling strengths until it stops
  firing. THAT strength is the useful number -- measured, not chosen.

  PASS 3, metamorphic (condition 6). One property changed, the expected
  change in the answer verified. The sharpest of these is
  `remove_the_context`: the same number of errors, spread evenly instead
  of concentrated. A conditioned-rate detector must go quiet; a
  mistake-counter will not.

Comparability (condition 2) is asserted, not assumed: the matched roles
must agree to within 2 percentage points on time control, colour, rating
band, phase and criticality, and exactly on decision and eligible
counts. A scene whose roles are not comparable is reported as such and
its verdict withheld, because an incomparable test proves nothing.

Writes nothing to any database. Reads the position bank only.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_bus import (                            # noqa: E402
    PlayerContext, registry, run_player_detectors)
import services.detector_catalogue                             # noqa: E402,F401
from services.detector_scenes import SCENES, Scene             # noqa: E402
from services.detector_test_harness import (                   # noqa: E402
    Actor, Corpus, METAMORPHIC, comparability, metamorphic,
    factor_independence, factors_of, measure_evidence_floor,
    move_scope_rate, null_without_power, projection_check, recipe_for,
    state_of, synthesize, two_proportion_p)


def _slice_keys(detector_id: str):
    """The slice and baseline this row compares, from the one definition
    file that owns them, so the runner cannot drift from the engine."""
    from data.conditioned_rate_definitions import ROWS
    for row in ROWS:
        if row.detector_id == detector_id:
            return row.slice_key, row.baseline_key
    return None, None
from services.detector_test_vocabulary import (                # noqa: E402
    ControlRole, EvalState, SceneResult, Shape, ValidationGrade,
    judge_scene)

ROLES = list(ControlRole)
#: Falling strengths for pass 2. 0.90 is the smoke test; the rest look
#: for the floor.
SWEEP = (0.90, 0.60, 0.45, 0.30, 0.15, 0.08)


def _dials_for(scene: Scene, role: ControlRole, strength: float):
    ov = scene.overrides.get(role)
    if ov is not None:
        return ov
    d = recipe_for(role, scene.fault, strength)
    if role is ControlRole.CONFOUNDER_CONTROL and scene.confound:
        # The difficulty confound, not a corpus filter. Filtering removed
        # the baseline a conditioned rate needs, so the detector abstained
        # and the role tested nothing on a dozen rows. This keeps every
        # context and makes the consequences harsher inside the named one:
        # identical 2% policy, 2.5% measured error rate when winning
        # against 0.0% elsewhere.
        from dataclasses import replace as _replace
        d = _replace(d, harsh_in_context=scene.confound)
    return d


#: A move-scope row fires on single positions, so its "FIRE" is a rate
#: significantly above the control's -- tested, not compared with a
#: chosen ratio. The first version of this bar demanded 3x and 3pp, both
#: invented, and both wrong: CG-06-01's actor fired on 46.8% against a
#: 20.7% baseline and failed. Significance answers the question a
#: detection test actually asks. Whether a difference MATTERS is the
#: separate materiality gate and the separate argument.
MOVE_RATE_ALPHA = 0.001

#: The insufficient-evidence role is capped to 3 games. If the whole
#: corpus is that small the role is not thin at all -- it is the extreme
#: actor again, and it fires, and the scene reports a detector failure
#: that is really a bank too small to stage the test. A role that cannot
#: be staged must say so rather than produce a verdict.
THIN_GAMES = 3


def _thin_is_stageable(games: int) -> bool:
    return games >= 2 * THIN_GAMES



def _run_move_scope(bank, scene: Scene, strength: float, games: int,
                    seed: int) -> Dict[str, Any]:
    """A move-scope scene: the eleven style rows read one choice each.

    Running these through the player path would have reported them as
    untested while claiming they passed, so they get their own path and
    their own bar.
    """
    rates: Dict[str, Any] = {}
    corpora: Dict[ControlRole, Corpus] = {}
    for role in ROLES:
        dials = _dials_for(scene, role, strength)
        actor = Actor(key="%s_%s" % (scene.actor_key, role.value),
                      role=role, dials=dials)
        c = synthesize(bank, actor, strength, n_games=games, seed=seed)
        corpora[role] = c
        rates[role.value] = move_scope_rate(c, scene.detector_id)

    # The confounder now shares the full corpus, so it belongs in the
    # comparability check: its positions ARE the others' positions, and
    # only the consequence of an error differs.
    matched = [c for r, c in corpora.items()
               if r is not ControlRole.INSUFFICIENT_EVIDENCE_ACTOR]
    cmp = comparability(matched)

    base = rates[ControlRole.HEALTHY_CONTROL.value]["rate"]
    res = SceneResult(detector_id=scene.detector_id, shape=Shape.PREFERENCE,
                      strength=strength,
                      sample_decisions=min(c.decisions for c in matched),
                      must_not_fire=scene.must_not_fire)
    for role in ROLES:
        r = rates[role.value]
        if r["errors"]:
            res.states[role] = EvalState.ERROR
            res.detail[role] = r["first_error"]
            continue
        if not r["evaluated"]:
            res.states[role] = EvalState.NOT_EXECUTED
            res.detail[role] = "no decision was evaluable"
            continue
        if r["rate"] is None:
            res.states[role] = EvalState.MISSING_DATA
            continue
        if role is ControlRole.HEALTHY_CONTROL:
            # The control's own rate is the baseline, so it cannot be
            # compared with itself. It passes by not being absurd.
            res.states[role] = EvalState.NO_FIRE
            res.effects[role] = r["rate"]
            res.detail[role] = "baseline rate %.3f" % r["rate"]
            continue
        hc = rates[ControlRole.HEALTHY_CONTROL.value]
        pval = two_proportion_p(r["fires"], r["evaluated"],
                                hc["fires"], hc["evaluated"])
        fired = (pval is not None and pval < MOVE_RATE_ALPHA)
        res.states[role] = EvalState.FIRE if fired else EvalState.NO_FIRE
        res.effects[role] = r["rate"]
        res.detail[role] = (
            "rate %.3f vs baseline %.3f, p=%s"
            % (r["rate"], base or 0.0,
               ("%.2g" % pval) if pval is not None else "n/a"))

    judged = list(ROLES)
    # The insufficient-evidence role does not APPLY to a move-scope row.
    # It reports one choice at a time and never makes a player-level
    # claim, so there is nothing for it to abstain from: the layer that
    # aggregates choices into a style owns that floor, and it is not
    # built. Judging the role here failed five style rows for a property
    # they do not have.
    judged.remove(ControlRole.INSUFFICIENT_EVIDENCE_ACTOR)
    thin_ok = False
    verdict = judge_scene(res, {r: "" for r in judged})
    proj = projection_check(scene.detector_id)
    if not proj.get("safe_for_a_preference"):
        verdict.passed = False
        verdict.failures.append(
            "PROJECTION (condition 9): this preference can influence a "
            "plan, so a style can arrive at the player as something to "
            "fix. %s" % proj)
    if not cmp["all_comparable"]:
        verdict.passed = False
        verdict.failures.insert(0, "the roles are not comparable")

    return {
        "detector_id": scene.detector_id, "actor": scene.actor_key,
        "scope": "move", "strength": strength, "games": games,
        "decisions": res.sample_decisions,
        "must_not_fire": scene.must_not_fire,
        "fire_rates": {k: v["rate"] for k, v in rates.items()},
        "fires": {k: v["fires"] for k, v in rates.items()},
        "alpha": MOVE_RATE_ALPHA,
        "evaluated": {k: v["evaluated"] for k, v in rates.items()},
        "top_skip_reason": rates[ControlRole.EXTREME_ACTOR.value][
            "top_skip_reason"],
        "states": {r.value: s.value for r, s in res.states.items()},
        "effects": {r.value: res.effects.get(r) for r in res.states},
        "detail": {r.value: res.detail.get(r, "") for r in res.states},
        "projection": proj,
        "thin_role_staged": thin_ok,
        "thin_role_note": "not applicable to a move-scope row: it makes "
                          "no player-level claim, so the aggregation "
                          "layer owns the evidence floor and is unbuilt",
        "comparable": cmp["all_comparable"],
        "passed": verdict.passed,
        "grade": verdict.grade.value,
        "failures": verdict.failures,
        "scene_unresolved": verdict.scene_unresolved,
        "licensed_by_actor": [r.value for r in verdict.licensed_by_actor],
    }


def _run_one(bank, scene: Scene, strength: float, games: int,
             seed: int) -> Dict[str, Any]:
    """One detector, one strength, all six roles."""
    corpora: Dict[ControlRole, Corpus] = {}
    for role in ROLES:
        dials = _dials_for(scene, role, strength)
        actor = Actor(key="%s_%s" % (scene.actor_key, role.value),
                      role=role, dials=dials)
        corpora[role] = synthesize(bank, actor, strength, n_games=games,
                                   seed=seed)

    # Condition 2, measured. The confounder is deliberately restricted to
    # one context and the insufficient-evidence actor to three games, so
    # neither belongs in the comparability check.
    # The confounder now shares the full corpus, so it belongs in the
    # comparability check: its positions ARE the others' positions, and
    # only the consequence of an error differs.
    matched = [c for r, c in corpora.items()
               if r is not ControlRole.INSUFFICIENT_EVIDENCE_ACTOR]
    cmp = comparability(matched)
    # Comparability is ACROSS roles and cannot see a factor that is a
    # function of another INSIDE the corpus. That gap emptied the warm-up
    # row's slice: every first-in-session game was bullet.
    #
    # Scoped to the factors THIS ROW slices on. Unscoped it blocked 25 of
    # 36 rows on one sweep, because the healthy control wins nearly every
    # game by construction, so `result` is near-constant in his corpus
    # and colour, format and session length each collapse onto it -- and
    # not one of the blocked rows reads colour, format or result.
    ind = factor_independence(
        corpora[ControlRole.HEALTHY_CONTROL],
        factors=factors_of(_slice_keys(scene.detector_id)[0],
                           _slice_keys(scene.detector_id)[1]))

    res = SceneResult(detector_id=scene.detector_id,
                      shape=Shape.FAULT, strength=strength,
                      sample_decisions=min(c.decisions for c in matched),
                      must_not_fire=scene.must_not_fire,
                      reports_strength=scene.reports_strength)
    inj: Dict[str, int] = {}
    for role, c in corpora.items():
        out = run_player_detectors(
            PlayerContext(user_id=c.actor.key, player_data=c.player_data),
            only=[scene.detector_id])
        st, delta, why = state_of(scene.detector_id, out)
        res.states[role] = st
        res.effects[role] = delta
        res.detail[role] = why
        # Which silences are an answer of no, and which are no answer.
        # judge_scene may license only the second, and only when the
        # actor arm in this same scene fired.
        res.unresolved[role] = null_without_power(why)
        inj[role.value] = c.injected_errors

    judged = list(ROLES)
    thin_ok = _thin_is_stageable(games)
    if not thin_ok:
        judged.remove(ControlRole.INSUFFICIENT_EVIDENCE_ACTOR)
    if scene.confound_unstageable:
        judged.remove(ControlRole.CONFOUNDER_CONTROL)
    if scene.reports_strength:
        # A clean player HAS the strength, so his firing is the right
        # answer and he cannot be the negative control.
        judged.remove(ControlRole.HEALTHY_CONTROL)
        if scene.equivalence:
            # And for an EQUIVALENCE strength -- "his quality comes back
            # to normal" -- a uniformly bad player is uniform, so he
            # returns to normal too, and legitimately fires. The weak
            # control is not discriminating here either. The inverted
            # actor, who is NOT uniform across the window, carries the
            # whole negative control.
            judged.remove(ControlRole.WEAK_CONTROL)
    verdict = judge_scene(res, {r: "" for r in judged})
    if ind.get("checked") and not ind["independent"]:
        verdict.passed = False
        verdict.grade = ValidationGrade.NOT_TESTED
        verdict.failures.insert(0, (
            "the corpus confounds two contextual factors, so no slice "
            "comparison on them means anything: %s"
            % [p["slice"] + " -> " + p["confined_to"]
               for p in ind["collapsed_pairs"][:3]]))
    if not cmp["all_comparable"]:
        verdict.passed = False
        verdict.grade = ValidationGrade.NOT_TESTED
        verdict.failures.insert(0, (
            "the roles are not comparable, so the test proves nothing: %s"
            % {k: v["max_spread"] for k, v in cmp["factors"].items()
               if not v["comparable"]}))

    return {
        "detector_id": scene.detector_id,
        "actor": scene.actor_key,
        "strength": strength,
        "games": games,
        "decisions": res.sample_decisions,
        "must_not_fire": scene.must_not_fire,
        "injected_errors": inj,
        "states": {r.value: s.value for r, s in res.states.items()},
        "effects": {r.value: res.effects.get(r) for r in res.states},
        "detail": {r.value: res.detail.get(r, "") for r in res.states},
        "comparable": cmp["all_comparable"],
        "thin_role_staged": thin_ok,
        "factors_independent": ind.get("independent"),
        "collapsed_factor_pairs": ind.get("collapsed_pairs", []),
        "confound_unstageable": scene.confound_unstageable,
        "comparability": cmp,
        "passed": verdict.passed,
        "grade": verdict.grade.value,
        "failures": verdict.failures,
        "scene_unresolved": verdict.scene_unresolved,
        "licensed_by_actor": [r.value for r in verdict.licensed_by_actor],
    }


def _run_metamorphic(bank, scene: Scene, games: int,
                     seed: int) -> List[Dict[str, Any]]:
    """Change one property; verify the answer changes as it must."""
    out: List[Dict[str, Any]] = []
    base = _run_one(bank, scene, 0.90, games, seed)
    base_fired = base["states"].get("extreme_actor") == "FIRE"
    for rel in scene.relations:
        try:
            dials = metamorphic(scene.fault, rel, 0.90)
        except ValueError:
            continue
        actor = Actor(key="%s_mm_%s" % (scene.actor_key, rel),
                      role=ControlRole.EXTREME_ACTOR, dials=dials)
        c = synthesize(bank, actor, 0.90, n_games=games, seed=seed)
        bus = run_player_detectors(
            PlayerContext(user_id=actor.key, player_data=c.player_data),
            only=[scene.detector_id])
        st, delta, why = state_of(scene.detector_id, bus)
        # The relation: after the change the detector must NOT fire. It is
        # only a meaningful result if it fired before the change.
        ok = (st is not EvalState.FIRE)
        out.append({
            "detector_id": scene.detector_id, "relation": rel,
            "expected": METAMORPHIC[rel][1],
            "state_after": st.value,
            "fired_before_change": base_fired,
            "holds": bool(ok),
            "meaningful": bool(base_fired),
            "injected_errors": c.injected_errors,
            "decisions": c.decisions,
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", required=True)
    # 150 -> 300, MEASURED, not raised until it passed.
    #
    # At 150 games the corpus gives a minimum detectable effect of 2.68 to
    # 6.49pp, and these rows claim margins of 2.0 to 5.0pp. So three rows
    # failed the sweep for having no power rather than for being wrong:
    # CG-01-11 and CG-03-05 measured a uniform recoverer at +1.05pp
    # against an mde of 6.49, and CG-04-06 fired on a clean player at
    # +2.18pp against an mde of 2.68. Had that sweep been reported as it
    # stood, three working detectors would be on file as broken.
    #
    # At 300 games: mde 4.42 < margin 5.0 for the two recovery rows, both
    # correctly firing; mde 1.84 < margin 2.0 for the warm-up row, and the
    # clean player correctly silent. 450 games buys little beyond that
    # (3.98 and 1.73), so 300 is where the curve stops paying.
    ap.add_argument("--games", type=int, default=300)
    ap.add_argument("--seed", type=int, default=20261201)
    ap.add_argument("--only", default="", help="comma-separated ids")
    ap.add_argument("--sweep", action="store_true",
                    help="pass 2: find each passer's detection floor")
    ap.add_argument("--metamorphic", action="store_true")
    ap.add_argument("--floor", action="store_true",
                    help="pass 4: measure each detector's evidence floor "
                         "on a clean player instead of choosing one")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    bank = json.load(io.open(a.bank, encoding="utf-8"))
    trunks = len(bank["trunks"])
    nodes = sum(len(t["nodes"]) for t in bank["trunks"])
    print("bank: %d trunks, %d decision nodes, movetime=%sms multipv=%s"
          % (trunks, nodes, bank.get("movetime_ms"), bank.get("multipv")))

    reg = registry()
    want = [s for s in SCENES.values() if s.detector_id in reg]
    if a.only:
        keep = {x.strip() for x in a.only.split(",") if x.strip()}
        want = [s for s in want if s.detector_id in keep]
    want.sort(key=lambda s: s.detector_id)
    missing = [s.detector_id for s in SCENES.values()
               if s.detector_id not in reg]
    print("scenes to run: %d  (authored %d, %d not registered on the bus)"
          % (len(want), len(SCENES), len(missing)))
    print()

    results: List[Dict[str, Any]] = []
    floors: Dict[str, Optional[float]] = {}
    mm: List[Dict[str, Any]] = []

    print("PASS 1 -- the mandatory smoke test, 6 roles at strength 0.90")
    print("=" * 78)
    t0 = time.time()
    for s in want:
        scope = reg[s.detector_id].scope
        r = (_run_move_scope(bank, s, 0.90, a.games, a.seed)
             if scope == "move"
             else _run_one(bank, s, 0.90, a.games, a.seed))
        r["scope"] = scope
        results.append(r)
        st = r["states"]
        tag = ("PASS" if r["passed"]
               else ("BLIND" if r.get("scene_unresolved") else "FAIL"))
        print("%-10s %-4s actor=%-13s healthy=%-9s weak=%-9s conf=%-9s "
              "inv=%-9s thin=%s"
              % (s.detector_id, tag, st.get("extreme_actor"),
                 st.get("healthy_control"), st.get("weak_control"),
                 st.get("confounder_control"), st.get("inverted_actor"),
                 st.get("insufficient_evidence_actor")))
        if not r["passed"]:
            for f in r["failures"][:3]:
                print("             - %s" % f[:150])
    print()
    print("pass 1 took %.0fs" % (time.time() - t0))

    passers = [r["detector_id"] for r in results if r["passed"]]
    blind = [r["detector_id"] for r in results
             if not r["passed"] and r.get("scene_unresolved")]
    broken = [r["detector_id"] for r in results
              if not r["passed"] and not r.get("scene_unresolved")]
    print("passed: %d of %d" % (len(passers), len(results)))
    # A blind scene is a sample that could not test the row, not a row
    # that failed. Reported apart so the two are never added together.
    print("blind (the actor arm never answered, so the scene tested "
          "nothing): %d%s" % (len(blind),
                              ("  " + " ".join(blind)) if blind else ""))
    print("failed on evidence: %d%s"
          % (len(broken), ("  " + " ".join(broken)) if broken else ""))
    licensed = sum(len(r.get("licensed_by_actor") or []) for r in results)
    print("control arms whose unresolved silence the actor arm licensed: "
          "%d" % licensed)

    if a.sweep and passers:
        print()
        print("PASS 2 -- sensitivity: where does each passer stop seeing it?")
        print("=" * 78)
        for s in want:
            if s.detector_id not in passers:
                continue
            floor = None
            for strength in SWEEP[1:]:
                r = (_run_move_scope(bank, s, strength, a.games, a.seed)
                     if reg[s.detector_id].scope == "move"
                     else _run_one(bank, s, strength, a.games, a.seed))
                results.append(r)
                if r["states"].get("extreme_actor") == "FIRE" and r["passed"]:
                    floor = strength
                else:
                    break
            floors[s.detector_id] = floor
            print("  %-10s floor = %s"
                  % (s.detector_id,
                     ("%.0f%% of eligible decisions" % (100 * floor))
                     if floor else "stops below 90%, so 90% is all it sees"))

    if a.metamorphic:
        print()
        print("PASS 3 -- metamorphic: change one property, check the answer")
        print("=" * 78)
        for s in want:
            if reg[s.detector_id].scope == "move":
                continue   # metamorphic relations are about rates over time
            rows = _run_metamorphic(bank, s, a.games, a.seed)
            mm.extend(rows)
            for row in rows:
                if not row["meaningful"]:
                    continue
                print("  %-10s %-22s -> %-12s %s"
                      % (s.detector_id, row["relation"], row["state_after"],
                         "HOLDS" if row["holds"] else "VIOLATED"))

    floors_measured: Dict[str, Any] = {}
    if a.floor:
        print()
        print("PASS 4 -- false alarms on a CLEAN player, by sample size")
        print("=" * 78)
        print("A 2% player with NO behaviour at all. How often does the")
        print("detector claim something about him anyway?")
        print()
        print("I first wrote this as an 'evidence floor' and read it")
        print("backwards: scanning upward, the smallest sample always")
        print("looked clean because the detector is BLIND there, so every")
        print("row reported a floor of 3. The honest reading is the curve")
        print("itself, and the number that matters is the WORST rate.")
        print()
        for sc in want:
            did = sc.detector_id
            scope = reg[did].scope
            if scope == "move":
                floors_measured[did] = {
                    "detector_id": did, "scope": "move", "floor": None,
                    "note": "NO DETECTOR-LEVEL FLOOR EXISTS TO MEASURE. A "
                            "move-scope style row reports one choice at a "
                            "time; it never makes a player-level claim, so "
                            "nothing in the detector layer decides when "
                            "enough choices add up to a style. Whatever "
                            "aggregates them owns that floor, and that "
                            "layer is not built."}
                print("  %-10s move-scope: no detector-level floor to "
                      "measure (see the note)" % did)
                continue

            def _judge(corpus, _did=did):
                out = run_player_detectors(
                    PlayerContext(user_id=corpus.actor.key,
                                  player_data=corpus.player_data),
                    only=[_did])
                st, _, _ = state_of(_did, out)
                if st in (EvalState.ERROR, EvalState.NOT_EXECUTED):
                    return None
                return st is EvalState.FIRE

            m = measure_evidence_floor(
                bank, did, scope, ladder=(3, 8, 20, 50, min(120, a.games)),
                seeds=8, alpha=0.05, judge=_judge)
            floors_measured[did] = m
            lad = " ".join("n=%s:%s" % (k, ("%.0f%%" % (100 * v["rate"]))
                                        if v["rate"] is not None else "-")
                           for k, v in m["ladder"].items())
            worst = max((v["rate"] for v in m["ladder"].values()
                         if v["rate"] is not None), default=None)
            m["worst_false_alarm_rate"] = worst
            flag = ""
            if worst is not None and worst > 0.05:
                flag = "  <-- CLAIMS SOMETHING ABOUT A CLEAN PLAYER"
            print("  %-10s worst %-5s  %s%s"
                  % (did, ("%.0f%%" % (100 * worst)) if worst is not None
                     else "-", lad, flag))

    payload = {
        "ran": time.strftime("%Y-%m-%d %H:%M:%S"),
        "bank": {"trunks": trunks, "nodes": nodes,
                 "movetime_ms": bank.get("movetime_ms"),
                 "multipv": bank.get("multipv")},
        "games_per_corpus": a.games,
        "seed": a.seed,
        "grade_awarded": ValidationGrade.SYNTHETIC_TESTED.value,
        "grade_note": "Passing here is synthetic only. It says the "
                      "algorithm can see the behaviour and nothing about "
                      "real players.",
        "results": results,
        "floors": floors,
        "evidence_floors": floors_measured,
        "metamorphic": mm,
    }
    if a.out:
        with io.open(a.out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=1)
        print()
        print("wrote %s" % a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
