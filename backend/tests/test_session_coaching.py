"""The in-game half of one coaching objective.

Boards used here were checked by hand on an actual board, not taken from the
detector's word for it.
"""
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coach_play.session_coaching import (  # noqa: E402
    ASK_OPTIONS, ASK_OPTION_KEYS, MAX_ASKS_PER_GAME, SCHEMA_VERSION,
    _opening_line, _reason_follow_up, carry_from_last_session, decide_response,
    decision_record, objective_moment, session_objective, spoken_so_far,
)

# r1bqkb1r/pppp1ppp/2n5/4p1N1/2B1n3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5
# White to move. The black knight on e4 has NO defender, so Nxe4 wins a
# piece outright. Nxf7 is the move the student actually plays here.
FREE_KNIGHT_FEN = "r1bqkb1r/pppp1ppp/2n5/4p1N1/2B1n3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5"
ENGINE_SAYS_ERROR = {"best_move_uci": "g5e4", "evaluation": "blunder",
                     "cp_loss": 300}


def test_the_board_proves_the_chance_and_the_engine_agrees_it_was_missed():
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                         ENGINE_SAYS_ERROR)
    assert m["is_moment"] is True
    assert m["kind"] == "missed"
    assert "g5e4" in m["chances"]
    # verify the claim on the board rather than trusting the prover
    board = chess.Board(FREE_KNIGHT_FEN)
    target = chess.Move.from_uci("g5e4")
    assert board.piece_at(target.to_square) is not None, "nothing on e4 to win"
    board.push(target)
    assert not board.attackers(chess.BLACK, target.to_square), \
        "e4 has a recapturer, so it is not a free piece"


def test_taking_the_chance_is_a_moment_too():
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5e4",
                         ENGINE_SAYS_ERROR)
    assert m["is_moment"] is True
    assert m["kind"] == "taken"


def test_a_proved_chance_the_engine_does_not_call_an_error_is_not_served():
    """
    The board proving a chance existed does not prove that skipping it was
    wrong. Without the engine agreeing, the coach says nothing.
    """
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                         {"best_move_uci": "g5e4", "evaluation": "good",
                          "cp_loss": 10})
    assert m["is_moment"] is False


def test_a_quiet_position_produces_silence():
    m = objective_moment("missed_tactic", chess.STARTING_FEN, "e2e4",
                         {"best_move_uci": "e2e4", "evaluation": "good",
                          "cp_loss": 0})
    assert m["is_moment"] is False
    assert decide_response(m, {})["action"] == "silent"


def test_an_unsupported_objective_stays_out_of_the_game():
    """Time management has no board evidence; it must not invent a moment."""
    m = objective_moment("time_management", FREE_KNIGHT_FEN, "g5f7",
                         ENGINE_SAYS_ERROR)
    assert m["is_moment"] is False
    assert m["reason"] == "objective_not_supported_in_game"


def test_an_unreadable_position_is_not_guessed_at():
    m = objective_moment("missed_tactic", "not a fen", "g5f7", ENGINE_SAYS_ERROR)
    assert m["is_moment"] is False


# ---------------------------------------------------------------------------
# the interruption budget
# ---------------------------------------------------------------------------
def test_the_coach_asks_once_and_then_leaves_him_alone():
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                         ENGINE_SAYS_ERROR)
    assert decide_response(m, {"asks": 0, "remarks": 0})["action"] == "ask"
    spent = decide_response(m, {"asks": MAX_ASKS_PER_GAME, "remarks": 0})
    assert spent["action"] == "silent"
    assert spent["reason"] == "ask_budget_spent"
    # the chance is still kept for the review rather than thrown away
    assert spent["note_for_review"]["kind"] == "missed"


def test_appreciation_has_its_own_budget():
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5e4",
                         ENGINE_SAYS_ERROR)
    assert decide_response(m, {"asks": 0, "remarks": 0})["action"] == "appreciate"
    assert decide_response(m, {"asks": 0, "remarks": 2})["action"] == "silent"


def test_spoken_so_far_ignores_other_sources():
    decisions = [
        {"schema_version": SCHEMA_VERSION, "action": "ask"},
        {"schema_version": SCHEMA_VERSION, "action": "appreciate"},
        {"action": "ask"},                      # some other producer
        {"schema_version": "something_else", "action": "ask"},
    ]
    assert spoken_so_far(decisions) == {"asks": 1, "remarks": 1}


# ---------------------------------------------------------------------------
# the four reasons
# ---------------------------------------------------------------------------
def test_each_reason_leads_somewhere_different():
    replies = {opt["key"]: _reason_follow_up(opt["key"]) for opt in ASK_OPTIONS}
    assert len(set(replies.values())) == len(replies), "two reasons share a reply"
    assert all(replies.values()), "a reason has no reply"
    # not seeing it and seeing it but miscalculating are the two the reviewer
    # named, and they must not be coached the same way
    assert replies["did_not_see"] != replies["saw_it_looked_bad"]
    assert "capture" in replies["did_not_see"]


def test_no_reply_names_a_square_or_a_move():
    """These are claims about the lesson, not the position, so they carry no
    board claim to verify. If one ever does, it belongs in the caption layer."""
    import re
    for key in ASK_OPTION_KEYS:
        text = _reason_follow_up(key)
        assert not re.search(r"\b[a-h][1-8]\b", text), f"{key} names a square"


# ---------------------------------------------------------------------------
# what the next session does with it
# ---------------------------------------------------------------------------
class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    def sort(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    async def to_list(self, length=None):
        return self._rows


class _Sessions:
    def __init__(self, rows):
        self._rows = rows

    def find(self, *a, **k):
        return _Cursor(self._rows)


class _Db:
    def __init__(self, rows):
        self.coach_sessions = _Sessions(rows)


@pytest.mark.asyncio
async def test_the_next_session_opens_from_what_he_said_last_time():
    rows = [{"coaching_decisions": [{
        "schema_version": SCHEMA_VERSION, "objective_key": "missed_tactic",
        "action": "ask", "kind": "missed", "outcome": "saw_it_looked_bad"}]}]
    carry = await carry_from_last_session(_Db(rows), "u1", "missed_tactic")
    assert carry["reason"] == "carried_from_answer"
    assert carry["last_answer"] == "saw_it_looked_bad"
    assert "calculation" in carry["opening_line"]


@pytest.mark.asyncio
async def test_a_different_answer_opens_differently():
    rows = [{"coaching_decisions": [{
        "schema_version": SCHEMA_VERSION, "objective_key": "missed_tactic",
        "action": "ask", "kind": "missed", "outcome": "did_not_see"}]}]
    carry = await carry_from_last_session(_Db(rows), "u1", "missed_tactic")
    assert "capture" in carry["opening_line"]
    assert "calculation" not in carry["opening_line"]


@pytest.mark.asyncio
async def test_a_student_who_took_one_is_told_so():
    rows = [{"coaching_decisions": [{
        "schema_version": SCHEMA_VERSION, "objective_key": "missed_tactic",
        "action": "appreciate", "kind": "taken"}]}]
    carry = await carry_from_last_session(_Db(rows), "u1", "missed_tactic")
    assert carry["reason"] == "took_one_last_game"
    assert carry["opening_line"]


@pytest.mark.asyncio
async def test_a_first_ever_session_invents_no_history():
    carry = await carry_from_last_session(_Db([]), "u1", "missed_tactic")
    assert carry["opening_line"] == ""
    assert carry["reason"] == "no_previous_session"


@pytest.mark.asyncio
async def test_a_store_that_fails_does_not_take_the_game_down():
    class _Broken:
        @property
        def coach_sessions(self):
            raise RuntimeError("mongo is gone")
    carry = await carry_from_last_session(_Broken(), "u1", "missed_tactic")
    assert carry["reason"] == "history_unavailable"


# ---------------------------------------------------------------------------
# the opening line
# ---------------------------------------------------------------------------
def test_the_opening_line_changes_with_what_the_coach_knows():
    lines = {r: _opening_line({"reason": r}) for r in (
        "consecutive_misses", "last_met_with_help", "last_missed",
        "run_of_unaided_successes", "no_attempts_yet")}
    assert len(set(lines.values())) >= 4, "the coach opens the same way regardless"
    assert all(lines.values())
    assert "on your own" in lines["last_met_with_help"]


def test_the_record_keeps_what_the_review_needs():
    moment = {"kind": "missed", "motif": "free_material", "chances": ["g5e4"]}
    rec = decision_record("missed_tactic", 5, {"action": "ask"}, moment,
                          "Hold on a second.", fen_before=FREE_KNIGHT_FEN,
                          move_san="Nxf7")
    for field in ("objective_key", "move_number", "action", "motif", "kind",
                  "chances", "fen_before", "move_san", "coach_said",
                  "delivered_at"):
        assert field in rec, f"{field} is not kept"
    assert rec["outcome"] is None, "the answer must start empty"
    assert rec["schema_version"] == SCHEMA_VERSION
