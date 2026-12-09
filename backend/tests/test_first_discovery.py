"""The first moment a coach shows a new student from their own game.

A stranger who is told something false about their own game does not come back.
So every sentence here is checked against the board it is about, a game with
nothing provable yields nothing, and one game is never called a habit.

Run: python -m pytest backend/tests/test_first_discovery.py
"""
import asyncio
import os
import re
import sys

import chess
import chess.pgn
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import first_discovery as fd                      # noqa: E402
from services.coaching_conversation import ActKind              # noqa: E402
from services.coaching_conversation_runtime import build_student_context  # noqa: E402
from services.position_reasons import MIN_GAIN_CP, net_gain, nets_at_least  # noqa: E402


def played(moves, *, color, costly, best=None, start=None, loss=400, swing=True):
    """A finished game, as the stores hold it: (game, observations, evaluations).

    `costly` is the ply of the student's move that cost something. `swing`
    says it threw away a level game, which is what makes it decisive.
    """
    board = chess.Board(start) if start else chess.Board()
    game = chess.pgn.Game()
    if start:
        game.setup(board)
    node, obs, evs = game, [], []
    me = chess.WHITE if color == "white" else chess.BLACK
    for i, san in enumerate(moves.split()):
        if board.turn == me:
            cost = loss if i in (costly if isinstance(costly, tuple) else (costly,)) else 0
            sign = 1 if me == chess.WHITE else -1
            obs.append({"fen_before": board.fen(), "cp_loss": cost, "color": color,
                        "eval_before": 0 if swing else -900 * sign,
                        "eval_after": -cost * sign if swing else (-900 - cost) * sign})
        evs.append({"fen_before": board.fen(), "best_move": best if i == costly else "",
                    "is_opponent_move": board.turn != me})
        move = board.parse_san(san)
        node = node.add_variation(move)
        board.push(move)
    return {"game_id": "g1", "user_id": "u1", "user_color": color, "pgn": str(game)}, obs, evs


# The student's knight goes to g5 and a bishop takes it for nothing.
KNIGHT_TAKEN = dict(moves="e4 e5 Nf3 d6 Nc3 Be7 Ng5 Bxg5", color="white", costly=6)
MATED = dict(moves="f3 e5 g4 Qh4#", color="white", costly=2, loss=900)
# Black leaves the queen on h5 with nothing guarding it; the student plays a3.
QUEEN_MISSED = dict(moves="e4 d5 exd5 Qxd5 Nc3 Qh5 a3 Nc6", color="white",
                    costly=6, best="Qxh5")


def moment(spec):
    return fd.find_moment(*played(**spec))


# ------------------------------------------------------------ which moment

def test_a_piece_they_really_lost():
    m = moment(KNIGHT_TAKEN)
    assert m["kind"] == "taken" and m["before"].san(m["move"]) == "Ng5"


def test_a_checkmate_they_really_walked_into():
    assert moment(MATED)["kind"] == "mated"


def test_a_win_they_really_missed():
    m = moment(QUEEN_MISSED)
    assert m["kind"] == "missed" and m["before"].san(m["best"]) == "Qxh5"


def test_taking_the_same_thing_with_another_piece_is_not_missing_it():
    """White takes the queen with the bishop. The engine liked the knight."""
    fen = "4k3/8/8/3q4/8/2N2B2/8/4K3 w - - 0 1"
    spec = dict(moves="Bxd5 Ke7", color="white", costly=0, start=fen)
    assert moment({**spec, "best": "Nxd5"}) is None
    # Taking a pawn instead of that queen IS missing it.
    fen = "4k3/8/8/3q4/6p1/2N2B2/8/4K3 w - - 0 1"
    assert moment({**spec, "moves": "Bxg4 Ke7", "start": fen, "best": "Nxd5"})["kind"] == "missed"


def test_a_piece_that_could_be_taken_but_was_not_is_not_mentioned():
    """It would be true, but the game never showed it to them."""
    assert moment({**KNIGHT_TAKEN, "moves": "e4 e5 Nf3 d6 Nc3 Be7 Ng5 Nf6"}) is None


def test_a_trade_is_not_a_loss():
    """They took a knight and a knight was taken back. Nothing was lost."""
    assert moment(dict(moves="e4 e5 Nf3 Nc6 Nc3 Nf6 Nd5 Nxd5 exd5 Nb4 Nxe5 Qe7 Qe2 Nxc2+",
                       color="black", costly=7)) is None


def test_the_move_must_have_cost_something():
    """A sacrifice the engine is happy with is not a mistake to be shown."""
    assert moment({**KNIGHT_TAKEN, "loss": fd.MIN_LOSS_CP - 1}) is None


def test_the_opponents_mistakes_are_not_theirs():
    assert moment({**KNIGHT_TAKEN, "color": "black"}) is None


def test_the_move_that_changed_the_game_comes_before_an_earlier_one_that_did_not():
    game, obs, evs = played(moves="e4 e5 Nf3 d6 Nc3 Be7 Ng5 Bxg5 Qg4 Bxg4",
                            color="white", costly=(6, 8))
    obs[3].update(eval_before=-900, eval_after=-1300)     # already lost by then
    first = fd.find_moment(game, obs, evs)
    assert first["before"].san(first["move"]) == "Qg4"


def test_a_game_that_cannot_be_read_gives_nothing():
    _, obs, evs = played(**KNIGHT_TAKEN)
    for pgn in (None, "", "not a game"):
        assert fd.find_moment({"game_id": "g", "user_color": "white", "pgn": pgn}, obs, evs) is None
    assert fd.find_moment(played(**KNIGHT_TAKEN)[0], [], []) is None


# --------------------------------------------------- what the page is sent

@pytest.mark.parametrize("spec", [KNIGHT_TAKEN, MATED, QUEEN_MISSED])
def test_the_answer_is_not_sent_with_the_question(spec):
    m = moment(spec)
    sent = fd.public_moment("g1", m)
    answer = fd._answer(m)
    assert answer.uci() not in str(sent)
    assert fd._board(m).san(answer) not in str(sent)


def test_they_answer_for_the_opponent_after_their_own_move():
    sent = fd.public_moment("g1", moment(KNIGHT_TAKEN))
    assert sent["moment"] == "reply" and sent["side_to_move"] == "black"
    assert sent["you_are"] == "white" and sent["context_move"] == "f3g5"
    assert sent["move_number"] == 4 and sent["san"] == "Ng5"


def test_they_answer_for_themselves_from_before_their_move():
    sent = fd.public_moment("g1", moment(QUEEN_MISSED))
    assert sent["moment"] == "move" and sent["side_to_move"] == "white"
    assert sent["context_move"] == ""


# ---------------------------------------------------------------- the ideas

def idea_ids(fen, uci):
    return [i["id"] for i in fd.ideas(chess.Board(fen), chess.Move.from_uci(uci))]


def test_there_is_always_a_way_not_to_answer():
    for spec in (KNIGHT_TAKEN, MATED, QUEEN_MISSED):
        ids = [i["id"] for i in fd.public_moment("g1", moment(spec))["ideas"]]
        assert ids[-3:] == ["other", "unsure", "forgot"]
        assert len(ids) <= fd.BOARD_IDEAS + 3 and len(ids) == len(set(ids))


def test_ideas_are_only_what_the_board_shows():
    start = chess.STARTING_FEN
    assert idea_ids(start, "g1f3")[:-3] == ["develop"]
    assert idea_ids("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
                    "f3e5")[0] == "capture"


def test_moving_out_of_check_is_not_called_moving_a_piece_out_of_danger():
    """A king is in check. It is never "under attack"."""
    found = fd.ideas(chess.Board("4k3/8/8/8/8/8/4r3/4K3 w - - 0 1"), chess.Move.from_uci("e1d1"))
    assert found[0]["label"] == "Get out of check"


def test_no_idea_is_called_good_or_bad():
    for spec in (KNIGHT_TAKEN, MATED, QUEEN_MISSED):
        for i in fd.public_moment("g1", moment(spec))["ideas"]:
            assert not re.search(r"good (move|idea|plan)|bad|wrong|mistake|but", i["reply"].lower())


# --------------------------------------------------------------- the answer

def test_finding_what_they_played():
    out = fd.grade(moment(KNIGHT_TAKEN), "Bxg5")
    assert out["verdict"] == "correct" and out["answer_move"] == "e7g5"
    assert out["explanation"] == ("Their bishop takes your knight on g5, and you can’t take it back."
                                  " That’s what they played in the game.")


def test_another_capture_that_also_wins_is_right_and_the_game_is_still_told():
    m = moment(KNIGHT_TAKEN)
    out = fd.grade(m, "Qd7")
    assert out["verdict"] == "incorrect" and out["answer_move"] == "e7g5"
    # Make the queen able to take it too.
    open_board = dict(moves="e4 e5 Nf3 d6 Nc3 Be7 a3 Bh4 Ng5 Bxg5", color="white", costly=8)
    other = fd.grade(moment(open_board), "Qxg5")
    assert other["verdict"] == "correct" and other["answer_move"] == "d8g5"
    assert "In the game they played Bxg5." in other["explanation"]


def test_asking_to_be_shown_is_not_a_wrong_answer():
    out = fd.grade(moment(MATED), "")
    assert out["verdict"] == "skipped"
    assert out["explanation"].startswith("Their queen goes to h4, and it’s checkmate.")


def test_finding_the_missed_move():
    m = moment(QUEEN_MISSED)
    assert fd.grade(m, "Qxh5")["verdict"] == "correct"
    # Playing the same move as in the game, again, is not an answer.
    assert fd.grade(m, "a3")["verdict"] == "incorrect"
    assert "in the game" not in fd.grade(m, "Qxh5")["explanation"].lower()


def test_nonsense_is_not_a_right_answer():
    assert fd.grade(moment(KNIGHT_TAKEN), "Zz9")["verdict"] == "incorrect"


def test_the_faster_proof_agrees_with_the_full_one():
    for fen in ("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
                "r3k2r/ppp2ppp/2n5/3qp3/1b1P4/2N1PN2/PP3PPP/R1BQK2R w KQkq - 0 9",
                "4k3/8/8/3q4/8/2N5/8/4K3 w - - 0 1"):
        board = chess.Board(fen)
        for move in board.legal_moves:
            assert nets_at_least(board, move, MIN_GAIN_CP) == (net_gain(board, move) >= MIN_GAIN_CP)


# -------------------------------------------------------------- the objective

@pytest.mark.parametrize("spec", [KNIGHT_TAKEN, MATED, QUEEN_MISSED])
def test_one_game_is_a_first_guess(spec):
    guess = fd.first_guess(moment(spec))
    assert guess["first_guess"] is True and guess["title"] and guess["what_to_do"]
    assert not re.search(r"\b(often|usually|always|keep|every game)\b",
                         guess["title"] + guess["what_to_do"], re.I)


def test_no_moment_means_no_guess():
    assert fd.first_guess(None) is None


def test_the_coachs_own_objective_wins(monkeypatch):
    async def known(db, user_id):
        return {"topic_key": "king_safety", "title": "T", "what_to_do": "W", "chosen_from": "focus"}

    async def link(db, user_id, key):
        return {"href": f"/training/{key}", "label": "Practise this"}

    monkeypatch.setattr("services.coaching_objective.active_objective", known)
    monkeypatch.setattr("services.area_practice_links.practice_link", link)
    out = asyncio.run(fd.objective_for(None, "u1", moment(KNIGHT_TAKEN)))
    assert out == {"topic_key": "king_safety", "title": "T", "what_to_do": "W",
                   "first_guess": False,
                   "practice": {"href": "/training/king_safety", "label": "Practise this"}}


# ---------------------------------------------------------- it is remembered

class Store:
    def __init__(self, rows=()):
        self.rows = {r.get("reflection_id", i): dict(r) for i, r in enumerate(rows)}

    async def find_one(self, query, projection=None):
        return next((dict(r) for r in self.rows.values()
                     if all(r.get(k) == v for k, v in query.items())), None)

    def find(self, query, projection=None):
        rows = [r for r in self.rows.values() if all(r.get(k) == v for k, v in query.items())]

        class Cursor:
            sort = limit = lambda self, *a, **k: self

            def __aiter__(self):
                async def gen():
                    for r in rows:
                        yield r
                return gen()
        return Cursor()

    async def update_one(self, query, update, upsert=False):
        self.rows.setdefault(query["reflection_id"], dict(update.get("$setOnInsert") or {}))
        self.rows[query["reflection_id"]].update(update["$set"])


class DB:
    def __init__(self):
        self.reflection_sessions = Store()
        self.users = Store([{"user_id": "u1"}])

    def __getattr__(self, name):
        return Store()

    __getitem__ = __getattr__


def tell(db, idea_id, answer="Bxg5"):
    m = moment(KNIGHT_TAKEN)
    idea = next(i for i in fd.ideas(m["before"], m["move"]) if i["id"] == idea_id)
    asyncio.run(fd.remember(db, user_id="u1", game_id="g1", m=m, idea=idea,
                            graded=fd.grade(m, answer)))


def test_the_coach_knows_what_they_said():
    db = DB()
    tell(db, "unsure")
    student = asyncio.run(build_student_context(db, "u1"))
    assert student.past_answers[0]["said"] == "I wasn't sure what to play."
    assert "move 4 Ng5" in student.past_answers[0]["about"]
    assert not student.is_developer_testing      # a real student said it


def test_answering_again_replaces_the_answer():
    db = DB()
    tell(db, "unsure")
    tell(db, "forgot")
    assert len(db.reflection_sessions.rows) == 1


def test_it_does_not_use_up_the_conversation_game_review_may_open():
    db = DB()
    tell(db, "unsure")
    row = next(iter(db.reflection_sessions.rows.values()))
    assert row["coaching"].get("act") in (None, ActKind.SILENT.value)
