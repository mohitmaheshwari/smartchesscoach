"""An ignored_king_attack label stored before 131699d70 never reaches a student.

R148 gate (FOUNDATION/m9/9G_R148/report.md, section 5): S11's week step "Not
answering an attack on the king" ran on all six days, resting on four rows
labelled before the label had to show the engine going at the king. All four
fail the new rule. Mohit, 18 Dec: "Keep the historical data rebuild separate,
provided incorrect old labels cannot reach students." So every reader fails
closed on an old king label, and the rebuild can come later.

A row says which code made it (deriver_identity.dependencies). A row made
before cognitive_gap_subtypes was in that list carries the old label.
"""
import ast
import pathlib

import pytest

from services import coach_plan_service as cp
from services import detector_quality as dq
from services import player_coach_file as pcf
from services import player_plan_week as ppw
from services.cognitive_gap_subtypes import (
    KING_LABEL_IDENTITY_FIELD,
    backed_king_label_query,
    king_label_is_backed,
    without_unbacked_king_labels,
)

KING = "gap:king_safety:ignored_king_attack"
STEP = f"habit:{KING}"
OLD_IDENTITY = {"dependencies": {"move_observation_deriver": {}, "tactic_tags": {}}}
NEW_IDENTITY = {"dependencies": {"move_observation_deriver": {}, "cognitive_gap_subtypes": {}}}


def _row(identity, *, game="g1", subtype="ignored_king_attack", ply=10):
    row = {"game_id": game, "ply": ply, "move_number": ply // 2, "fen_before": "8/8/8/8/8/8/8/K6k w - - 0 1",
           "move_uci": "a1a2", "missed_pattern": "king_safety", "subtype": subtype, "eval_before": 0}
    if identity is not None:
        row["deriver_identity"] = identity
    return row


# ----------------------------------------------------------------- the rule

def test_an_old_king_label_is_not_backed():
    assert not king_label_is_backed(_row(OLD_IDENTITY))


def test_a_king_label_from_the_current_code_is_backed():
    assert king_label_is_backed(_row(NEW_IDENTITY))


def test_a_row_read_without_its_identity_is_not_trusted_for_this_label():
    assert not king_label_is_backed(_row(None))


def test_every_other_label_passes_untouched():
    assert king_label_is_backed(_row(OLD_IDENTITY, subtype="simple_hang"))
    assert king_label_is_backed(_row(None, subtype="missed_mate"))


def test_emptying_keeps_the_category_as_a_re_derive_would():
    old, new = without_unbacked_king_labels([_row(OLD_IDENTITY), _row(NEW_IDENTITY)])
    assert old["subtype"] is None and old["missed_pattern"] == "king_safety"
    assert new["subtype"] == "ignored_king_attack"


def test_count_queries_count_only_backed_king_labels():
    q = backed_king_label_query({"user_id": "u", "missed_pattern": "king_safety",
                                 "subtype": "ignored_king_attack"})
    assert q[KING_LABEL_IDENTITY_FIELD] == {"$exists": True}
    other = {"user_id": "u", "subtype": "simple_hang"}
    assert backed_king_label_query(other) == other


# ------------------------------------------------------ plan, habit and week

def test_an_old_king_row_is_no_problem_and_a_new_one_is():
    assert cp.quality_id(_row(OLD_IDENTITY)) is None
    assert cp.quality_id(_row(NEW_IDENTITY)) == KING


def test_old_king_rows_never_become_the_habit():
    games = {g: {"game_id": g, "outcome": "loss", "user_color": "white", "played_at": "2026-12-0%s" % i}
             for i, g in enumerate(("g1", "g2", "g3", "g4"), start=1)}
    rows = [_row(OLD_IDENTITY, game=g, ply=20 + i) for i, g in enumerate(games)]
    assert all(p["quality_id"] != KING for p in cp.rank_problems(games, rows))
    fresh = [_row(NEW_IDENTITY, game=g, ply=20 + i) for i, g in enumerate(games)]
    assert cp.rank_problems(games, fresh)[0]["quality_id"] == KING


def test_the_plan_sanitizer_drops_an_old_king_label():
    safe = dq.sanitize_plan_observation(_row(OLD_IDENTITY))
    assert safe["subtype"] is None
    assert dq.sanitize_plan_observation(_row(NEW_IDENTITY))["subtype"] == "ignored_king_attack"


def test_a_week_locked_on_the_king_step_is_dropped_when_the_plan_no_longer_has_it():
    plan = {"steps": [{"key": "habit:gap:missed_tactic:missed_mate", "title": "mates"}]}
    week = {"step_key": STEP, "step": {"key": STEP, "title": "Not answering an attack on the king"}}
    assert ppw.gone_step(plan, STEP)
    shown = ppw.apply_week(plan, week)
    assert [s["key"] for s in shown["steps"]] == ["habit:gap:missed_tactic:missed_mate"]


def test_a_king_step_the_live_plan_still_has_stays_the_week_step():
    plan = {"steps": [{"key": "habit:gap:missed_tactic:missed_mate"}, {"key": STEP}]}
    week = {"step_key": STEP, "step": {"key": STEP}}
    assert not ppw.gone_step(plan, STEP)
    assert ppw.apply_week(plan, week)["steps"][0]["key"] == STEP


def test_a_stored_file_from_before_the_fix_loses_its_king_habit():
    doc = {"schema_version": 9, "habit": {"quality_id": KING, "label": "Not answering an attack on the king"},
           "habit_check": {"state": "same"},
           "plan": {"steps": [{"key": STEP}, {"key": "habit:gap:missed_tactic:missed_mate"}]},
           "progress": [{"quality_id": KING}, {"quality_id": "gap:missed_tactic:missed_mate"}]}
    out = pcf.without_unbacked_king_habit(doc)
    assert out["habit"] is None and out["habit_check"] is None
    assert [s["key"] for s in out["plan"]["steps"]] == ["habit:gap:missed_tactic:missed_mate"]
    assert [p["quality_id"] for p in out["progress"]] == ["gap:missed_tactic:missed_mate"]
    assert pcf.student_read(out).get("habit") in (None, {})


def test_a_file_built_after_the_fix_keeps_its_king_habit():
    doc = {"schema_version": pcf.SCHEMA_VERSION, "habit": {"quality_id": KING}}
    assert pcf.SCHEMA_VERSION >= pcf.KING_LABEL_BACKED_SCHEMA
    assert pcf.without_unbacked_king_habit(doc)["habit"]["quality_id"] == KING


# ------------------------------------------------- no reader forgets the field

BACKEND = pathlib.Path(__file__).resolve().parent.parent


def _projections_with_subtype():
    """Every dict literal in services/ and routes/ that projects "subtype": 1."""
    found = []
    for folder in ("services", "routes"):
        for path in sorted((BACKEND / folder).glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Dict):
                    continue
                keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
                values = {k.value: v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant)}
                v = values.get("subtype")
                if "subtype" in keys and isinstance(v, ast.Constant) and v.value == 1:
                    found.append((f"{folder}/{path.name}:{node.lineno}", keys))
    return found


def test_every_read_that_fetches_the_subtype_also_fetches_its_identity():
    """A new reader that projects the subtype without the identity would read
    every king label as unbacked (fail closed) -- but it would also never show
    a backed one. Either way it must be added on purpose."""
    found = _projections_with_subtype()
    assert found, "the scan found nothing; it is broken"
    missing = [where for where, keys in found if KING_LABEL_IDENTITY_FIELD not in keys]
    assert not missing, missing


# --------------------------------------- a stored schema-9 file is not served

def test_home_does_not_serve_a_schema_9_file_with_an_old_king_habit(monkeypatch):
    """playwithcoach, 18 Dec: files built at R145 say schema 9 and were served
    as stored, so the habit picked from old king rows reached the page. The
    bump to 10 makes Home rebuild it (through the guarded readers) instead."""
    import asyncio
    import routes.home as home

    stored = {"user_id": "u", "schema_version": 9, "source": {"analysed_games_read": 30},
              "habit": {"quality_id": KING, "label": "Not answering an attack on the king"},
              "plan": {"steps": [{"key": STEP, "title": "Not answering an attack on the king"}]}}

    class Coll:
        async def find_one(self, *a, **k):
            return dict(stored)

    class Db:
        def __getitem__(self, name):
            return Coll()

    built = []

    async def build(db, uid):
        built.append(uid)

    monkeypatch.setattr(home, "db", Db())
    monkeypatch.setattr(pcf, "build_and_store", build)

    async def run():
        out = await home.coach_file_for("u")
        await asyncio.sleep(0)           # let the background build start
        return out

    out = asyncio.run(run())
    assert out == {"enabled": True, "state": "building"}
    assert "attack on the king" not in str(out)
    assert built == ["u"]


# ------------------------------------- an old row re-checked on its own line

# After 24.Ng5 Black has three legal checks; only the engine's reply decides.
REAL_KING_ATTACK = "r5k1/5ppp/8/8/7q/5N2/5PP1/R4RK1 w - - 0 24"


def _old_ng5():
    row = _row(OLD_IDENTITY)
    row.update(fen_before=REAL_KING_ATTACK, move_uci="f3g5", move_number=24)
    return row


def test_an_old_row_whose_engine_reply_checks_is_kept():
    from services.cognitive_gap_subtypes import recheck_unbacked_king_rows

    row = _old_ng5()
    kept = recheck_unbacked_king_rows([row], {("g1", 24, "f3g5"): ["Qh2+", "Kf1"]})
    assert kept == 1 and king_label_is_backed(row)
    assert cp.quality_id(row) == KING


def test_an_old_row_whose_engine_reply_is_quiet_stays_dropped():
    from services.cognitive_gap_subtypes import recheck_unbacked_king_rows

    row = _old_ng5()
    assert recheck_unbacked_king_rows([row], {("g1", 24, "f3g5"): ["h6", "Nf3"]}) == 0
    assert cp.quality_id(row) is None


def test_an_old_row_with_no_stored_line_stays_dropped():
    from services.cognitive_gap_subtypes import recheck_unbacked_king_rows

    row = _old_ng5()
    assert recheck_unbacked_king_rows([row], {}) == 0
    assert not king_label_is_backed(row)


def test_the_coach_file_build_re_checks_old_rows_from_the_stored_lines():
    rows = [_old_ng5(), {**_old_ng5(), "game_id": "g2"}]

    class Coll:
        def find(self, query, projection):
            assert query == {"game_id": {"$in": ["g1", "g2"]}}
            return [{"game_id": "g1", "stockfish_analysis": {"move_evaluations": [
                        {"move_number": 24, "move_uci": "f3g5", "pv_after_played": ["Qh2+"]}]}},
                    {"game_id": "g2", "stockfish_analysis": {"move_evaluations": [
                        {"move_number": 24, "move_uci": "f3g5", "pv_after_played": ["h6"]}]}}]

    class Db:
        game_analyses = Coll()

    assert pcf.recheck_old_king_rows_sync(Db(), rows) == 1
    assert [cp.quality_id(r) for r in rows] == [KING, None]
