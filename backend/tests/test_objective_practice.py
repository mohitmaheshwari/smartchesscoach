"""The objective -> practice connection.

docs/objective_practice_connection_scope.md.

The two real positions used below were selected by the live code from
production on 2026-12-08 and then checked by hand on a board:

  piece_safety  rn3rk1/5ppp/2p5/p3p2n/Pp2P1qb/1B3R2/1PPQNPP1/R1B3K1 w - - 0 17
                White played Rxf7; the black rook on f8 recaptures. A rook
                for a pawn.

  missed_tactic 5rk1/1bq1Nppp/p5n1/1p1p4/2p2r2/P1P5/BP1Q2PP/3R1RK1 b - - 1 22
                A white knight sits on e7 and Black's knight on g6 can take
                it. Black played Kh8.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.objective_practice import (  # noqa: E402
    ASSIST_HINT,
    ASSIST_NONE,
    NO_BOARD_SOURCE,
    OBJECTIVES,
    attempt_record,
    grade_attempt,
    position_reference,
    practice_objective_for,
    select_practice_situation,
)

PIECE_SAFETY_FEN = "rn3rk1/5ppp/2p5/p3p2n/Pp2P1qb/1B3R2/1PPQNPP1/R1B3K1 w - - 0 17"
TACTIC_FEN = "5rk1/1bq1Nppp/p5n1/1p1p4/2p2r2/P1P5/BP1Q2PP/3R1RK1 b - - 1 22"


# ---------------------------------------------------------------------------
# the map itself
# ---------------------------------------------------------------------------
def test_two_objectives_are_connected_not_one():
    """A map with a single entry is not a map (directive section 6)."""
    assert set(OBJECTIVES) == {"piece_safety", "missed_tactic"}


def test_the_unservable_objectives_are_named_with_a_reason():
    """king_safety and time_management must refuse, not improvise."""
    assert set(NO_BOARD_SOURCE) == {"king_safety", "time_management"}
    for topic, (reason, detail) in NO_BOARD_SOURCE.items():
        assert reason and detail
        assert practice_objective_for(topic) is None, (
            f"{topic} must not be servable while it has no board source")


def test_position_reference_never_double_prefixes():
    """Production holds both bare and already-prefixed game ids."""
    assert position_reference("eb669dd27065", 17) == "game_eb669dd27065_m17"
    assert position_reference("game_eb669dd27065", 17) == "game_eb669dd27065_m17"


# ---------------------------------------------------------------------------
# grading: piece safety
# ---------------------------------------------------------------------------
def _piece_safety_situation():
    return {
        "topic_key": "piece_safety",
        "fen": PIECE_SAFETY_FEN,
        "position_id": "game_eb669dd27065_m17",
        "target_moves": None,
        "source": {"game_id": "eb669dd27065", "move_number": 17},
    }


def test_replaying_the_same_mistake_is_not_met():
    graded = grade_attempt(_piece_safety_situation(), "Rxf7")
    assert graded["verdict"] == "not_met"
    assert "rook" in graded["coaching"]
    assert "f7" in graded["coaching"]


def test_a_safe_square_for_the_same_piece_is_met():
    """Rf3-e3 keeps the rook; nothing on e3 can take it."""
    graded = grade_attempt(_piece_safety_situation(), "Re3")
    assert graded["verdict"] == "met", graded
    assert "e3" in graded["coaching"]


def test_a_pawn_move_is_unmeasured_not_a_pass():
    """
    The concept is a knight, bishop, rook or queen walking onto a takeable
    square. Grading a pawn push as "met" would let the student clear the
    objective without facing it.
    """
    graded = grade_attempt(_piece_safety_situation(), "b3")
    assert graded["verdict"] == "unmeasured", graded
    assert "knight, bishop, rook or queen" in graded["coaching"]


def test_an_illegal_move_is_unmeasured():
    graded = grade_attempt(_piece_safety_situation(), "Qh8")
    assert graded["verdict"] == "unmeasured"


# ---------------------------------------------------------------------------
# grading: missed tactic
# ---------------------------------------------------------------------------
def _tactic_situation():
    return {
        "topic_key": "missed_tactic",
        "fen": TACTIC_FEN,
        "position_id": "game_d20d3101_m22",
        "target_moves": ["g6e7"],
        "source": {"game_id": "d20d3101", "move_number": 22},
    }


def test_the_proved_move_is_met_whether_given_as_uci_or_san():
    for move in ("g6e7", "Nxe7"):
        graded = grade_attempt(_tactic_situation(), move)
        assert graded["verdict"] == "met", (move, graded)


def test_another_move_is_not_claimed_to_be_bad():
    """
    The detector proves one move wins. It does not prove the student's move
    loses, so the wording must not say it does.

    This is not hypothetical. The first wording of the recall line said
    "There was something to win and you played Qxf3 instead" -- and the
    position this code picked for a real account had Qxf3 taking White's
    queen. The detector proves a different move wins material; it proves
    nothing about the move played.
    """
    graded = grade_attempt(_tactic_situation(), "Kh8")
    assert graded["verdict"] == "not_met"
    assert "Nxe7" in graded["coaching"]
    assert "may well be playable" in graded["coaching"]
    for forbidden in ("blunder", "mistake", "wrong", "bad", "instead"):
        assert forbidden not in graded["coaching"].lower()


def test_the_recall_line_never_says_the_played_move_won_nothing():
    """A capture of the queen must not be described as winning nothing."""
    from services.objective_practice import OBJECTIVES
    recall = OBJECTIVES["missed_tactic"].recall({"move_san": "Qxf3"})
    assert "Qxf3" in recall
    assert "instead" not in recall.lower()
    assert "there was something to win" not in recall.lower()


def test_a_tactic_situation_with_nothing_proved_grades_nothing():
    situation = dict(_tactic_situation(), target_moves=[])
    graded = grade_attempt(situation, "Nxe7")
    assert graded["verdict"] == "unmeasured"
    assert "cannot prove" in graded["coaching"]


def test_an_unmapped_objective_is_never_graded():
    graded = grade_attempt(dict(_tactic_situation(), topic_key="king_safety"), "Nxe7")
    assert graded["verdict"] == "unmeasured"


# ---------------------------------------------------------------------------
# the attempt record (directive section 9)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("assistance", [ASSIST_NONE, ASSIST_HINT])
def test_the_record_preserves_the_five_things_asked_for(assistance):
    situation = _piece_safety_situation()
    graded = grade_attempt(situation, "Re3")
    row = attempt_record("user_x", situation, "Re3", graded,
                         assistance=assistance, seconds=12.5,
                         session_id="sess_1")
    # exact starting position
    assert row["fen"] == PIECE_SAFETY_FEN
    # objective
    assert row["objective_key"] == "piece_safety"
    assert row["pattern_type"] == "piece_safety"
    # source reference, resolvable
    assert row["position_id"] == "game_eb669dd27065_m17"
    assert row["source_game_id"] == "eb669dd27065"
    assert row["source_move_number"] == 17
    # the actual attempt
    assert row["user_move"] == "Re3"
    assert row["user_move_uci"] == "f3e3"
    # the assistance provided
    assert row["assistance"] == assistance
    # and the verdict it was given, with the words the student saw
    assert row["verdict"] == "met"
    assert row["solved"] is True
    assert row["coach_said"] == graded["coaching"]


def test_the_record_keeps_the_fields_existing_readers_use():
    """
    `training_solve_attempts` already holds 118 rows. Nothing that reads them
    should have to change, so the original field set must still be there.
    """
    situation = _piece_safety_situation()
    graded = grade_attempt(situation, "Rxf7")
    row = attempt_record("user_x", situation, "Rxf7", graded)
    for field in ("user_id", "position_id", "user_move", "user_move_uci",
                  "solved", "time_taken_seconds", "pattern_type",
                  "attempted_at"):
        assert field in row, field
    assert row["solved"] is False


# ---------------------------------------------------------------------------
# selection
# ---------------------------------------------------------------------------
class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    def sort(self, *_args, **_kwargs):
        return self

    async def to_list(self, length=None):
        return self._rows[:length] if length else self._rows

    def __aiter__(self):
        async def gen():
            for row in self._rows:
                yield row
        return gen()


class _Collection:
    def __init__(self, rows):
        self._rows = rows

    def find(self, *_args, **_kwargs):
        return _Cursor(self._rows)


class _Db:
    def __init__(self, observations, attempts=()):
        self.move_observations = _Collection(list(observations))
        self.training_solve_attempts = _Collection(list(attempts))


def _ds_row(game_id="g1", move_number=17):
    return {
        "fen_before": PIECE_SAFETY_FEN,
        "move_san": "Rxf7",
        "move_uci": "f3f7",
        "game_id": game_id,
        "move_number": move_number,
        "color": "white",
        "phase": "middlegame",
        "destination_safety_exact": {
            "fires": True, "destination": "f7",
            "opponent_reply_san": "Rxf7", "moved_piece": "rook",
            "net_material_loss_cp": 400,
        },
    }


@pytest.mark.asyncio
async def test_selection_returns_the_position_and_the_recall():
    db = _Db([_ds_row()])
    out = await select_practice_situation(db, "user_x",
                                          focus={"topic_key": "piece_safety"})
    assert out["has_practice"] is True
    assert out["fen"] == PIECE_SAFETY_FEN
    assert out["to_move"] == "white"
    assert out["position_id"] == "game_g1_m17"
    assert out["recall"] == ("You played Rxf7, putting your rook on f7, "
                             "and Rxf7 took it.")


@pytest.mark.asyncio
async def test_a_position_is_never_served_twice():
    db = _Db([_ds_row(move_number=17)],
             attempts=[{"position_id": "game_g1_m17"}])
    out = await select_practice_situation(db, "user_x",
                                          focus={"topic_key": "piece_safety"})
    assert out["has_practice"] is False
    assert out["reason"] == "all_positions_served"


@pytest.mark.asyncio
async def test_the_board_is_set_from_the_fen_not_the_stored_colour():
    """A row whose colour disagrees with its FEN must not flip the board."""
    row = dict(_ds_row(), color="black")
    db = _Db([row])
    out = await select_practice_situation(db, "user_x",
                                          focus={"topic_key": "piece_safety"})
    assert out["to_move"] == "white"
    assert out["student_color"] == "black"


@pytest.mark.asyncio
@pytest.mark.parametrize("topic,reason", [
    ("king_safety", "no_detector_source"),
    ("time_management", "not_a_board_objective"),
])
async def test_an_objective_with_no_board_source_refuses_honestly(topic, reason):
    db = _Db([_ds_row()])
    out = await select_practice_situation(db, "user_x", focus={"topic_key": topic})
    assert out["has_practice"] is False
    assert out["reason"] == reason
    assert out["topic_key"] == topic


@pytest.mark.asyncio
async def test_no_objective_means_no_practice():
    db = _Db([_ds_row()])
    out = await select_practice_situation(db, "user_x", focus={})
    assert out["has_practice"] is False
    assert out["reason"] == "no_objective"


@pytest.mark.asyncio
async def test_a_student_with_no_qualifying_decision_gets_nothing_invented():
    db = _Db([])
    out = await select_practice_situation(db, "user_x",
                                          focus={"topic_key": "piece_safety"})
    assert out["has_practice"] is False
    assert out["reason"] == "no_qualifying_position"


@pytest.mark.asyncio
async def test_a_tactic_row_that_only_fires_is_skipped():
    """
    `fires` without `coachable` is not an opportunity. A sampled production
    row called Bxe2 a missed chance when the player had taken the same queen
    with another piece, and the detector itself said coachable: false.
    """
    row = {
        "fen_before": TACTIC_FEN, "move_san": "Kh8", "move_uci": "g8h8",
        "game_id": "g9", "move_number": 22, "color": "black",
        "tactic_opportunity": {
            "free_material": {"fires": True, "coachable": False,
                              "chances": ["g6e7"]},
        },
    }
    db = _Db([row])
    out = await select_practice_situation(db, "user_x",
                                          focus={"topic_key": "missed_tactic"})
    assert out["has_practice"] is False
    assert out["reason"] == "no_provable_target", out


@pytest.mark.asyncio
async def test_already_practised_and_unprovable_are_not_the_same_refusal():
    """
    Saying "you have practised them all" when the truth is "nothing in them
    can be proved" would hide a gap in the evidence behind a sign of progress.
    """
    unprovable = {
        "fen_before": TACTIC_FEN, "move_san": "Kh8", "game_id": "g9",
        "move_number": 22, "color": "black",
        "tactic_opportunity": {"free_material": {"fires": True,
                                                 "coachable": False,
                                                 "chances": ["g6e7"]}},
    }
    provable_but_served = {
        "fen_before": TACTIC_FEN, "move_san": "Kh8", "game_id": "g8",
        "move_number": 22, "color": "black",
        "tactic_opportunity": {"free_material": {"fires": True,
                                                 "coachable": True,
                                                 "chances": ["g6e7"]}},
    }
    db = _Db([provable_but_served, unprovable],
             attempts=[{"position_id": "game_g8_m22"}])
    out = await select_practice_situation(db, "user_x",
                                          focus={"topic_key": "missed_tactic"})
    assert out["reason"] == "no_unserved_provable_position", out
    assert "1 were already practised" in out["detail"]
    assert "1 name no" in out["detail"]
