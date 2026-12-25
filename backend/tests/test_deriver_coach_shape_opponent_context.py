"""Play-with-Coach analyses keep BOTH sides in move_evaluations (is_opponent_move
absent) and have no opponent_move_evaluations. The deriver read the opponent only
from that second list, so every coach game had no opponent_previous and its
threat and punish flags were all false (Milestone 1, 1A defect 4).

The fixture is one made-up game. The same game in coach shape must give the same
observations as in import shape: 28 rows with opponent context, 6 threats
answered, 2 opponent blunders punished. Before the fix, coach shape gave 0 / 0 / 0.

6, not 5: this test was written before defect 8 judged a threat on the board.
Checked on the board: moves 28 (Rxd4) and 29 (Rd5) take the attacked rook away
(the threats Bxd8 and Bxd4 are gone), so they now count as answered; move 24
(Rxd7) leaves the g2 pawn that Nf4 attacks, but the engine grades it best, so
under the three-way rule it is neither answered nor ignored.

0 since v29 (services/threat_check.py): a threat call needs the engine facts
the analysis worker stores on each row, and this fixture has none, so no
threat is called either way. Opponent context and punishes are unchanged, and
the second test still proves both shapes give the same flags.
"""
import copy
import json
from pathlib import Path

from services.move_observation_deriver import derive_observations_for_game

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "coach_shape_opponent_context.json")
                     .read_text(encoding="utf-8"))
COLOR = FIXTURE["user_color"]
FLAGS = ("opponent_previous", "responded_to_threat", "ignored_opponent_threat",
         "punished_opponent_blunder", "missed_opponent_blunder")


def _import_shape():
    return {"move_evaluations": copy.deepcopy(FIXTURE["move_evaluations"]),
            "opponent_move_evaluations": copy.deepcopy(FIXTURE["opponent_move_evaluations"])}


def _coach_shape():
    rows = []
    for row in FIXTURE["move_evaluations"] + FIXTURE["opponent_move_evaluations"]:
        r = copy.deepcopy(row)
        r.pop("is_opponent_move", None)          # coach shape: the flag is ABSENT
        rows.append(r)
    rows.sort(key=lambda r: (r["move_number"], 0 if r["fen_before"].split()[1] == "w" else 1))
    return {"move_evaluations": rows}


def _derive(shape):
    return derive_observations_for_game(shape, game_id="coach_shape_fixture",
                                        user_id="u", user_color=COLOR)


def _counts(obs):
    return {k: sum(1 for o in obs if o.get(k)) for k in FLAGS}


def test_coach_shape_gets_opponent_context():
    obs = _derive(_coach_shape())
    assert len(obs) == 29
    c = _counts(obs)
    assert (c["opponent_previous"], c["responded_to_threat"], c["punished_opponent_blunder"]) == (28, 0, 2)


def test_coach_shape_matches_import_shape_move_by_move():
    coach = {o["move_number"]: {k: o.get(k) for k in FLAGS} for o in _derive(_coach_shape())}
    imported = {o["move_number"]: {k: o.get(k) for k in FLAGS} for o in _derive(_import_shape())}
    assert coach == imported

