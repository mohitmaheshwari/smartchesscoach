"""services.position_change: what one move changed on the board (SCOPE_1_4_2).

Made-up positions only. Each test names the coaching fact it protects.
"""
import chess

from services.position_change import capture_gain, changes, winnable


def kinds(facts):
    return [f["kind"] for f in facts]


def test_a_pawn_that_leaves_a_square_opens_the_queens_line():
    # The brief's own example, in a made-up position: the d3 pawn takes on e4,
    # and the queen on d1 now sees the knight on d5 through d3.
    facts = changes("4k3/8/8/3n4/4p3/3P4/8/3QK3 w - - 0 1", "d3e4")
    opened = [f for f in facts if f["kind"] == "line_opened"]
    assert len(opened) == 1
    assert (opened[0]["attacker"], opened[0]["target"], opened[0]["vacated"]) == ("d1", "d5", "d3")
    assert "the move left d3" in opened[0]["text"]
    assert any(f["kind"] == "new_attack" and f["attacker"] == "e4" and f["target"] == "d5" for f in facts)
    threat = [f for f in facts if f["kind"] == "now_winnable" and f["square"] == "d5"]
    assert threat and "under threat" in threat[0]["text"] and threat[0]["owner"] == "Black"


def test_a_piece_left_loose_is_still_winnable_after_the_next_move():
    board = chess.Board("4k3/8/8/3n4/4p3/3P4/8/3QK3 w - - 0 1")
    board.push_uci("d3e4")
    facts = changes(board.fen(), "e8f8")              # Black does nothing for d5
    still = [f for f in facts if f["kind"] == "still_winnable"]
    assert [f["square"] for f in still] == ["d5"]
    assert "can still be won by White" in still[0]["text"]


def test_a_rook_moving_along_its_file_is_not_a_line_opened_onto_itself():
    # The P22.1 case from the 30 Dec run: 11...Re6 was called "line opened".
    facts = changes("4k3/8/8/8/4r3/8/8/4R1K1 b - - 0 1", "e4e6")
    assert "line_opened" not in kinds(facts)
    assert any(f["kind"] == "moved_into_attack" and f["target"] == "e6" and f["attacker"] == "e1"
               for f in facts)


def test_a_pawn_guarded_only_by_its_king_is_not_free():
    # The older exchange counter leaves kings out; that made 131 false facts.
    facts = changes("8/5k2/5p2/8/8/8/8/R5K1 w - - 0 1", "a1f1")
    assert not any(f["kind"] in ("now_winnable", "still_winnable") and f["square"] == "f6"
                   for f in facts)
    board = chess.Board("8/5k2/5p2/8/8/8/8/5RK1 b - - 0 1")
    assert winnable(board, chess.BLACK) == {}


def test_a_pinned_piece_cannot_win_anything():
    board = chess.Board("4k3/4r3/8/8/3b4/8/4N3/4K3 w - - 0 1")   # Ne2 pinned to e1
    assert capture_gain(board, chess.D4) == 0
    assert chess.D4 not in (winnable(board, chess.BLACK) or {})


def test_nothing_is_said_about_loose_pieces_next_to_a_check():
    # A side in check must answer it first; "can no longer be won" would mislead.
    # The rook on a8 could be won before; Rxa8+ takes it with check. Normally
    # that would also say "can no longer be won"; next to a check nothing is.
    facts = changes("r3k3/8/8/8/8/8/1p6/R3K3 w - - 0 1", "a1a8")
    assert "capture" in kinds(facts)
    assert not any(f["kind"].endswith("winnable") for f in facts)


def test_an_unreadable_position_or_illegal_move_gives_nothing():
    assert changes("not a fen", "e2e4") == []
    assert changes(chess.STARTING_FEN, "e2e5") == []
