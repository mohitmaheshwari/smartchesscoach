"""Schema 29: each move row, and the opponent's move kept on it, carries
`position_changes` from services/position_change.py (SCOPE_1_4_2 change 2).
Uses the made-up coach-shape fixture the opponent-context test uses."""
import copy
import json
from pathlib import Path

from services import move_observation_deriver as deriver
from services.position_change import changes

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "coach_shape_opponent_context.json")
                     .read_text(encoding="utf-8"))


def _rows():
    shape = {"move_evaluations": copy.deepcopy(FIXTURE["move_evaluations"]),
             "opponent_move_evaluations": copy.deepcopy(FIXTURE["opponent_move_evaluations"])}
    return deriver.derive_observations_for_game(shape, game_id="fx", user_id="u",
                                                user_color=FIXTURE["user_color"])


def test_schema_is_29_and_the_identity_names_the_fact_module():
    assert deriver.SCHEMA_VERSION == 29
    manifest = json.loads(deriver._deriver_identity_json())
    assert "position_change" in json.dumps(manifest)


def test_every_row_and_its_opponent_move_carry_the_board_facts():
    rows = _rows()
    assert rows and all(isinstance(r.get("position_changes"), list) for r in rows)
    with_opp = [r for r in rows if r.get("opponent_previous")]
    assert with_opp and all(isinstance(r["opponent_previous"].get("position_changes"), list)
                            for r in with_opp)
    assert any(r["position_changes"] for r in rows)


def test_the_stored_facts_are_the_fact_modules_own():
    for row in _rows():
        if row.get("fen_before") and row.get("move_uci"):
            assert row["position_changes"] == changes(row["fen_before"], row["move_uci"])
