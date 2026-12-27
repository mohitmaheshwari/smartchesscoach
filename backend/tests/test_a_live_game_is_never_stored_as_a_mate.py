"""A game still being played must never be stored as a checkmate.

Found by reading session a24cec4b on prod (2026-12-27): it carried
`_user_is_mated: true` with `status: active`, `result: null` and an empty
`termination_reason`, on a board that was not checkmate and not even check,
with 32 legal moves. The student was 30 moves into a game that was still going.

Cause: `apply_game_over_to_update` returned early when the game was not over,
which skipped the pop that used to sit at the END of the function, so the
caller's answer to "who was mated" was written to Mongo by
`_append_move_atomically(extra_set=update)`. The flag is set unconditionally on
every coach move, so every ordinary coach move leaked it. Measured on prod:
31 of 568 coach_sessions carried it, 9 of them still active, one at the
position after 1.e4, and it was never stored false.

The existing test for an unfinished board passed an EMPTY update
(test_pwc_measurement.py), so there was no flag there to leak. These tests pass
the flag, which is what the real callers do.

The second file here is the guardian's proof: see `_stored_proof`.
"""
import chess

from routes.coach_play import apply_game_over_to_update


def _proof_of(proof):
    """Imported inside the test so the mate-flag tests above still RUN against
    a build that predates `_stored_proof`, and fail on their own behaviour
    rather than on a collection error that hides them."""
    from routes.coach_play import _stored_proof

    return _stored_proof(proof)


def _mated_board():
    board = chess.Board()
    for san in ["f3", "e5", "g4", "Qh4#"]:
        board.push_san(san)
    assert board.is_checkmate()
    return board


# ---------------------------------------------------------------- the leak

def test_a_game_still_being_played_stores_no_mate_answer():
    """The real shape of the bug: an ordinary coach move on a live board."""
    board = chess.Board()
    board.push_san("e4")
    assert not board.is_game_over()

    update = apply_game_over_to_update(board, {"_user_is_mated": True})

    assert "_user_is_mated" not in update, (
        "the caller's mate answer was written onto a game that is not over"
    )
    # And nothing else pretends the game ended either.
    assert "status" not in update and "result" not in update
    assert "termination_reason" not in update


def test_the_answer_is_dropped_even_when_it_rides_with_real_fields():
    """It must not survive next to the fields a coach move really does set."""
    board = chess.Board()
    board.push_san("e4")

    update = apply_game_over_to_update(
        board, {"coach_move_pending": False, "_user_is_mated": True}
    )

    assert update == {"coach_move_pending": False}


# ------------------------------------------------- still answers correctly

def test_a_checkmate_reads_the_callers_answer_and_keeps_it_out_of_the_row():
    update = apply_game_over_to_update(_mated_board(), {"_user_is_mated": True})

    assert update["result"] == "loss"
    assert update["status"] == "completed"
    assert update["termination_reason"] == "checkmate"
    assert "_user_is_mated" not in update


def test_a_checkmate_the_user_delivered_is_a_win():
    update = apply_game_over_to_update(_mated_board(), {"_user_is_mated": False})

    assert update["result"] == "win"
    assert "_user_is_mated" not in update


def test_a_checkmate_with_no_answer_leaves_the_result_unset():
    """No silent default: a caller that does not say gets no guess."""
    update = apply_game_over_to_update(_mated_board(), {})

    assert update["status"] == "completed"
    assert "result" not in update


# --------------------------------------------- the guardian's proof is kept

def test_a_guardian_row_records_that_the_board_proved_it():
    """The "Are you sure?" lines are board-proved, not caption-verified.

    `_guardian_response` marks them caption_verified false / board_verified
    true, and `_guardian_stop` only speaks for a danger it can prove. Keeping
    only caption_verified made all three guard rows on session a24cec4b read as
    unverified when all three were true on the board.
    """
    row = _proof_of({"caption_verified": False, "board_verified": True})

    assert row["board_verified"] is True
    assert row["caption_verified"] is False


def test_an_advisory_row_still_records_its_caption_check_and_rule():
    row = _proof_of(
        {"caption_verified": True, "board_verified": True, "rule_name": "R12_blunder"}
    )

    assert row["caption_verified"] is True
    assert row["rule_name"] == "R12_blunder"


def test_a_decision_with_no_proof_claims_nothing():
    for empty in (None, {}):
        row = _proof_of(empty)
        assert row["caption_verified"] is False
        assert row["board_verified"] is False
        assert row["rule_name"] is None


# ------------------------------------- what the cleanup script may delete

def test_the_cleanup_only_spares_a_game_that_really_ended_in_mate():
    """The predicate that decides which stored flags get removed.

    It must be strict in BOTH directions: a live game loses the flag, and a
    real checkmate keeps it. `status: completed` on its own is not evidence of
    a mate -- a resignation and a draw are completed too.
    """
    from scripts.clear_leaked_mate_flag import _really_ended_in_mate

    # The session this was found on: live game, no ending recorded.
    assert not _really_ended_in_mate(
        {"status": "active", "result": None, "termination_reason": ""}
    )
    # Completed, but not by mate: resignation, draw, abandonment.
    assert not _really_ended_in_mate({"status": "completed", "result": "loss"})
    assert not _really_ended_in_mate(
        {"status": "completed", "result": "draw", "termination_reason": "stalemate"}
    )
    assert not _really_ended_in_mate({"status": "abandoned", "result": None})
    # A reason with no result is a half-written ending, not proof.
    assert not _really_ended_in_mate(
        {"status": "completed", "result": None, "termination_reason": "checkmate"}
    )
    # A real checkmate keeps its flag.
    assert _really_ended_in_mate(
        {"status": "completed", "result": "loss", "termination_reason": "checkmate"}
    )
    assert _really_ended_in_mate(
        {"status": "completed", "result": "win", "termination_reason": "checkmate"}
    )
