"""Play with Coach 2 said "Yes! Qe6+ is checkmate. Game-ending move."

The user tester hit this on 2026-12-14 (report_2026-12-14.md, item 1) in
`5qr1/5n2/7k/p4Q2/4PNpp/2Bp4/PP3PPP/R4RK1 w`. Qe6+ is not mate: the king
walks to h7 or g5, and the rook can block on g6. Qh5# was the mate, and
the same card said so while badging Qe6+ "Good".

Two things were wrong, and both are tested here:

  * what counted as the answer came from an eval tolerance -- a move
    within 30cp of mate was "solved" -- and an eval does not know whether
    a king is mated;
  * the word "checkmate" came from the pattern's NAME, not from the board.

Nothing in this file calls an engine. python-chess decides what is mate,
which is the point: a mate claim is a fact about the position.
"""
import sys
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from coach_play.punishment_puzzle import evaluate_for_puzzle, evaluate_user_response  # noqa: E402

# The position the tester reached, and the coach move that made it.
BEFORE = "5qr1/5n2/8/p4Q1k/4PNpp/2Bp4/PP3PPP/R4RK1 b - - 0 1"
COACH_MOVE = "Kh6"


def armed():
    before = chess.Board(BEFORE)
    coach = before.parse_san(COACH_MOVE)
    after = before.copy()
    after.push(coach)
    spec = evaluate_for_puzzle(
        board_before_coach=before,
        coach_move=coach,
        board_after_coach=after,
        user_color=chess.WHITE,
        # Qe6+ sits within the old tolerance of the mate, which is what
        # used to let it through as "solved".
        pv_top_moves=[("Qh5", 9999), ("Qe6+", 9980)],
        session_puzzle_count=0,
    )
    assert spec is not None and spec.pattern_type == "mate_in_1"
    return after, spec, {
        "pattern_type": spec.pattern_type,
        "expected_sans": spec.expected_sans,
        "near_miss_sans": spec.near_miss_sans,
        "reveal": spec.reveal,
        "armed_at_fen": after.fen(),
    }


def test_only_a_move_that_mates_counts_as_the_answer():
    after, spec, _ = armed()
    assert spec.expected_sans == ["Qh5#"]
    for san in spec.expected_sans:
        board = after.copy()
        board.push(board.parse_san(san))
        assert board.is_checkmate(), f"{san} was offered as the mate and is not"


def test_the_move_the_tester_played_is_not_called_checkmate():
    _, _, puzzle = armed()
    said = evaluate_user_response(user_move_san="Qe6+", puzzle=puzzle)
    assert said.outcome == "close"
    assert "checkmate" not in said.feedback_text.lower()
    assert "is check, not mate" in said.feedback_text
    # It names where the king really goes, off the board.
    assert "h7" in said.feedback_text and "g5" in said.feedback_text
    assert "Qh5#" in said.feedback_text


def test_the_real_mate_is_called_checkmate():
    _, _, puzzle = armed()
    for san in ("Qh5", "Qh5#"):           # with or without the # the client sends
        said = evaluate_user_response(user_move_san=san, puzzle=puzzle)
        assert said.outcome == "solved" and "is checkmate" in said.feedback_text


def test_a_quiet_move_is_neither_mate_nor_praised():
    _, _, puzzle = armed()
    said = evaluate_user_response(user_move_san="Nf3", puzzle=puzzle)
    assert said.outcome == "missed"
    assert "Yes" not in said.feedback_text
    assert said.feedback_text.count("is mate") <= 1       # the reveal says it once


def test_a_stored_puzzle_with_no_position_never_claims_mate():
    """Puzzles armed before this fix have no fen to check against: the
    coach may still say the move was the one it looked for, and may not
    say it was checkmate."""
    _, _, puzzle = armed()
    puzzle.pop("armed_at_fen")
    said = evaluate_user_response(user_move_san="Qh5#", puzzle=puzzle)
    assert said.outcome == "solved" and "checkmate" not in said.feedback_text.lower()


def test_the_rule_holds_with_the_colours_the_other_way_round():
    """The same position mirrored: the student is Black, and nothing about
    the rule depends on which colour is mating."""
    before = chess.Board(BEFORE).mirror()
    move = chess.Move(
        chess.square_mirror(chess.Board(BEFORE).parse_san(COACH_MOVE).from_square),
        chess.square_mirror(chess.Board(BEFORE).parse_san(COACH_MOVE).to_square),
    )
    after = before.copy()
    after.push(move)
    mate = next(after.san(m) for m in after.legal_moves
                if (lambda b: (b.push(m), b.is_checkmate())[1])(after.copy()))
    imposter = next(after.san(m) for m in after.legal_moves
                    if (lambda b: (b.push(m), b.is_check() and not b.is_checkmate())[1])(after.copy()))
    spec = evaluate_for_puzzle(
        board_before_coach=before, coach_move=move, board_after_coach=after,
        user_color=after.turn, pv_top_moves=[(mate, 9999), (imposter, 9990)],
        session_puzzle_count=0,
    )
    assert spec and spec.expected_sans == [mate]
    puzzle = {"pattern_type": "mate_in_1", "expected_sans": spec.expected_sans,
              "near_miss_sans": spec.near_miss_sans, "reveal": spec.reveal,
              "armed_at_fen": after.fen()}
    assert "checkmate" not in evaluate_user_response(
        user_move_san=imposter, puzzle=puzzle).feedback_text.lower()
    assert "is checkmate" in evaluate_user_response(
        user_move_san=mate, puzzle=puzzle).feedback_text


# ── the badge on the same card (report item 1, folded in by the
#    coordinator on 2026-12-14: missing a mate in one is never "Good") ──

def test_a_move_that_walks_past_mate_in_one_is_not_called_good():
    from chess_verification_layer import quality_after_missed_mate

    before = chess.Board(BEFORE)
    coach = before.parse_san(COACH_MOVE)
    after_coach = before.copy()
    after_coach.push(coach)

    missed = after_coach.copy()
    missed.push(missed.parse_san("Qe6+"))
    for called in ("good", "unknown", "excellent", "best"):
        assert quality_after_missed_mate(after_coach, missed, called) == "mistake"

    # A verdict that already says something went wrong is left alone.
    for called in ("blunder", "mistake", "inaccuracy"):
        assert quality_after_missed_mate(after_coach, missed, called) == called


def test_playing_the_mate_keeps_its_good_badge():
    from chess_verification_layer import quality_after_missed_mate

    before = chess.Board(BEFORE)
    after_coach = before.copy()
    after_coach.push(before.parse_san(COACH_MOVE))
    mated = after_coach.copy()
    mated.push(mated.parse_san("Qh5#"))
    assert quality_after_missed_mate(after_coach, mated, "good") == "good"


def test_an_ordinary_position_is_untouched():
    from chess_verification_layer import quality_after_missed_mate

    board = chess.Board()                       # no mate in one anywhere
    after = board.copy()
    after.push(board.parse_san("e4"))
    assert quality_after_missed_mate(board, after, "good") == "good"
