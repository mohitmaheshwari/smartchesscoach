"""One game, one turning move: the story, the page header and the pick (R153).

A student's review said "The game turned at move 7" in the story and "This is
where the game changed" on move 5. Of 466 local games, 42 named two moves, and
the story named one in 210 games the student had won.
"""
import chess
import pytest

from services.caption_facts import _opp_check_answered_by_hitting_it
from services.card_reason import words_of_the_grade
from services.game_coach_review import compose_story
from services.game_coach_summary import compute_game_summary
from services.student_evidence import turning_move


def _row(n, san, before, loss):
    """White's own move; scores are White's, in centipawns."""
    return {"move_number": n, "move": san, "best_move": "Qe2", "eval_before": before,
            "eval_after": before - loss, "cp_loss": loss, "is_opponent_move": False,
            "fen_before": f"4k3/8/8/8/8/8/8/4K3 w - - 0 {n}"}


# 9.Nd2 is the biggest drop and the opponent gives it back; 12.Nxf1 decides.
LOST = [_row(8, "Nc3", 400, 5), _row(9, "Nd2", 400, 600), _row(10, "Be3", 350, 20),
        _row(11, "a3", 330, 10), _row(12, "Nxf1", 320, 520), _row(13, "Qf2", -210, 15),
        _row(14, "Kxf2", -230, 20)]


def test_the_story_and_the_header_name_the_same_move():
    assert turning_move(LOST, "white", "0-1")["move_number"] == 12
    story = compose_story(LOST, "0-1", "white", "")
    assert story["opener"].endswith("The game turned at move 12 in the opening.")
    assert story["principles"][0]["move_number"] == 12
    assert story["result_arc"]["decided_at_move"] == 12
    head = compute_game_summary(LOST, "0-1", "white")
    assert head["root_cause"] == "You were winning. You let it slip."
    assert head["subline"] == "Move 12 Nxf1 gave it back."


@pytest.mark.parametrize("result", ["1-0", "1/2-1/2"])
def test_a_game_not_lost_has_no_turning_move(result):
    """He can stand lost on the board and still win on the clock."""
    assert turning_move(LOST, "white", result) is None
    story = compose_story(LOST, result, "white", "")
    assert story["opener"].endswith("Your biggest slip was at move 9 in the opening.")
    assert story["result_arc"]["decided_at_move"] is None


def test_one_move_turned_the_game_only_when_it_did():
    level_again = [_row(8, "Nc3", 0, 5), _row(9, "Nd2", 10, 400), _row(10, "Be3", 0, 20),
                   _row(11, "a3", -20, 10), _row(12, "h3", -10, 15)]
    assert turning_move(level_again, "white", "0-1") is None
    assert compute_game_summary(level_again, "0-1", "white")["root_cause"] == "One move cost you a lot."
    decided = level_again[:2] + [_row(10, "Be3", -390, 20), _row(11, "a3", -400, 10)]
    assert compute_game_summary(decided, "0-1", "white")["root_cause"] == "One move turned the game."


@pytest.mark.parametrize("fen,san", [
    # the queen takes on e3 and a pawn takes her: that is a queen, not time
    ("rn2kb1r/ppp2ppp/5n2/2q5/4pPb1/2N1Q3/PPPP2PP/R1B1KBNR b KQkq - 5 8", "Qxe3+"),
    # the pawn check is simply answered by taking the pawn
    ("8/5R2/1p6/1Pb1p1k1/2P5/4P3/5PK1/8 w - - 0 40", "f4+"),
])
def test_a_check_that_gives_something_up_does_not_only_lose_time(fen, san):
    board = chess.Board(fen)
    assert _opp_check_answered_by_hitting_it(board, board.parse_san(san)) is None


@pytest.mark.parametrize("grade,said", [
    ("inaccuracy", "was a small mistake"), ("mistake", "was a mistake"),
    ("serious", "was a bad mistake"), ("blunder", "was a big mistake")])
def test_the_word_is_the_cards_grade(grade, said):
    for other in ("a small mistake", "a mistake", "a bad mistake", "a big mistake"):
        card = f"Rd1 was {other}. Qe2 was better. Nf6 was a mistake they made."
        want = f"Rd1 {said}. Qe2 was better. Nf6 was a mistake they made."
        assert (words_of_the_grade(card, "Rd1", grade) or card) == want
    assert words_of_the_grade("Rd1 hangs the rook.", "Rd1", grade) is None
    assert words_of_the_grade("Rd1 was a mistake.", "Rd1", "good") is None
