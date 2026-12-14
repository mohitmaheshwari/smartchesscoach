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
# The owner's own game, move 15: Qxf3 here TAKES White's queen, which is why
# the recall line must not say the move won nothing.
QXF3_FEN = "r3kb1r/pp3ppp/2p1pq2/8/1P6/P4Q1P/2PP1PP1/R1B1R1K1 b kq - 0 15"


# ---------------------------------------------------------------------------
# the map itself
# ---------------------------------------------------------------------------
def test_the_objectives_are_connected_not_one():
    """A map with a single entry is not a map (directive section 6).

    `opponent_threats` joined on 2026-12-09, because the owner's own focus is
    king_safety and he was being handed a coaching objective with no practice
    at all. Measured on prod that day: 19,810 observation rows pass its gates
    across 70 users, and of 300 sampled rows per student 182 to 207 produce a
    position it can actually serve.
    """
    assert set(OBJECTIVES) == {"piece_safety", "missed_tactic",
                               "opponent_threats"}


def test_the_unservable_objectives_are_named_with_a_reason():
    """What still has no board source must refuse, not improvise.

    king_safety left this list on 2026-12-09: it now resolves to
    `opponent_threats`, which is named after the primitive that proves it
    (`ignored_opponent_threat`) rather than after counting attackers near a
    king. time_management stays -- how long a move took is not a decision a
    position can put back in front of the student.
    """
    assert set(NO_BOARD_SOURCE) == {"time_management"}
    for topic, (reason, detail) in NO_BOARD_SOURCE.items():
        assert reason and detail
        assert practice_objective_for(topic) is None, (
            f"{topic} must not be servable while it has no board source")


def test_king_safety_now_resolves_to_threat_practice():
    """The gap this closed: his objective had no practice behind it."""
    objective = practice_objective_for("king_safety")
    assert objective is not None
    assert objective.topic_key == "opponent_threats"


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
    # Reworded 2026-12-09, same intent: this situation carries no engine
    # ranking, so nothing here has measured Kh8 and the coach says exactly
    # that rather than the old vague "yours may well be playable too".
    assert graded["evidence"]["measured"] is False
    assert "not measured your move" in graded["coaching"]
    for forbidden in ("blunder", "mistake", "wrong", "bad", "instead"):
        assert forbidden not in graded["coaching"].lower()


def test_the_recall_line_never_says_the_played_move_won_nothing():
    """A capture of the queen must not be described as winning nothing."""
    from services.caption_pipeline import build_practice_recall
    out = build_practice_recall("missed_tactic", {
        "fen_before": QXF3_FEN, "move_san": "Qxf3", "move_uci": "f6f3"})
    assert "Qxf3" in out["text"]
    assert "instead" not in out["text"].lower()
    assert "there was something to win" not in out["text"].lower()


def test_no_chess_prose_is_assembled_in_this_service():
    """
    The recall sentence is chess teaching about a real position, so it is
    built in the central caption layer and board-verified there. The guard
    at backend/scripts/check_caption_sources.py flagged the first version
    and was right; this test keeps it from drifting back.
    """
    import subprocess
    import sys as _sys

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    result = subprocess.run(
        [_sys.executable, "scripts/check_caption_sources.py", "--strict",
         "services/objective_practice.py"],
        cwd=here, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_recall_the_verifier_rejects_falls_back_to_a_neutral_line():
    """A caption that cannot be checked is not shipped because it reads well."""
    from services.caption_pipeline import (
        PRACTICE_RECALL_NEUTRAL, build_practice_recall)

    # No move_san: nothing to build a specific sentence from.
    out = build_practice_recall("piece_safety", {"fen_before": PIECE_SAFETY_FEN})
    assert out["text"] == PRACTICE_RECALL_NEUTRAL
    assert out["verified"] is False
    assert out["violations"]


def test_an_unmapped_objective_gets_the_neutral_line():
    from services.caption_pipeline import (
        PRACTICE_RECALL_NEUTRAL, build_practice_recall)
    out = build_practice_recall("king_safety", {
        "fen_before": PIECE_SAFETY_FEN, "move_san": "Rxf7", "move_uci": "f3f7"})
    assert out["text"] == PRACTICE_RECALL_NEUTRAL
    assert out["verified"] is False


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


class _Analyses:
    """game_analyses: what the game review says about each move."""
    def __init__(self, by_game, cards=None):
        self._by_game = by_game
        self._cards = cards or {}

    async def find_one(self, query, *_args, **_kwargs):
        moves = self._by_game.get(query.get("game_id"))
        if moves is None:
            return None
        doc = {"stockfish_analysis": {"move_evaluations": moves}}
        if query.get("game_id") in self._cards:
            doc["decryption_v5_data"] = self._cards[query.get("game_id")]
        return doc


class _Games:
    def __init__(self, by_id):
        self._by_id = by_id

    async def find_one(self, query, *_args, **_kwargs):
        return self._by_id.get(query.get("game_id"))


class _Db:
    def __init__(self, observations, attempts=(), analyses=None, cards=None,
                 games=None):
        self.move_observations = _Collection(list(observations))
        self.training_solve_attempts = _Collection(list(attempts))
        self.game_analyses = _Analyses(dict(analyses or {}), cards)
        self.games = _Games(dict(games or {}))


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
async def test_a_position_just_practised_is_not_served_again_now():
    from datetime import datetime, timezone
    db = _Db([_ds_row(move_number=17)],
             attempts=[{"position_id": "game_g1_m17", "verdict": "met",
                        "attempted_at": datetime.now(timezone.utc).isoformat()}])
    out = await select_practice_situation(db, "user_x",
                                          focus={"topic_key": "piece_safety"})
    assert out["has_practice"] is False
    assert out["reason"] == "all_positions_resting"


@pytest.mark.asyncio
async def test_a_position_solved_long_ago_comes_back():
    """
    Solving something once is not finishing with it. A coach returns to the
    same moment later to see whether it stuck.
    """
    from datetime import datetime, timedelta, timezone
    long_ago = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    db = _Db([_ds_row(move_number=17)],
             attempts=[{"position_id": "game_g1_m17", "verdict": "met",
                        "attempted_at": long_ago}])
    out = await select_practice_situation(db, "user_x",
                                          focus={"topic_key": "piece_safety"})
    assert out["has_practice"] is True
    assert out["position_id"] == "game_g1_m17"


def test_a_missed_position_rests_far_less_than_a_solved_one():
    """The one they got wrong is the one still worth working on."""
    from datetime import datetime, timedelta, timezone
    from services.objective_practice import position_is_resting
    five_days = datetime.now(timezone.utc) - timedelta(days=5)
    assert position_is_resting({"at": five_days, "verdict": "not_met"}) is False
    assert position_is_resting({"at": five_days, "verdict": "met"}) is True


def test_an_attempt_with_no_timestamp_rests_rather_than_vanishing():
    from services.objective_practice import position_is_resting
    assert position_is_resting({"at": None, "verdict": "met"}) is True
    assert position_is_resting(None) is False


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
    # king_safety was here until 2026-12-09, when it gained practice via
    # `opponent_threats`. It is covered by
    # test_king_safety_now_resolves_to_threat_practice instead.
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
             attempts=[{"position_id": "game_g8_m22", "verdict": "met",
                        "attempted_at": __import__("datetime").datetime.now(
                            __import__("datetime").timezone.utc).isoformat()}])
    out = await select_practice_situation(db, "user_x",
                                          focus={"topic_key": "missed_tactic"})
    assert out["reason"] == "no_unserved_provable_position", out
    assert "1 were recently practised" in out["detail"]
    assert "1 name no provable move" in out["detail"]


# ---------------------------------------------------------------------------
# the coach learns from what happened (directive section 4)
# ---------------------------------------------------------------------------
from services.objective_practice import (  # noqa: E402
    coaching_carry,
    practice_hint,
    recent_strengths,
)


def test_with_no_attempts_the_coach_says_nothing_extra():
    carry = coaching_carry({"attempts": 0})
    assert carry["opening_line"] == ""
    assert carry["offer_hint"] is False


def test_a_miss_changes_what_the_coach_says_next_time():
    carry = coaching_carry({"attempts": 1, "last_verdict": "not_met",
                            "consecutive_missed": 1, "met": 0, "missed": 1})
    assert carry["tone"] == "support"
    assert "caught you" in carry["opening_line"]
    assert carry["offer_hint"] is False


def test_two_misses_in_a_row_make_the_coach_offer_help():
    carry = coaching_carry({"attempts": 2, "last_verdict": "not_met",
                            "consecutive_missed": 2, "met": 0, "missed": 2})
    assert carry["offer_hint"] is True
    assert carry["reason"] == "consecutive_misses"


def test_a_run_of_unaided_successes_moves_the_coach_on():
    carry = coaching_carry({"attempts": 3, "last_verdict": "met",
                            "consecutive_missed": 0, "met": 3,
                            "met_unaided": 3, "missed": 0})
    assert carry["tone"] == "appreciation"
    assert "harder" in carry["opening_line"]
    assert carry["offer_hint"] is False


def test_a_success_that_followed_a_hint_does_not_earn_harder_ground():
    """
    Solving it after being told where to look is progress, not proof the
    student can find it alone. Escalating on that evidence would set them up
    to fail, so the coach gives them the unaided try first.
    """
    carry = coaching_carry({"attempts": 3, "last_verdict": "met",
                            "consecutive_missed": 0, "met": 3,
                            "met_unaided": 0, "last_was_assisted": True,
                            "missed": 0})
    assert carry["reason"] == "last_met_with_help"
    assert "harder" not in carry["opening_line"]
    assert "without the nudge" in carry["opening_line"]
    assert carry["offer_hint"] is False


def test_a_run_counted_from_assisted_solves_is_not_a_run():
    """Three successes, every one of them hinted: still not harder ground."""
    carry = coaching_carry({"attempts": 3, "last_verdict": "met",
                            "consecutive_missed": 0, "met": 3,
                            "met_unaided": 0, "last_was_assisted": True,
                            "missed": 0})
    assert carry["reason"] != "run_of_unaided_successes"


@pytest.mark.asyncio
async def test_history_separates_assisted_from_unaided_successes():
    from services.objective_practice import practice_history
    rows = [
        {"verdict": "met", "assistance": "hint_shown",
         "attempted_at": "2026-12-08T10:00:00+00:00", "position_id": "p1"},
        {"verdict": "met", "assistance": "none",
         "attempted_at": "2026-12-07T10:00:00+00:00", "position_id": "p2"},
    ]
    h = await practice_history(_Db([], attempts=rows), "user_x", "missed_tactic")
    assert h["met"] == 2
    assert h["met_unaided"] == 1
    assert h["met_assisted"] == 1
    assert h["last_was_assisted"] is True


def test_a_hinted_solve_comes_back_sooner_than_an_unaided_one():
    """
    The student has not shown they can find it alone, so the position is not
    put away for a month.
    """
    from datetime import datetime, timedelta, timezone
    from services.objective_practice import position_is_resting
    now = datetime.now(timezone.utc)
    ten_days_ago = now - timedelta(days=10)
    assert position_is_resting(
        {"at": ten_days_ago, "verdict": "met", "assistance": "none"},
        now=now) is True
    assert position_is_resting(
        {"at": ten_days_ago, "verdict": "met", "assistance": "hint_shown"},
        now=now) is False


def test_the_hint_narrows_the_search_without_giving_the_move():
    hint = practice_hint({"topic_key": "missed_tactic",
                          "target_moves": ["g6e7"]})
    assert "e7" in hint
    assert "Nxe7" not in hint and "g6e7" not in hint


def test_the_piece_safety_hint_names_no_square_at_all():
    hint = practice_hint({"topic_key": "piece_safety"})
    assert hint
    assert not any(f"{f}{r}" in hint for f in "abcdefgh" for r in "12345678")


# ---------------------------------------------------------------------------
# relevance (directive section 7)
# ---------------------------------------------------------------------------
from services.objective_practice import (  # noqa: E402
    comparative_claim_holds, student_went_for_the_same_target,
)


def test_a_tactic_position_where_the_move_played_cost_nothing_is_not_served():
    """
    Proving some move wins material does not prove the student's move was a
    mistake. Without the engine's own verdict on the move played, asking
    them to find something better is an unsupported comparison.
    """
    holds, why = comparative_claim_holds("missed_tactic",
                                         {"cp_loss": 20, "eval_after": -30})
    assert holds is False
    assert why == "move_played_cost_nothing"


def test_a_real_error_supports_the_comparison():
    holds, why = comparative_claim_holds("missed_tactic",
                                         {"cp_loss": 431, "eval_after": -45})
    assert holds is True


def test_an_already_decided_position_is_not_served():
    """Mate scores inflate cp_loss; a resigned-level score is not a lesson."""
    holds, why = comparative_claim_holds("missed_tactic",
                                         {"cp_loss": 900, "eval_after": -4200})
    assert holds is False
    assert why == "position_already_decided"


def test_a_missing_engine_verdict_is_not_treated_as_an_error():
    holds, why = comparative_claim_holds("missed_tactic", {"eval_after": -45})
    assert holds is False
    assert why == "no_engine_verdict_on_the_move_played"


QXD6_ROW = {
    # 5rk1/1ppq2p1/3Rp2p/p3p3/P3Pn2/N1P2N1P/1PQ2BP1/6K1 b - - 0 23
    # The student's queen on d7 took White's rook on d6. The proved chance
    # is c7d6 -- the pawn taking the SAME rook.
    "cp_loss": 144, "eval_after": 227, "move_uci": "d7d6", "move_san": "Qxd6",
    "tactic_opportunity": {
        "free_material": {"coachable": True, "chances": ["c7d6"]},
        "mate_in_one": {"coachable": False, "chances": []},
    },
}


def test_a_student_who_captured_the_same_piece_is_not_told_they_missed_it():
    """
    The engine verdict alone said this was a 144cp error, which is true, but
    the lesson attached to the objective is "find what you can win" -- and
    they won it. 12.4% of otherwise-eligible prod rows look like this.
    """
    assert student_went_for_the_same_target(QXD6_ROW) is True
    holds, why = comparative_claim_holds("missed_tactic", QXD6_ROW)
    assert holds is False
    assert why == "student_went_for_the_same_target"


def test_a_different_target_square_still_supports_the_comparison():
    """Positive control: Qxf3 took a queen on f3, the chance wins a rook on
    a1. Different squares, so the comparison stands and is still served."""
    row = {"cp_loss": 431, "eval_after": -45, "move_uci": "f6f3",
           "tactic_opportunity": {
               "free_material": {"coachable": True, "chances": ["f6a1"]}}}
    assert student_went_for_the_same_target(row) is False
    assert comparative_claim_holds("missed_tactic", row)[0] is True


def test_a_promotion_chance_compares_on_the_square_not_the_piece():
    row = {"move_uci": "c7c8q",
           "tactic_opportunity": {
               "free_material": {"coachable": True, "chances": ["b7c8n"]}}}
    assert student_went_for_the_same_target(row) is True


def test_a_row_with_no_played_move_is_not_guessed_at():
    assert student_went_for_the_same_target({"tactic_opportunity": {
        "free_material": {"coachable": True, "chances": ["c7d6"]}}}) is False


def test_piece_safety_needs_a_proved_material_loss():
    assert comparative_claim_holds("piece_safety", {
        "destination_safety_exact": {"net_material_loss_cp": 200}})[0] is True
    assert comparative_claim_holds("piece_safety", {
        "destination_safety_exact": {"net_material_loss_cp": 0}})[0] is False


# ---------------------------------------------------------------------------
# strengths (directive section 6)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_student_with_nothing_to_praise_gets_silence_not_filler():
    db = _Db([])
    assert await recent_strengths(db, "user_x") == []


@pytest.mark.asyncio
async def test_a_good_decision_is_named_with_the_actual_move():
    row = {
        "fen_before": PIECE_SAFETY_FEN, "move_san": "Re3", "move_uci": "f3e3",
        "game_id": "g4", "move_number": 17,
        "destination_safety_exact": {"outcome": "handled",
                                     "moved_piece": "rook",
                                     "destination": "e3"},
    }
    db = _Db([row], analyses={"g4": [
        {"fen_before": PIECE_SAFETY_FEN, "evaluation": "best", "cp_loss": 0}]})
    out = await recent_strengths(db, "user_x", limit=1)
    assert out, "a real successful decision should be appreciated"
    assert "Re3" in out[0]["text"] or "rook on e3" in out[0]["text"]
    assert out[0]["source"]["game_id"] == "g4"


# 14 Dec 2026, the tester: four pages said "in that game you found Kf3 at the
# moment it mattered". 42.Kf3 left the rook on d2 to the king on c3, and the
# review card for it says blunder.
KF3_FEN = "3r4/ppp5/8/8/3p4/2k3K1/P2R4/8 w - - 4 42"


def _kf3_row(**extra):
    return {"fen_before": KF3_FEN, "move_san": "Kf3", "move_uci": "g3f3",
            "game_id": "galsanje", "move_number": 42,
            "found_best_in_critical": True, **extra}


@pytest.mark.asyncio
async def test_a_move_the_review_calls_a_blunder_is_never_praised():
    db = _Db([_kf3_row()], analyses={"galsanje": [
        {"fen_before": KF3_FEN, "evaluation": "blunder", "cp_loss": 900}]})
    assert await recent_strengths(db, "user_x", limit=3) == []


@pytest.mark.asyncio
async def test_a_move_whose_own_grade_was_bad_is_never_praised():
    db = _Db([_kf3_row(execution_quality="inaccuracy", cp_loss=223)],
             analyses={"galsanje": [
                 {"fen_before": KF3_FEN, "evaluation": "best", "cp_loss": 0}]})
    assert await recent_strengths(db, "user_x", limit=3) == []


@pytest.mark.asyncio
async def test_praise_nobody_could_check_is_not_said():
    assert await recent_strengths(_Db([_kf3_row()]), "user_x", limit=3) == []


# Release 72 still praised Kf3 on live: the stored grade passed while the
# review card said "Kf3??". The card has the last word.
@pytest.mark.asyncio
async def test_praise_agrees_with_the_grade_on_the_review_card():
    stored = {"galsanje": [
        {"fen_before": KF3_FEN, "evaluation": "good", "cp_loss": 0,
         "eval_before": -300, "eval_after": -300, "move": "Kf3"}]}
    card = {"fen_before": KF3_FEN, "is_user_move": True, "severity": "blunder",
            "severity_canonical": "blunder"}
    db = _Db([_kf3_row()], analyses=stored, cards={"galsanje": [card]})
    assert await recent_strengths(db, "user_x", limit=3) == []
    card = {**card, "severity": "good", "severity_canonical": "good"}
    db = _Db([_kf3_row()], analyses=stored, cards={"galsanje": [card]})
    assert await recent_strengths(db, "user_x", limit=3), \
        "a move the card calls good keeps its praise"


@pytest.mark.asyncio
async def test_before_the_review_is_built_its_grader_decides():
    """Walking into mate is a blunder even when the drop reads as nothing."""
    db = _Db([_kf3_row()], analyses={"galsanje": [
        {"fen_before": KF3_FEN, "evaluation": "best", "cp_loss": 0,
         "eval_before": -800, "eval_after": -100000, "best_move": "Rf2",
         "move": "Kf3"}]})
    assert await recent_strengths(db, "user_x", limit=3) == []


@pytest.mark.asyncio
async def test_a_move_in_a_long_lost_game_is_not_praised():
    db = _Db([_kf3_row()], analyses={"galsanje": [
        {"fen_before": KF3_FEN, "evaluation": "best", "cp_loss": 0,
         "eval_before": -1000, "eval_after": -1000, "best_move": "Rf2",
         "move": "Kf3"}]})
    assert await recent_strengths(db, "user_x", limit=3) == []


@pytest.mark.asyncio
async def test_a_true_best_move_is_still_praised_before_the_review_is_built():
    row = {"fen_before": PIECE_SAFETY_FEN, "move_san": "Re3", "move_uci": "f3e3",
           "game_id": "g4", "move_number": 17,
           "destination_safety_exact": {"outcome": "handled",
                                        "moved_piece": "rook",
                                        "destination": "e3"}}
    db = _Db([row], analyses={"g4": [
        {"fen_before": PIECE_SAFETY_FEN, "evaluation": "best", "cp_loss": 0,
         "eval_before": 40, "eval_after": 40, "best_move": "Re3", "move": "Re3"}]})
    assert await recent_strengths(db, "user_x", limit=1)


@pytest.mark.asyncio
async def test_a_move_from_a_variant_game_is_never_praised():
    """15 Dec 2026: every page praised Rxe3 from a Racing Kings game."""
    row = {"fen_before": PIECE_SAFETY_FEN, "move_san": "Re3", "move_uci": "f3e3",
           "game_id": "rk1", "move_number": 17,
           "destination_safety_exact": {"outcome": "handled",
                                        "moved_piece": "rook",
                                        "destination": "e3"}}
    analyses = {"rk1": [{"fen_before": PIECE_SAFETY_FEN, "evaluation": "best",
                         "cp_loss": 0, "eval_before": 40, "eval_after": 40,
                         "best_move": "Re3", "move": "Re3"}]}
    racing = {"pgn": '[Event "Rated game"]\n[Variant "Racing Kings"]\n\n1. Be3 Be4 *'}
    db = _Db([row], analyses=analyses, games={"rk1": racing})
    assert await recent_strengths(db, "user_x", limit=3) == []
    labelled = {"opening": "Racing Kings - None", "pgn": ""}
    db = _Db([row], analyses=analyses, games={"rk1": labelled})
    assert await recent_strengths(db, "user_x", limit=3) == []
    standard = {"pgn": '[Event "Rated game"]\n\n1. e4 e5 *'}
    db = _Db([row], analyses=analyses, games={"rk1": standard})
    assert await recent_strengths(db, "user_x", limit=3)


@pytest.mark.asyncio
async def test_the_review_is_matched_on_the_board_not_the_move_counters():
    from services.objective_practice import engine_agrees_it_was_good
    other_counters = KF3_FEN.rsplit(" ", 2)[0] + " 0 1"
    db = _Db([], analyses={"galsanje": [
        {"fen_before": other_counters, "evaluation": "good", "cp_loss": 20},
        {"fen_before": KF3_FEN, "evaluation": "good", "cp_loss": 20,
         "is_opponent_move": True}]})
    assert await engine_agrees_it_was_good(db, _kf3_row()) is True
    db = _Db([], analyses={"galsanje": [
        {"fen_before": KF3_FEN, "evaluation": "excellent", "cp_loss": 60}]})
    assert await engine_agrees_it_was_good(db, _kf3_row()) is False


def test_strengths_carry_no_score_and_no_threshold():
    """
    Directive section 6: no strength scores, no statistical thresholds, no
    classifiers. The module must expose nothing of the kind.
    """
    import services.objective_practice as mod
    for name in dir(mod):
        lowered = name.lower()
        assert "strength_score" not in lowered
        assert "strength_threshold" not in lowered


# ---------------------------------------------------------------------------
# the goal the student reads (directive section 2)
# ---------------------------------------------------------------------------
def test_the_goal_says_what_to_do_and_counts_nothing():
    """
    It used to read "Today: Missed tactic (81% critical) - day 7 of 14".
    The percentage describes our taxonomy and the counter counts a schedule;
    neither tells the student what to do on the next move.
    """
    from services.session_goal_service import _FOCUS_GOALS

    for topic, line in _FOCUS_GOALS.items():
        assert "%" not in line, topic
        assert "critical" not in line.lower(), topic
        assert "day " not in line.lower(), topic
        assert len(line.split()) <= 30, topic
        assert line[0].isupper() and line.rstrip().endswith("."), topic


# --------------------------------------------------------------------------
# The false material claim must not reach the student through practice either.
# Reviewer, 2026-12-09, item 2.
# --------------------------------------------------------------------------

FREE_KNIGHT_FEN = "r1bqkb1r/pppp1ppp/2n5/4p1N1/2B1n3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5"


def test_practice_no_longer_tells_him_a_move_is_proved_to_win_material():
    """The sentence itself, which is the only guaranteed fix.

    Both board provers available on this path were measured against
    FREE_KNIGHT_FEN and NEITHER rejects the bad nomination Nxe4:
    `forced_material_gain` scores it +300 and `material_by_the_end_of` scores
    it +300 as well, because the refutation (d5, forking bishop and knight)
    lands a ply past their horizon. A claim that cannot be made good has to
    stop being made.
    """
    from services.objective_practice import grade_attempt

    graded = grade_attempt(
        {"topic_key": "missed_tactic", "fen": FREE_KNIGHT_FEN,
         "target_moves": ["g5e4"]},
        "Nxf7",
    )
    assert graded["verdict"] == "not_met"
    said = graded["coaching"]
    assert "wins material" not in said, said
    assert "prove" not in said.lower(), said
    # It still names the move, so the lesson survives the correction.
    assert "Nxe4" in said, said


def test_a_nudge_never_asserts_material_is_there():
    from services.objective_practice import practice_hint

    # With no square to point at, the old fallback asserted material.
    nudge = practice_hint({"topic_key": "missed_tactic", "target_moves": []})
    assert "material" not in nudge.lower(), nudge
    assert nudge, "a nudge with nothing to point at should still say where to look"


def test_a_nomination_that_loses_material_is_never_served():
    """Nxh7 grabs a pawn and the rook takes the knight. Not practice."""
    from services.objective_practice import _moves_that_actually_win

    assert _moves_that_actually_win(FREE_KNIGHT_FEN, ["g5h7"]) == []


def test_the_payoff_gate_is_honest_about_what_it_cannot_catch():
    """Pinned as a measurement, not as a wish.

    If a future change makes this gate reject Nxe4, that is an improvement and
    this test should be updated deliberately -- not left asserting a weakness
    that no longer exists. It exists so nobody reads the gate as a defence
    against the position that caused the correction.
    """
    from services.objective_practice import _moves_that_actually_win

    assert _moves_that_actually_win(FREE_KNIGHT_FEN, ["g5e4"]) == ["g5e4"]


def test_the_relevance_check_still_reads_the_raw_nomination():
    """The gate must not leak into the square comparison.

    Applying it inside `_tactic_targets` broke this safeguard: with no FEN on
    the row the payoff prover returns nothing, so a student who HAD taken the
    same piece would have been told they missed it again. Found by this file's
    own tests.
    """
    from services.objective_practice import student_went_for_the_same_target

    row = {"move_uci": "d7d6",
           "tactic_opportunity": {
               "free_material": {"coachable": True, "chances": ["c7d6"]}}}
    assert student_went_for_the_same_target(row) is True
