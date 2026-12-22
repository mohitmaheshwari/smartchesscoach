"""Whose move is it? The board knows, so nothing else has to work it out.

Eight real answers from the paid runs on 38 students' games handed a move to
the wrong player, or told the student he played a move he did not. Seven share
one shape: the card's strongest move -- always the STUDENT's, because it is his
turn and the engine picked it for him -- was offered to his opponent.

    #5 #15 #66 #84 #86 #96 #110   "Your opponent's strongest move was <the
                                   student's own best move>."
    #38                           "Rf1 was the strongest move, and you found
                                   it." He played Kd1.

Every FEN, played move and sentence below is the row the run used, copied
whole. Nothing is reconstructed: the first draft of this file carried four
FENs I typed from memory and one of them had the wrong side to move.

#81 is the other half of the fault, and it is the one that survived three
rounds of fixes:

    "You should have been looking at d6 ... If your opponent takes the knight
     on d4 with Nxd4, you can take back with exd4."

Nxd4 is a real move -- after the move he PLAYED. After d6, the move the
sentence is about, White has no Nxd4 at all; his captures are Bxf7 and Nxe5.
Every check read one sentence at a time, so the subject stayed behind in the
sentence before and the claim was never checked against anything. The subject
is carried forward now, which is also what closed #75.

The last four tests are the price of the fix. Both false positives it cost on
the way are kept, because both were mine and neither was obvious.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.coach_chat import (  # noqa: E402
    _says_he_played_what_he_did_not,
    _wrong_side_owns_the_move,
    chess_violations,
)
from services.coaching_moment_facts import MomentFacts, MoveOption  # noqa: E402


def _facts(fen, played, best=None, *, played_line=(), best_line=()):
    """Facts shaped as the review path builds them, from a stored row."""
    options = [MoveOption(san=played, eval_cp=-150,
                          line_san=tuple(played_line) or (played,),
                          legal_replies=(), is_played=True,
                          is_engine_best=best is None)]
    if best is not None and best != played:
        options.append(MoveOption(san=best, eval_cp=0,
                                  line_san=tuple(best_line) or (best,),
                                  legal_replies=(), is_played=False,
                                  is_engine_best=True))
    return MomentFacts(fen_before=fen, played_san=played,
                       mover_is_white=chess.Board(fen).turn == chess.WHITE,
                       move_number=20, options=tuple(options),
                       engine={}, stored={})


# The eight rows, verbatim. The curly apostrophe is the model's own.
_GAVE_IT_AWAY = [
    (5, "3R4/1Q6/5P2/8/p1k5/8/P7/6K1 b - - 0 56", "Kc3",
     "Your Kc3 was as good as anything else on the board. Your opponent had "
     "the stronger move, a3."),
    (15, "rnbqkbnr/pppppp1p/6p1/8/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2", "Bg7",
     "Yes\u2014Bg7 was as good as anything else on the board. Your "
     "opponent\u2019s strongest move was c5."),
    (66, "5k2/1p1r2p1/5p2/1R1pp2p/8/P6P/5PP1/5K2 w - - 0 38", "Ke2",
     "Your Ke2 was as good as anything else on the board. Your "
     "opponent\u2019s strongest move was g3."),
    (84, "r2qk2r/ppp2ppp/8/2p1p2n/2B1P3/3PBP1b/PPP2P2/R2QR1K1 b kq - 3 12", "Nf4",
     "Nf4 is as good as anything else on the board, so it works because it "
     "holds its own among the available moves. Your opponent\u2019s strongest "
     "move was Qh4."),
    (86, "4B3/p7/P2kp1P1/1P6/8/4K3/7P/8 b - - 0 49", "Ke7",
     "Your Ke7 was as good as anything else on the board. Your "
     "opponent\u2019s strongest move was e5."),
    (96, "r1q2bk1/pb3p1p/1p3Bp1/3pPp1P/3P1QP1/8/2r3B1/R3R1K1 w - - 0 27", "hxg6",
     "You take the pawn on g6, and hxg6 is as good as anything else on the "
     "board. Your opponent\u2019s strongest choice was Rac1, so this move "
     "works in the sense that it holds up against the best reply."),
    (110, "rnbqkbnr/pppp1ppp/8/4p3/4P3/2N5/PPPP1PPP/R1BQKBNR b KQkq - 1 2", "Nc6",
     "Your Nc6 was as good as anything else on the board. Your "
     "opponent\u2019s strongest move was Nf6."),
]


def test_the_students_own_best_move_is_never_his_opponents():
    """Seven real answers, seven games, one fault."""
    for n, fen, played, said in _GAVE_IT_AWAY:
        held = _wrong_side_owns_the_move(said, _facts(fen, played))
        assert held is not None, f"#{n} went unheld: {said}"
        assert held["check"] == "wrong_side_owns_the_move", f"#{n}"


def test_the_frame_catches_what_the_board_cannot_settle():
    """#5 -- a3 is legal for BOTH sides there, so notation proves nothing.

    A black pawn stands on a4 and a white one on a2. Whatever the position
    allows, the strongest move on a review card is the student's: it is his
    turn and the move was chosen for him. The frame settles what the board
    cannot, which is why this one needs its own rule and not a better parser.
    """
    fen = "3R4/1Q6/5P2/8/p1k5/8/P7/6K1 b - - 0 56"
    board = chess.Board(fen)
    legal_now = {board.san(m) for m in board.legal_moves}
    after = board.copy(stack=False)
    after.push_san("Kc3")
    legal_then = {after.san(m) for m in after.legal_moves}
    assert "a3" in legal_now and "a3" in legal_then, "the premise of this test"

    held = _wrong_side_owns_the_move(
        "Your opponent had the stronger move, a3.", _facts(fen, "Kc3"))
    assert held is not None and held["check"] == "wrong_side_owns_the_move"


def test_he_is_not_told_he_played_a_move_he_did_not():
    """#38 -- "Rf1 was the strongest move, and you found it." He played Kd1."""
    fen = "6n1/3k1p2/2p5/1p2P2p/3B2p1/2P3P1/7r/4K1R1 w - - 0 34"
    facts = _facts(fen, "Kd1", "Rf1")
    said = ("Remember that Kd1 was playable, though there was a slightly "
            "better choice. Rf1 was the strongest move, and you found it.")
    held = [v for v in (_says_he_played_what_he_did_not(s, facts)
                        for s in said.split(". ")) if v]
    assert held and held[0]["check"] == "says_he_played_what_he_did_not"


def test_the_same_praise_for_the_move_he_really_played_is_fine():
    """The refusal above is about WHICH move, not about praising him."""
    fen = "6n1/3k1p2/2p5/1p2P2p/3B2p1/2P3P1/7r/4K1R1 w - - 0 34"
    facts = _facts(fen, "Kd1", "Rf1")
    assert _says_he_played_what_he_did_not(
        "Kd1 was the safe move, and you found it.", facts) is None


def test_a_claim_is_checked_against_the_move_the_sentence_before_named():
    """#81 -- the subject is carried across the full stop.

    This is the one the closed fact list could not catch: every move the
    sentence names is on the list honestly, because Nxd4 really is playable
    after the move he chose. Only the attachment is wrong.
    """
    fen = "r1b1kbnr/pppp1ppp/2n2q2/4p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R b KQkq - 5 4"
    after_best = chess.Board(fen)
    after_best.push_san("d6")
    assert "Nxd4" not in {after_best.san(m) for m in after_best.legal_moves}, \
        "the premise: after d6 there is no Nxd4"

    facts = _facts(fen, "Nd4", "d6",
                   played_line=("Nd4", "Nxd4", "exd4", "Nd5", "Qd8"),
                   best_line=("d6", "Bb3", "Na5"))
    said = ("You should have been looking at d6; that was clearly better than "
            "Nd4. If your opponent takes the knight on d4 with Nxd4, you can "
            "take back with exd4.")
    checks = [v["check"] for v in chess_violations(said, facts=facts,
                                                   read=None, pos=None)]
    assert "opponent_cannot_play_it" in checks, checks


def test_the_very_same_claim_about_the_played_move_is_left_alone():
    """Attachment, not wording.

    Without this, a check that refused every "your opponent takes" sentence
    would pass the test above and the coach would lose a true line.
    """
    fen = "r1b1kbnr/pppp1ppp/2n2q2/4p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R b KQkq - 5 4"
    facts = _facts(fen, "Nd4", "d6",
                   played_line=("Nd4", "Nxd4", "exd4", "Nd5", "Qd8"),
                   best_line=("d6", "Bb3", "Na5"))
    assert _wrong_side_owns_the_move(
        "After Nd4 your opponent takes with Nxd4 and you take back with exd4.",
        facts) is None


def test_a_square_after_a_preposition_is_a_square_not_a_pawn_move():
    """"the knight comes back to d4" is no claim that anybody plays d4.

    A pawn move and a square are spelled the same, and four of the eight
    cases above ARE pawn moves (a3, c5, g3, e5), so they cannot be told apart
    by shape. Only the preposition separates them, and getting this wrong cost
    a true sentence a refusal on the first run of the fix.
    """
    fen = "8/2k5/8/1P6/pr1N1PP1/4K3/8/8 w - - 0 45"
    facts = _facts(fen, "g5", "Nc2", best_line=("Nc2", "Rxb5", "Nd4", "Rb2"))
    better = facts.options[1]
    assert _wrong_side_owns_the_move(
        "Then they play Rxb5 and the knight comes back to d4.",
        facts, better) is None
    # The same token with no preposition in front of it is read as a move.
    assert _wrong_side_owns_the_move(
        "Then they play d4.", facts, better) is not None


def test_a_clause_ends_where_the_other_side_is_named():
    """"costs you a pawn: they take ... with Qxh7" gives Qxh7 to THEM.

    A window that runs past "they" hands the opponent's move to the student
    and refuses a true sentence. The second false positive the fix cost.
    """
    fen = "r1bqk1r1/pp3p1N/2n1pnpQ/2p5/8/8/PPP1PPPP/RN2KB1R b KQq - 0 11"
    facts = _facts(fen, "Nxh7", "Ng4", played_line=("Nxh7", "Qxh7", "Ke7"))
    assert _wrong_side_owns_the_move(
        "Nxh7 costs you a pawn: they take the knight on h7 with Qxh7.",
        facts) is None


def test_a_sentence_naming_no_move_has_nothing_to_own():
    fen = "rnbqkbnr/pppp1ppp/8/4p3/4P3/2N5/PPPP1PPP/R1BQKBNR b KQkq - 1 2"
    assert _wrong_side_owns_the_move(
        "Your opponent is better developed here.", _facts(fen, "Nc6")) is None


if __name__ == "__main__":                                 # pragma: no cover
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
