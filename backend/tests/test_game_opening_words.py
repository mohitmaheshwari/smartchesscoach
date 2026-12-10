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
    assert [(m["san"], m["side"], m["got_there"]) for m in said["moments"]] == [
        ("Ne5", "you", "At move 3 the game was level."),
        ("Nd5", "you", "One move later, you were losing."),
    ]
    assert said["closing"] == said["words"][-1]
    for m in said["moments"]:
        assert m["san"] in said["words"][1]


def test_a_game_with_no_named_move_has_nothing_to_walk_through():
    said = opening({"outcome": "win", "curve": [0, 400, 1000], "events": [], "finish": {}}, [], "white")
    assert said["words"] and said["moments"] == []


def gift(number, san, answer, fen, before, after):
    return {"kind": "their_mistake", "move_number": number, "san": san, "fen_before": fen, "side": "them",
            "eval_before": before, "eval_after": after, "taken": True, "your_answer": answer,
            "tier": "blunder", "evidence": {"your_best": answer}}


def test_a_comeback_is_the_trouble_and_then_the_gift():
    """Told only by what the opponent did wrong, there was nothing to practise."""
    trouble = fen_after("Nf3", "d6", "Nc3", "a6")
    queen = fen_after("e4", "e5", "Nf3")
    said = opening(
        {"outcome": "win", "curve": [0, -600, 900], "finish": {}, "events": [
            slip(3, "Ne5", "dxe5", trouble), gift(4, "Qh4", "Nxh4", queen, -600, 700)]},
        [row(3, "Ne5", trouble, ["dxe5", "e4"])], "white")
    assert said["words"] == [
        "You were losing this game, and you came back to win it.",
        "Ne5 lost a knight. Then Qh4 left their queen loose, and you took it with Nxh4.",
        "Before you move, check what they can take."]
    assert [(m["san"], m["side"]) for m in said["moments"]] == [("Ne5", "you"), ("Qh4", "them")]


def test_a_fork_is_told_by_what_it_costs():
    fen = "rnb1kb1r/pppp3p/5P2/8/4B3/3P2q1/PPP5/RNBQ1K1R b kq - 0 12"
    e = {**slip(12, "Bc5", "Bg2", fen), "danger": {"kind": "chance", "reply": "Qh5+"}}
    said = opening({**EMPTY, "events": [e]},
                   [row(12, "Bc5", fen, ["Qh5+", "Kd8", "Qxc5", "d6"])], "black")
    assert said["words"][1:] == ["After Bc5 they could have won your bishop with Qh5+.",
                                 "Before you move, look at every check they have."]
    # A check that wins nothing in the line is not a reason.
    said = opening({**EMPTY, "events": [e]},
                   [row(12, "Bc5", fen, ["Qh5+", "Kd8", "Nc3", "d6"])], "black")
    assert "bishop" not in said["words"][1]


def test_a_won_position_that_was_drawn_says_so():
    missed = {"kind": "missed_mate", "move_number": 59, "san": "g4", "side": "you",
              "eval_before": 1000, "eval_after": 1000, "evidence": {"best": "b7"}}
    ledger = {"outcome": "draw", "curve": [0, 1000], "events": [missed], "finish": {"termination": "draw_agreement"}}
    said = opening(ledger, [], "white")
    assert said["words"][0] == "You were winning when this game ended in a draw."
    assert said["closing"] == "When you are winning, play on."
    stalemate = {**ledger, "finish": {"termination": "stalemate"}}
    assert opening(stalemate, [], "white")["closing"] != "When you are winning, play on."


def test_what_else_repeats_nothing_and_is_never_empty():
    first = fen_after("Nf3", "d6", "Nc3", "a6")
    bare = {**slip(9, "h3", "Bxh3", chess.STARTING_FEN, -900, -1000), "tier": "blunder", "danger": {}}
    mates = [{"kind": "missed_mate", "move_number": n, "san": s, "side": "you", "eval_before": 1000,
              "eval_after": 1000, "evidence": {"best": "Qg7"}} for n, s in ((20, "a3"), (21, "a4"), (22, "a5"))]
    said = opening({**EMPTY, "events": [slip(3, "Ne5", "dxe5", first), bare, *mates]},
                   [row(3, "Ne5", first, ["dxe5", "e4"])], "white")
    texts = [m["text"] for m in said["more"]]
    assert "Ne5 lost a knight." in said["words"] and not any("Ne5" in t for t in texts)
    assert "Nf3 was better than h3." in texts
    assert sum("forced mate" in t for t in texts) == 1


def test_every_walk_ends_on_something_to_do():
    e = {**slip(9, "h3", "Bxh3", chess.STARTING_FEN), "danger": {}}
    said = opening({**EMPTY, "events": [e]}, [], "white")
    assert said["moments"] and said["closing"].startswith("In your next game")
