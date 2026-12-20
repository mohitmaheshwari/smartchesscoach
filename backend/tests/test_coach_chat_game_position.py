"""The board the game-review chat talks about is built from the game, not the page.

Ask your coach in Game Review, v1 (ASK_YOUR_COACH_GAME_REVIEW.md, 20 Dec).
The page sends a move number. If it could send a position, it could ask the
coach about a game this student never played, so these tests are mostly about
what position_from_game REFUSES.
"""
import chess
import pytest

from services.coach_chat import position_from_game, subject_of

# 1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 -- the Fried Liver
# position every 1200 reaches. Black (the student here) has just played Nxd5.
PGN = ("[Event \"Casual\"]\n[White \"them\"]\n[Black \"him\"]\n\n"
       "1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 6. Nxf7 Kxf7 0-1")
GAME = {"pgn": PGN, "user_color": "black"}


def test_the_board_is_the_one_after_the_move_he_is_looking_at():
    pos = position_from_game(GAME, ply=10)       # 5...Nxd5
    assert pos is not None
    assert pos.moves[-1].san == "Nxd5"
    assert pos.board.fen() == chess.Board(pos.fen).fen()
    # White to move, because Black has just moved.
    assert pos.board.turn == chess.WHITE


def test_a_later_move_is_not_on_the_board_he_is_looking_at():
    pos = position_from_game(GAME, ply=10)
    assert [m.san for m in pos.moves][-1] == "Nxd5"
    assert "Nxf7" not in [m.san for m in pos.moves]


def test_his_moves_are_his_whichever_colour_he_had():
    pos = position_from_game(GAME, ply=10)
    his = [m.san for m in pos.moves if m.by_student]
    assert his == ["e5", "Nc6", "Nf6", "d5", "Nxd5"]
    assert pos.student_white is False


def test_a_finished_game_may_name_the_best_move():
    # `over` is what stops describe_move withholding the better move. In a
    # live game it must withhold it; here the game is already lost.
    assert position_from_game(GAME, ply=10).over is True


def test_no_pgn_is_no_board_rather_than_an_empty_one():
    assert position_from_game({"pgn": "", "user_color": "white"}) is None
    assert position_from_game(None) is None
    assert position_from_game({"pgn": "not a game at all"}) is None


def test_a_move_he_tried_lands_on_the_board_as_his():
    pos = position_from_game(GAME, ply=9, tried=["Nxd5"])    # after 5. exd5
    assert pos.moves[-1].san == "Nxd5"
    assert pos.moves[-1].by_student is True


def test_an_illegal_tried_move_is_refused_not_skipped():
    # If it were skipped, the move after it would be read onto a position it
    # was never played in.
    pos = position_from_game(GAME, ply=9, tried=["Qh4", "Nxd5"])
    assert [m.san for m in pos.moves][-1] == "exd5"          # nothing was added


def test_the_stored_cost_rides_along_so_no_engine_runs_for_his_own_game():
    before = position_from_game(GAME, ply=10).moves[-1].fen_before
    pos = position_from_game(GAME, ply=10, costs={before: 310})
    assert pos.moves[-1].cost_cp == 310


def test_where_did_i_lose_this_game_finds_his_worst_move():
    before = position_from_game(GAME, ply=10).moves[-1].fen_before
    pos = position_from_game(GAME, ply=12, costs={before: 310})
    found = subject_of("Where did I lose this game?", pos)
    assert found.kind == "played"
    assert found.san == "Nxd5"


def test_why_is_this_move_bad_is_about_the_move_he_is_looking_at():
    pos = position_from_game(GAME, ply=10)
    found = subject_of("Why is this move bad?", pos)
    assert found.kind == "played"
    assert found.san == "Nxd5"


def test_on_an_opponent_move_the_question_is_about_the_position():
    pos = position_from_game(GAME, ply=9)                   # 5. exd5, theirs
    found = subject_of("What are they threatening?", pos)
    assert found.kind == "board"
    assert found.fen == pos.fen


def test_a_finished_game_never_hides_a_move_as_merely_considered():
    # "considering" is the live-game kind, the one the coach must not answer
    # with a better move. A reviewed game has no such position.
    pos = position_from_game(GAME, ply=10)
    assert subject_of("Should I play Nf6?", pos).kind != "considering"


@pytest.mark.parametrize("ply", [0, None])
def test_ply_zero_is_the_start_which_has_nothing_to_talk_about(ply):
    pos = position_from_game(GAME, ply=ply)
    if ply == 0:
        assert pos is None
    else:
        assert pos is not None and len(pos.moves) == 12   # the whole game
