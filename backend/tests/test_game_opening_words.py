"""The two or three sentences said before a game is opened on a phone."""
import chess
import pytest

from services.game_ledger import CLAMP, build_timeline
from services.game_opening_words import opening, opening_words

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
        [row(3, "Ne5", first, ["dxe5", "a3"]), row(4, "Nd5", second, ["Qxd5", "a3"])], "white")
    assert words[1] == "Ne5 lost a knight, and then Nd5 lost another knight."


def test_a_piece_that_is_taken_back_was_not_lost():
    words = opening_words(
        {**EMPTY, "events": [slip(3, "Qxe5+", "Nxe5", QUEEN_GIVEN)]}, [], "white")
    assert "lost" not in words[1]                                # no stored line, no claim
    assert len(words) <= 3


def test_their_mistake_is_the_gift_it_was():
    fen = fen_after("e4", "e5", "Nf3", "Qh4")
    words = opening_words(
        {"outcome": "win", "curve": [0, -400, 600], "finish": {}, "events": [{
            "kind": "their_mistake", "move_number": 4, "san": "Qh4", "fen_before": fen_after("e4", "e5", "Nf3"),
            "eval_before": -100, "eval_after": 700, "taken": True, "your_answer": "Nxh4", "evidence": {}}]},
        [row(5, "Nxh4", fen, ["Nc6", "Nf3"])], "white")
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
        [row(3, "Ne5", first, ["dxe5", "a3"]), row(4, "Nd5", second, ["Qxd5", "a3"])], "white")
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
        [row(3, "Ne5", trouble, ["dxe5", "e4"]), row(5, "Nxh4", queen.replace(" b ", " w "), ["Nc6", "Nf3"])], "white")
    assert said["words"] == [
        "You were losing this game, and you came back to win it.",
        "Ne5 lost a knight. Then Qh4 left their queen loose, and you took it with Nxh4.",
        "Before you move, check what they can take."]
    assert [(m["san"], m["side"]) for m in said["moments"]] == [("Ne5", "you"), ("Qh4", "them")]


def test_a_fork_is_told_by_what_it_costs():
    fen = "rnb1kb1r/pppp3p/5P2/8/4B3/3P2q1/PPP5/RNBQ1K1R b kq - 0 12"
    e = {**slip(12, "Bc5", "Bg2", fen), "danger": {"kind": "chance", "reply": "Qh5+"}}
    said = opening({**EMPTY, "events": [e]},
                   [row(12, "Bc5", fen, ["Qh5+", "Kd8", "Qxc5", "h6", "Nc3"])], "black")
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
    # Nothing in this made-up line proves a reason: the student is asked.
    assert "Nf3 was better than h3. What does it do that h3 does not?" in texts
    assert sum("forced mate" in t for t in texts) == 1


def test_every_walk_ends_on_something_to_do():
    e = {**slip(9, "h3", "Bxh3", chess.STARTING_FEN), "danger": {}}
    said = opening({**EMPTY, "events": [e]}, [], "white")
    assert said["moments"] and said["closing"].startswith("In your next game")


def test_a_knight_that_costs_them_a_rook_was_not_lost():
    """A real game. Nxe5 was told as "lost a knight": the best play after it
    wins a rook for it, and what went was most of a won position."""
    first = "r2qk2r/4bppp/2n2n2/1Rp1p3/8/P2P1NP1/4PPBP/2BQ1RK1 w kq - 1 15"
    second = "r2qk2r/4bppp/5n2/1Rp1n3/8/P2P2P1/4PPBP/2BQ1RK1 w kq - 0 16"
    events = [{**slip(15, "Nxe5", "Nxe5", first, 334, 124), "evidence": {"best": "Bb2", "their_reply": "Nxe5"}},
              {**slip(16, "Rxc5", "Bxc5", second, 120, -304), "evidence": {"best": "Bf4", "their_reply": "Bxc5"}}]
    said = opening({**EMPTY, "curve": [0, 334, -900], "events": events}, [
        row(15, "Nxe5", first, ["Nxe5", "Bb2", "Ned7", "Bxf6", "Bxf6", "Bxa8", "Qxa8", "Qb3", "Qc6"]),
        row(16, "Rxc5", second, ["Bxc5", "Bxa8", "Qxa8", "d4", "Bd6", "dxe5", "Bxe5", "Qb3", "O-O"])], "white")
    assert said["words"] == [
        "You were winning this game, and it got away.",
        # "Bxc5 takes your rook" is true of one move, and the line wins it
        # back (17.Bxa8 Qxa8): line_balance says NOT_LOST, so the next reason
        # the card's prover finds is the one given.
        "Nxe5 gave away most of your advantage, then Rxc5 turned the game their way. "
        "Bf4 was better \u2014 it attacks the knight on e5."]
    assert [m["san"] for m in said["moments"]] == ["Nxe5", "Rxc5"]
    assert said["about"] is None and said["closing"].startswith("In your next game")


def test_the_better_move_comes_with_the_reason_its_card_proves():
    """A made-up test game. "Qc2 was better." alone taught nothing; the card for
    Bd3 proves what Qc2 does, and the opening now says it too."""
    fen = "r2q1rk1/ppp2ppp/2np4/4p3/Q1P1n1b1/2P2N2/PP2BPPP/R1B2RK1 w - - 0 10"
    event = {"kind": "your_mistake", "move_number": 10, "san": "Bd3", "fen_before": fen,
             "eval_before": -100, "eval_after": -300, "punished": True,
             "danger": {}, "evidence": {"best": "Qc2", "their_reply": "Nc5"}}
    said = opening({**EMPTY, "events": [event]}, [{
        "move_number": 10, "move": "Bd3", "fen_before": fen, "best_move": "Qc2",
        "pv_after_played": ["Nc5", "Qc2", "Bxf3", "gxf3"],
        "pv_after_best": ["Nf6", "Bg5", "h6", "Bh4"]}], "white")
    assert said["words"][1] == ("Bd3 turned the game their way. "
                                "Qc2 was better \u2014 it attacks the knight on e4.")


def test_no_proved_reason_asks_instead_of_a_bare_sentence():
    # No stored position: nothing can be proved about Qc2.
    event = {"kind": "your_mistake", "move_number": 10, "san": "Bd3",
             "eval_before": -100, "eval_after": -300, "punished": True,
             "danger": {}, "evidence": {"best": "Qc2"}}
    said = opening({**EMPTY, "events": [event]}, [], "white")
    assert said["words"][1].endswith("Qc2 was better. What does it do that Bd3 does not?")


@pytest.mark.parametrize("lesson, about", [(True, "piece_safety"), (False, None)])
def test_what_the_lesson_is_about_travels_with_it(lesson, about):
    line = ["Nxe5", "Nf3"] if lesson else []
    said = opening({**EMPTY, "events": [slip(3, "Qxe5+", "Nxe5", QUEEN_GIVEN)]},
                   [row(3, "Qxe5+", QUEEN_GIVEN, line)], "white")
    assert said["about"] == about


@pytest.mark.parametrize("text, taken", [
    ("Bxc5 takes your rook on c5.", [(chess.ROOK, chess.C5)]),
    ("Your knight on f6 was attacked, and it still is: exf6 takes it.", [(chess.KNIGHT, chess.F6)]),
    ("it forks the bishop on c5 and the knight on e5",
     [(chess.BISHOP, chess.C5), (chess.KNIGHT, chess.E5)]),
    # Two pieces attacked is what the board shows, not a piece taken: the
    # card's honest wording when no fork is proved.
    ("it attacks the bishop on c5 and the knight on e5 at once", []),
    ("Then Nd5 attacks your queen on c7, and it has nowhere safe to go.", [(chess.QUEEN, chess.C7)]),
    # A pawn, a move, or nothing changing hands is not a piece claim.
    ("Your queen was guarding the pawn on e4. Now Qxe4+ takes it.", []),
    ("Now f5 attacks your knight, so you lose a move saving it.", []),
    ("it attacks the knight on e4", []),
])
def test_only_the_piece_said_to_change_hands_is_checked(text, taken):
    from services.game_opening_words import _taken
    assert _taken(text) == taken


def test_a_piece_the_line_wins_back_is_not_the_reason():
    """Release-68 review: "Bxc5 takes your rook on c5" is true of one move, and
    17.Bxa8 Qxa8 wins it back. line_balance: NOT_LOST, so it is not said."""
    from services.piece_claims import reason_holds
    from services.line_balance import NOT_LOST
    fen = "r2qk2r/4bppp/5n2/1Rp1n3/8/P2P2P1/4PPBP/2BQ1RK1 w kq - 0 16"
    line = ["Bxc5", "Bxa8", "Qxa8", "d4", "Bd6", "dxe5", "Bxe5", "Qb3", "O-O"]
    assert reason_holds(fen_before=fen, played_san="Rxc5", best_san="Bf4",
                        pv_after_played=line, pv_after_best=[],
                        reason={"played": "Bxc5 takes your rook on c5."}) == NOT_LOST


# 290d8f46, a made-up test game: Black's student answers 20.Qxe4 with Bxe4.
_GIFT_ROWS = [
    {"move_number": 20, "move": "Bxe4", "best_move": "Bxe4", "pv_after_played": [],
     "fen_before": "1k1r4/ppp1bpp1/6bp/8/4Q1P1/PB3N1P/1PP2P2/2K4R b - - 0 20"},
    {"move_number": 21, "move": "Bxf3", "best_move": "Bxf3", "pv_after_played": [],
     "fen_before": "1k1r4/ppp1bBp1/7p/8/4b1P1/P4N1P/1PP2P2/2K4R b - - 0 21"},
    {"move_number": 22, "move": "Bg5+", "best_move": "Bh4", "pv_after_played": [],
     "fen_before": "1k1r4/ppp1bBp1/7p/8/6P1/P4b1P/1PP2P2/2K1R3 b - - 1 22"},
]


def test_the_game_itself_fills_in_between_one_sides_stored_moves():
    from services.game_opening_words import _game_after
    assert _game_after(_GIFT_ROWS, _GIFT_ROWS[0]) == ["Bxf7", "Bxf3", "Re1", "Bg5+"]


def test_what_the_students_answer_won_is_said_when_the_game_kept_it():
    """No line is stored after a move the engine would have played itself;
    the game's own moves are the line, and line_balance says the queen stayed won."""
    from services.game_opening_words import _answer_reason, _game_after
    said = _answer_reason(_GIFT_ROWS[0], "Bxe4", "pv_after_played",
                          _game_after(_GIFT_ROWS, _GIFT_ROWS[0]))
    assert said == "Your bishop takes the queen on e4, and nothing can take it back."


def test_a_game_their_mistake_decided_ends_on_a_lesson():
    gift = {"kind": "their_mistake", "move_number": 20, "san": "Qxe4", "side": "them",
            "eval_before": -500, "eval_after": 400, "taken": True, "your_answer": "Bxe4",
            "evidence": {"your_best": "Bxe4"}, "fen_before": ""}
    said = opening({"outcome": "win", "curve": [0, -500, 400, 900], "events": [gift],
                    "finish": {}}, _GIFT_ROWS, "black")
    assert said["words"][1].startswith("They went wrong with Qxe4, and you found Bxe4.")
    assert said["words"][-1] == "When they go wrong, look at every check and capture you have."
    assert said["about"] == "missed_tactic"


# The tester, 0c5081ef: "At move 24 the game was level" with White +1.3.
@pytest.mark.parametrize("stood, said", [
    (0, "the game was level"), (49, "the game was level"), (-49, "the game was level"),
    (130, "you were a little better"), (-130, "they were a little better"),
    (200, "you had the better position"), (-350, "you were losing")])
def test_level_means_within_half_a_pawn(stood, said):
    from services.game_opening_words import _state
    assert _state(stood) == said
