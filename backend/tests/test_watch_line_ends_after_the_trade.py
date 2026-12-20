"""A Watch line never stops inside a trade (20 Dec 2026).

Lines were cut at 14 half-moves, or where a short engine line ended. When that was in the
middle of a trade the lesson counted a piece as lost that came straight back: "you get
nothing", one move before the pawn takes the knight. Positions here are made by hand."""
import chess
import chess.engine

from services.watch_session.lines import HYPO_PLAIN, branch, cost_reasons, trade_left, walk
from services.watch_session.same_piece import nothing_back_problems


def moves(fen, *sans):
    b, out = chess.Board(fen), []
    for s in sans:
        out.append(b.push_san(s))
    return chess.Board(fen), out


KNIGHT_TOOK = "4k3/8/8/8/8/2n5/1P6/4K3 w - - 0 1"        # a black knight has just taken on c3


def test_the_piece_that_is_taken_straight_back_belongs_to_the_line():
    assert trade_left(*moves(KNIGHT_TOOK, "bxc3", "Kd7", "Kd2", "Kd6")) == 1


def test_a_quiet_next_move_means_the_line_had_ended():
    # The knight is taken later. That is the game going on, not the trade.
    assert trade_left(*moves(KNIGHT_TOOK, "Kf2", "Kd7", "bxc3")) == 0
    assert trade_left(chess.Board(KNIGHT_TOOK), []) == 0


def test_a_trade_is_followed_to_its_end_on_any_square():
    fen = "3rk3/8/8/3p4/4P3/8/6b1/3R2K1 w - - 0 1"
    # exd5, then the king takes the bishop after one quiet move, then nothing more.
    assert trade_left(*moves(fen, "exd5", "Kd7", "Kxg2", "Kd6", "Kf3")) == 3


def test_a_trade_that_ends_in_mate_shows_the_mate():
    fen = "3r2k1/p4ppp/8/8/8/8/6PP/R6K w - - 0 1"           # the rook takes a pawn and leaves the back rank
    assert trade_left(*moves(fen, "Rxa7", "Rd1#")) == 2
    assert trade_left(*moves(fen, "Rxa7", "h6", "g3")) == 1


def test_whole_replays_every_move_even_after_a_tactic():
    fen = "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1"                # Nc7+ forks the king and the rook
    board, line = moves(fen, "Nc7+", "Kd7", "Nxa8", "Kc6", "Kd2", "Kb7", "Kc3", "Kxa8")
    assert walk(board, line, chess.WHITE)["shown_plies"] < 8
    w = walk(board, line, chess.WHITE, whole=True)
    assert w["shown_plies"] == 8 and w["mover_lost"] == ["knight"] and w["other_lost"] == ["rook"]


class Engine:
    """Says what it is told: the line for the stop, then the line from where that one ended."""

    def __init__(self, first, then):
        self.first, self.then = first, then

    def analyse(self, board, limit, root_moves=None):
        return {"score": chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE),
                "pv": self.first if root_moves else self.then}


STOP = "4k3/8/8/1n6/8/2N5/1P6/4K3 w - - 0 1"


def test_a_short_engine_line_is_finished_before_the_pieces_are_counted():
    board, line = moves(STOP, "Kd2", "Nxc3", "bxc3", "Kd7", "Kd3")
    got = branch(Engine(line[:2], line[2:]), board, line[0], "stronger", 18)
    assert got["line_san"] == ["Kd2", "Nxc3", "bxc3"]
    assert (got["mover_lost"], got["other_lost"]) == (["knight"], ["knight"])
    assert cost_reasons(got, None) == []                    # an even trade costs nothing


def test_a_line_longer_than_the_cut_is_finished_too():
    fen = "k7/8/8/1n6/8/2N5/1P6/K7 w - - 0 1"
    quiet = ["Kb1", "Kb7", "Ka1", "Ka7"] * 3 + ["Kb1"]
    board, line = moves(fen, *quiet, "Nxc3+", "bxc3", "Kb7", "Kc2")
    assert len(quiet) + 1 == 14 > HYPO_PLAIN
    got = branch(Engine(line, line[14:]), board, line[0], "stronger", 18)
    assert got["line_san"][-2:] == ["Nxc3+", "bxc3"] and got["material_for_mover"] == 0


def test_the_games_own_line_is_finished_by_the_game_and_never_by_the_engine():
    board, line = moves(STOP, "Kd2", "Nxc3", "bxc3", "Kd7", "Kd3")
    played = branch(Engine(line, line[2:]), board, line[0], "played", 18, game_line=line[:2])
    assert played["line_san"] == ["Kd2", "Nxc3"]            # the game stopped there
    assert played["mover_lost"] == ["knight"]


# --- lessons saved before the rule: "gets nothing back", said one move too early ------------------

def saved(*line, fen=STOP, **more):
    return {"fen": fen, "mover": "white", "is_user": True, "move_number": 1,
            "branches": [{"label": "stronger", "san": line[0], "line_san": list(line), **more}]}


def held(stop, say="You would give a knight and get nothing back."):
    script = {"beats": [{"say": say, "board": "stronger", "upto": 2}], "remember": ""}
    return [p["check"] for p in nothing_back_problems(script, stop)]


def test_a_saved_lesson_is_held_when_the_piece_is_taken_straight_back():
    assert held(saved("Kd2", "Nxc3")) == ["nothing_back_but_takes_back"]


def test_the_king_may_be_the_one_who_takes_back():
    assert held(saved("Kd2", "Nxc3", fen="4k3/8/8/1n6/8/2N5/8/4K2R w - - 0 1")) == ["nothing_back_but_takes_back"]


def test_it_stays_when_nobody_can_take_back():
    assert held(saved("h3", "Nxc3", fen="4k3/8/8/1n6/8/2N5/7P/6K1 w - - 0 1")) == []


def test_it_stays_when_taking_back_would_lose_more():
    # Only the queen can take on c3, and a pawn guards that square.
    fen = "4k3/8/8/1n6/1p6/2N5/3Q4/6K1 w - - 0 1"
    assert held(saved("Kh1", "Nxc3", fen=fen)) == []


def test_a_line_played_to_its_end_is_not_asked_again():
    assert held(saved("Kd2", "Nxc3", trade_done=True)) == []
    assert branch(Engine(*(lambda m: (m[:1], []))(moves(STOP, "Kd2")[1])), chess.Board(STOP),
                  chess.Move.from_uci("e1d2"), "stronger", 18)["trade_done"] is True
