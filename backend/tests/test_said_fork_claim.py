"""A fork he says he made, read on the board (services/said_on_board.py).

The tester's case (USER_TEST/report_2026-12-14.md, retest at release 119): on
Progress 2 he typed "I was forking their queen and rook" about a knight that
took on f7, and the coach said "Thank you. I will keep that in mind." The f7
knight hit only the queen. A fork claim is now settled on the board, as a
mate claim is: confirmed when true, corrected with what the piece really
hits when not. Every position here is played with python-chess.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import home_two_student as h2  # noqa: E402
from services import progress_two as p2  # noqa: E402
from services import said_on_board as sob  # noqa: E402

# White castled, knight on g5, bishop on c4; Black castled with the rook on
# f8 and no rook on h8. Nxf7 hits the queen on d8 and the pawns on d6 and e5.
NXF7 = "r2q1rk1/ppp2ppp/2np1n2/2b1p1N1/2B1P3/3P4/PPP2PPP/RNBQ1RK1 w - - 0 8"
# Knight on b5; Nc7 hits the rook on a8 and the queen on e8.
NC7 = "r3q1k1/pp3ppp/8/1N6/8/8/PPP2PPP/3R2K1 w - - 0 1"
# Knight on a3; Nb5 sets up Nc7, which it could not play before.
NB5 = "r3q1k1/pp3ppp/8/8/8/N7/PPP2PPP/3R2K1 w - - 0 1"

DAY = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
GAME = {"game_id": "gf", "user_color": "white", "played_at_utc": DAY, "platform": "lichess"}
ROW = {"game_id": "gf", "ply": 15, "move_number": 8, "color": "white", "fen_before": NXF7,
       "move_uci": "g5f7", "missed_pattern": "piece_safety", "subtype": "simple_hang",
       "severity": "critical", "cp_loss": 400}


def said(turns):
    return " ".join(" ".join(t.get("lines") or []) for t in turns if t.get("kind") == "say")


def test_the_positions_are_what_the_tests_say():
    board = chess.Board(NXF7)
    board.push_san("Nxf7")
    hit = {chess.square_name(sq): board.piece_at(sq).symbol()
           for sq in board.attacks(chess.F7) if board.color_at(sq) == chess.BLACK}
    assert hit == {"d8": "q", "d6": "p", "e5": "p"}
    board = chess.Board(NC7)
    board.push_san("Nc7")
    assert {board.piece_at(sq).symbol() for sq in board.attacks(chess.C7)
            if board.color_at(sq) == chess.BLACK} == {"r", "q"}


def test_the_testers_claim_is_corrected_with_what_the_knight_hits():
    c = sob.claim(NXF7, "g5f7", "I was forking their queen and rook")
    assert c["code"] == "aim_fork_not" and c["true"] is False
    assert c["words"] == "Your knight on f7 attacks their queen on d8, but not their rook."


def test_a_fork_with_no_pieces_named_needs_two_pieces_hit():
    c = sob.claim(NXF7, "g5f7", "my knight was going for a fork")
    assert c["code"] == "aim_fork_not"
    assert c["words"] == ("Your knight on f7 attacks only their queen on d8. "
                          "A fork attacks two pieces at once.")


def test_a_real_fork_is_confirmed_and_his_own_knight_is_not_a_target():
    for words in ("forking their queen and rook", "a fork with my knight"):
        c = sob.claim(NC7, "b5c7", words)
        assert c["code"] == "aim_fork" and c["true"] is True and c["now"] is True
        assert c["words"] == "Yes. Your knight on c7 attacks their queen on e8 and their rook on a8."


def test_a_piece_he_names_that_is_not_hit_makes_it_wrong():
    c = sob.claim(NC7, "b5c7", "forking their king and queen")
    assert c["code"] == "aim_fork_not"
    assert c["words"].endswith("but not their king.")


def test_a_fork_he_set_up_is_read_on_his_next_move():
    c = sob.claim(NB5, "a3b5", "setting up a fork of their queen and rook")
    assert c["code"] == "aim_fork" and c["now"] is False and c["fork_san"] == "Nc7"
    assert c["words"] == "Yes. If they did nothing, Nc7 would attack their queen on e8 and their rook on a8."


def test_their_fork_he_did_not_see_is_not_his_claim():
    assert sob.claim(NB5, "a3b5", "I did not see their fork")["code"] == "missed"


def test_progress_two_says_the_correction_not_thank_you():
    one = p2.moment(dict(ROW), None, GAME, "m1")
    assert one and one["played"]["uci"] == "g5f7"
    back = p2.words_back(one, "I was forking their queen and rook")
    assert back["read"] == "aim_fork_not"
    assert back["lines"][0] == "Your knight on f7 attacks their queen on d8, but not their rook."
    assert h2.KEPT not in back["lines"]


def test_home_two_corrects_it_and_asks_him_to_show_his_idea():
    one = p2.moment(dict(ROW), None, GAME, "m1")
    turns = h2.read_said(one, "I was forking their queen and rook", "s1q")
    assert turns[0]["read"] == "aim_fork_not"
    assert "but not their rook" in said(turns)
    assert h2.HEARD_TYPED not in said(turns)
    assert any(t.get("id") == h2.SHOW for t in turns)


def test_the_reply_is_the_same_after_a_reload():
    words = "I was forking their queen and rook"
    assert sob.claim(NXF7, "g5f7", words) == sob.claim(NXF7, "g5f7", words)
