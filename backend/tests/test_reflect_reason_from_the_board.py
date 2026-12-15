"""Reflect explains a lost piece from the board, and never with a pawn number.

report_2026-12-14, item 5: after ...Qe5 Reflect said "less control of the
center ... a loss of approximately 8.3 pawns of advantage". The knight on f3
simply took the queen. Lines below are real Stockfish lines (150k nodes).
"""
import asyncio

import routes.reflect as reflect
from position_analysis_service import build_llm_prompt_with_facts

FEN = "r6k/ppp4p/1b1q1p2/1N3b1p/1P1p4/P4NPP/6PK/3R1R2 b - - 0 1"
QE5 = ["Qe5", "Nxe5", "fxe5", "Rxf5", "a6", "Rxe5", "axb5"]
QD5 = ["Qd5", "Nfxd4", "Rd8", "Rf4", "h4", "Rxh4", "c6"]


def test_a_taken_queen_is_named_from_the_board():
    assert reflect.piece_simply_taken(FEN, QE5) == "On e5 your queen can be taken by the knight on f3."


def test_nothing_is_said_when_no_piece_is_lost():
    assert reflect.piece_simply_taken(FEN, QD5) is None
    assert reflect.piece_simply_taken(FEN, ["Qe5"]) is None        # no reply: cannot tell


def test_the_prompt_carries_no_pawn_number():
    prompt = build_llm_prompt_with_facts(FEN, "Qd5", "Qd7", -8.3)
    assert "8.3" not in prompt and "pawns of advantage" not in prompt


def _explain(monkeypatch, line, llm_text):
    calls = []

    async def fake_llm(**kwargs):
        calls.append(kwargs)
        return llm_text
    monkeypatch.setattr(reflect, "_engine_line", lambda fen, move: line)
    import llm_service
    monkeypatch.setattr(llm_service, "call_llm", fake_llm)
    req = reflect.MomentExplanationRequest(fen=FEN, user_move=line[0] if line else "Qd5",
                                           best_move="Qd7", eval_change=-8.3)
    return asyncio.run(reflect.explain_moment(req, user=None)), calls


def test_route_answers_a_taken_piece_without_the_model(monkeypatch):
    out, calls = _explain(monkeypatch, QE5, '{"impact": "less control of the center", "better_plan": "x"}')
    assert out["impact"] == "On e5 your queen can be taken by the knight on f3."
    assert calls == []


def test_route_drops_model_text_with_a_pawn_number(monkeypatch):
    out, calls = _explain(monkeypatch, QD5,
                          '{"impact": "Qd5 cost about 8.3 pawns of advantage.", "better_plan": "Qd7 keeps the queen safe."}')
    assert len(calls) == 1
    assert "pawn" not in out["impact"].lower() and "8.3" not in out["impact"]
