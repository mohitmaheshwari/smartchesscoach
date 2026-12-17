"""Step 7 (Mohit, 2026-12-16): "Add stops for the chances their mistake gave the student."

The viewer's move right after an opponent's costly move, when the viewer did not take the
chance, is a stop asked from the viewer's chair, in place of the opponent's stop."""
import chess

from services import answer_memory as am
from services.watch_session import picker
from services.watch_session.writer import code_checks, gift_question, packet


def _row(ply, is_user, played, B, loss, best_cp, H=None):
    return {"ply": ply, "fen": chess.STARTING_FEN, "mover": "white" if ply % 2 == 0 else "black",
            "is_user": is_user, "played": played, "T": played, "H": H or B, "B": B, "nat": [],
            "looks_free": [], "best_cp": best_cp, "loss": loss, "levels": [600, 1000]}


def test_a_missed_chance_after_their_costly_move_is_a_their_mistake_stop_not_two_stops():
    their = _row(45, False, "f8h6", "g7g6", {"f8h6": 500, "g7g6": 0}, 0)       # their move cost them
    mine = _row(46, True, "a2a3", "c1h6", {"a2a3": 400, "c1h6": 0}, 500)      # you did not take it
    cands = picker._candidates([their, mine])
    assert [(c["ply"], c["kinds"]) for c in cands] == [(46, ["their_gift"])]
    assert cands[0]["good_move"] == "c1h6" and cands[0]["good_label"] == "best"


def test_a_chance_taken_is_not_a_their_mistake_stop():
    their = _row(45, False, "f8h6", "g7g6", {"f8h6": 500, "g7g6": 0}, 0)
    mine = _row(46, True, "c1h6", "c1h6", {"c1h6": 0}, 500)
    assert all(c["kinds"] != ["their_gift"] for c in picker._candidates([their, mine]))


def test_their_small_slip_is_not_a_chance():
    their = _row(45, False, "f8h6", "g7g6", {"f8h6": 80, "g7g6": 0}, 0)
    mine = _row(46, True, "a2a3", "c1h6", {"a2a3": 400, "c1h6": 0}, 120)
    assert all(c["kinds"] != ["their_gift"] for c in picker._candidates([their, mine]))


def test_their_move_names_the_piece_the_square_and_what_it_took():
    game = [chess.Move.from_uci(u) for u in ["e2e4", "d7d5", "e4d5"]]
    assert picker.their_move(game, 2) == {"san": "d5", "piece": "pawn", "to": "d5", "took": None}
    assert picker.their_move(game, 3) == {"san": "exd5", "piece": "pawn", "to": "d5", "took": "pawn"}


def _stop(took=None):
    fen = "rnbqk1nr/pppp1ppp/7b/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 3"
    return {"ply": 4, "move_number": 3, "fen": fen, "mover": "white", "is_user": True,
            "kinds": ["their_gift"], "status": "passed", "trap": None,
            "their_move": {"san": "Bh6", "piece": "bishop", "to": "h6", "took": took},
            "branches": [{"label": "played", "san": "a3", "line_san": ["a3"], "happened": True},
                         {"label": "best", "san": "d4", "line_san": ["d4"], "happened": False}]}


def test_the_first_question_names_their_move_by_piece_and_square():
    assert gift_question(_stop()) == "Your opponent just moved their bishop to h6. Is there something here for you?"
    assert gift_question(_stop(took="knight")) == (
        "Your opponent just took your knight on h6 with their bishop. Is there something here for you?")
    assert gift_question({**_stop(), "kinds": ["played_vs_stronger"]}) is None


def test_the_writer_is_told_their_last_move_and_its_square_is_allowed(monkeypatch):
    from services.watch_session import writer
    monkeypatch.setattr(writer, "_describe", lambda *a, **k: {"named_patterns": []})
    monkeypatch.setattr(writer, "_reasons", lambda stop: [])
    monkeypatch.setattr(writer, "board_problem", lambda stop, beats: None)
    monkeypatch.setattr(writer, "verify_caption", lambda *a, **k: [])
    facts = packet(_stop())
    assert "your opponent moved their bishop to h6" in facts["your opponent's last move"]
    ans = {"beats": [{"say": gift_question(_stop()), "board": "position", "upto": 0}], "remember": ""}
    assert not [p for p in code_checks(ans, _stop(), "white") if p.get("check") == "move_not_in_facts"]


def test_a_their_mistake_stop_names_the_idea():
    assert am.watch_stop_help(["their_gift"]) == "idea_named"
