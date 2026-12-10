"""After a game on today's page: one true thing, and no crash to hide it."""

import asyncio
from types import SimpleNamespace

import chess
import pytest

import routes.coach_play as play
from services.after_game_words import after_game_words


def _game(sans, color, scores, result="loss", **extra):
    """`scores`: {ply: (before, after, best)}, from the student's own side."""
    board, moves = chess.Board(), []
    for ply, san in enumerate(sans):
        move, before = board.parse_san(san), board.fen()
        board.push(move)
        mine = (ply % 2 == 0) == (color == "white")
        entry = {"move": san, "uci": move.uci(), "by": "player" if mine else "coach",
                 "fen_before": before, "fen_after": board.fen()}
        if mine:
            entry["eval_before"], entry["eval_after"], entry["best_move"] = (
                scores.get(ply, (0.2, 0.1, None)))
        moves.append(entry)
    return {"session_id": "s1", "user_id": "u", "experience_version": "legacy",
            "game_mode": "coach", "status": "completed", "result": result,
            "user_color": color, "user_rating": 1200, "move_history": moves, **extra}


QUEEN = ["e4", "e5", "Nf3", "Qh4", "Nxh4"]


def test_a_student_with_the_black_pieces_is_judged_from_their_own_side():
    story, why = after_game_words(_game(QUEEN, "black", {3: (-0.3, -6.4, "Nc6")}))
    assert story == "The move that cost you most was Qh4."
    assert why == "It let me take your queen on h4."
    # The same move, scored as a good one, is not a mistake.
    story, _ = after_game_words(_game(QUEEN, "black", {3: (-0.3, 6.4, "Nc6")}))
    assert "Qh4" not in story


def test_a_checkmate_is_not_a_blunder():
    won = _game(["f3", "e5", "g4", "Qh4#"], "black", {3: (100.0, -0.0, "Qh4#")}, "win")
    assert after_game_words(won) == ("Well played. You won this one.", "")


def test_a_search_that_failed_is_not_a_blunder():
    doc = _game(["e4", "e5", "Nf3", "Nc6"], "white", {2: (3.0, 0.0, "d4")})
    assert after_game_words(doc) == ("Good game.", "")


def test_a_mistake_with_no_proof_is_named_and_not_explained():
    doc = _game(["e4", "e5", "a3", "Nc6"], "white", {2: (0.3, -3.0, "Nc3")})
    assert after_game_words(doc) == ("The move that cost you most was a3.", "")


@pytest.mark.parametrize("broken", [
    {"move_history": None}, {"move_history": [{"by": "player", "eval_before": 1, "eval_after": -9,
                                               "fen_before": "nonsense", "uci": "e2e4"}]}])
def test_a_broken_game_is_still_a_good_game(broken):
    assert after_game_words({"result": "loss", **broken}) == ("Good game.", "")


class _Rows:
    def __init__(self, doc=None):
        self.doc = doc

    async def find_one(self, *_a, **_k):
        return self.doc

    def find(self, *_a, **_k):
        return self

    def sort(self, *_a, **_k):
        return self

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration


@pytest.mark.parametrize("analysis_works", [True, False])
def test_a_student_who_made_a_mistake_is_told_about_it(monkeypatch, analysis_works):
    from services.postgame_analysis import MistakeAnalysis, MistakeType

    async def analysis(**_kwargs):
        if not analysis_works:
            raise RuntimeError("no")
        return SimpleNamespace(
            accuracy_percentage=70, total_blunders=1, total_mistakes=0, priority_focus="",
            training_suggestions=[], games_together=3, coach_summary="You played like 900",
            encouragement="", memory_insights=[SimpleNamespace(insight_type="x")],
            mistakes=[MistakeAnalysis(3, "Qh4", MistakeType.BLUNDER, "critical",
                                      "Lost 6.1 pawns worth of advantage.")])

    async def nothing(*_args, **_kwargs):
        return None
    monkeypatch.setattr("services.postgame_analysis.analyze_postgame", analysis)
    monkeypatch.setattr(play, "_instruction_carried_forward", nothing)
    monkeypatch.setattr(play, "_get_instruction_eligibility_safe", nothing)
    monkeypatch.setattr(play, "db", SimpleNamespace(
        coach_sessions=_Rows(_game(QUEEN, "black", {3: (-0.3, -6.4, "Nc6")})),
        coach_messages=_Rows()))
    said = asyncio.run(play.get_postgame_reflection("s1", SimpleNamespace(user_id="u")))
    assert said["coach_summary"] == (
        "The move that cost you most was Qh4. It let me take your queen on h4.")
    assert said["total_blunders"] == (1 if analysis_works else 0)
    assert "pawns" not in str(said)
