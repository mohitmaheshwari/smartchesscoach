"""The two or three sentences said before a game is opened on a phone."""
import chess
import pytest

from services.game_ledger import CLAMP, build_timeline
from services.game_opening_words import opening, opening_words, piece_taken_for_good

EMPTY = {"outcome": "loss", "curve": [0, -20, -400], "events": [], "finish": {}}


def fen_after(*moves):
    board = chess.Board()
    for san in moves:
        board.push_san(san)
    return board.fen()


def slip(number, san, reply, fen, before=0, after=-600):
    return {"kind": "your_mistake", "move_number": number, "san": san, "fen_before": fen,
            "eval_before": before, "eval_after": after, "punished": True,
            "danger": {"kind": "piece", "reply": reply}, "evidence": {"their_reply": reply, "best": "Nf3"}}


def row(number, san, fen, line):
    return {"move_number": number, "move": san, "fen_before": fen, "pv_after_played": line}


QUEEN_GIVEN = fen_after("e4", "e5", "Qh5", "Nc6")


def test_a_lost_piece_is_named_and_so_is_the_habit():
    words = opening_words(
        {**EMPTY, "events": [slip(3, "Qxe5+", "Nxe5", QUEEN_GIVEN)]},
        [row(3, "Qxe5+", QUEEN_GIVEN, ["Nxe5", "Nf3"])], "white")
    assert words == ["This game went wrong early.", "Qxe5+ lost your queen.",
                     "Before you move, check what they can take."]


def test_the_same_piece_lost_twice_is_another_one():
    first = fen_after("Nf3", "d6", "Nc3", "a6")           # Ne5 dxe5
    second = fen_after("Nf3", "d6", "Ne5", "dxe5", "Nc3", "a6")  # Nd5 Qxd5
    words = opening_words(
        {**EMPTY, "events": [slip(3, "Ne5", "dxe5", first), slip(4, "Nd5", "Qxd5", second, -150)]},
        [row(3, "Ne5", first, ["dxe5", "e4"]), row(4, "Nd5", second, ["Qxd5", "e4"])], "white")
    assert words[1] == "Ne5 lost a knight, and then Nd5 lost another knight."


def test_a_piece_that_is_taken_back_was_not_lost():
    board = chess.Board(fen_after("e4", "e5", "Nf3", "Nc6", "Bb5", "a6"))
    assert piece_taken_for_good(board, "Bxc6", "dxc6") is None
    assert piece_taken_for_good(board, "Bxc6") is None          # any legal recapture counts
    words = opening_words(
        {**EMPTY, "events": [slip(3, "Qxe5+", "Nxe5", QUEEN_GIVEN)]}, [], "white")
    assert "lost" not in words[1]                                # no stored line, no claim
    assert len(words) <= 3


def test_their_mistake_is_the_gift_it_was():
    fen = fen_after("e4", "d5", "e5")
    words = opening_words(
        {"outcome": "win", "curve": [0, -400, 600], "finish": {}, "events": [{
            "kind": "their_mistake", "move_number": 4, "san": "Qh4", "fen_before": fen_after("e4", "e5", "Nf3"),
            "eval_before": -100, "eval_after": 700, "taken": True, "your_answer": "Nxh4", "evidence": {}}]},
        [row(5, "Nxh4", fen, [])], "white")
    assert words[:2] == ["You were losing this game, and you came back to win it.",
                         "Qh4 left their queen loose, and you took it with Nxh4."]


@pytest.mark.parametrize("ledger", [
    {"outcome": "loss", "curve": [0, -4, 0], "events": [], "finish": {}},
    {"outcome": "win", "curve": [0, 90], "events": [], "finish": {"termination": "resignation"}},
])
def test_a_result_nothing_explains_is_left_alone(ledger):
    assert opening_words(ledger, [], "white") == []


def test_a_checkmate_by_black_ends_the_curve_won():
    """Stored as +10000 whichever side gave it, so a game Black won by mate
    read as one that ended lost, and the student was told they came back."""
    fen = fen_after("f3", "e5", "g4")
    point = build_timeline([{"move_number": 2, "move": "Qh4#", "fen_before": fen, "fen_after": fen_after("f3", "e5", "g4", "Qh4#"),
                             "eval_before": -900, "eval_after": 10000, "cp_loss": 0}], "black")[-1]
    assert point["eval_after"] == CLAMP


def test_the_moves_to_walk_through_are_the_ones_just_named():
    first = fen_after("Nf3", "d6", "Nc3", "a6")
    second = fen_after("Nf3", "d6", "Ne5", "dxe5", "Nc3", "a6")
    unnamed = slip(9, "h3", "Bxh3", chess.STARTING_FEN, -900, -1000)
    said = opening(
        {**EMPTY, "events": [slip(3, "Ne5", "dxe5", first), slip(4, "Nd5", "Qxd5", second, -350), unnamed]},
        [row(3, "Ne5", first, ["dxe5", "e4"]), row(4, "Nd5", second, ["Qxd5", "e4"])], "white")
    assert [(m["san"], m["side"], m["got_there"], m["says"]) for m in said["moments"]] == [
        ("Ne5", "you", "At move 3 the game was level.", "Ne5 lost a knight."),
        ("Nd5", "you", "One move later, you were losing.", "Nd5 lost another knight."),
    ]
    assert said["closing"] == said["words"][-1]
    for m in said["moments"]:
        assert m["san"] in said["words"][1]


def test_a_game_with_no_named_move_has_nothing_to_walk_through():
    said = opening({"outcome": "win", "curve": [0, 400, 1000], "events": [], "finish": {}}, [], "white")
    assert said["words"] and said["moments"] == []
