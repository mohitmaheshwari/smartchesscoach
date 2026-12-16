""""Better was X" under a reason about their reply only when the board proves X stops it.

GAME_REVIEW_WHY_ISSUES.md item 2 (Mohit, 2026-12-16): "Your knight on c4 is forced to move away
after b3. ... Better was Nd7." The page never said why Nd7 stops b3. Depth 20: after 13...Nd7
White is level; after 13...Nd7 14.b3 Black is about two pawns better and the line starts Bxg5.
"""
import os

import pytest

from services.why_on_demand import REPLY_FAILS_CP, better_stops_reply

BEFORE_QC8 = "r2qk2r/ppp1bpp1/4bn2/4p1Bp/P1n1P3/2P2Q1P/1PB1NPP1/RN1R2K1 b kq - 0 13"


class _Engine:
    """Answers get_candidate_lines: first the replying side's best, then the answer to the reply."""

    def __init__(self, their_best_cp, answer_cp, answer_line):
        self.calls = [[{"eval_cp": their_best_cp, "line_san": ["Bxe7"]}],
                      [{"eval_cp": answer_cp, "line_san": answer_line}]]

    def get_candidate_lines(self, board, num=1, depth=18):
        return self.calls.pop(0)


def test_a_reply_that_loses_to_a_capture_is_said_with_the_capture():
    eng = _Engine(their_best_cp=18, answer_cp=214, answer_line=["Bxg5", "bxc4"])
    out = better_stops_reply(eng, BEFORE_QC8, "Nd7", "b3")
    assert out["text"] == "After Nd7, b3 does not work: your bishop on e7 takes their bishop on g5."
    assert out["line"][:3] == ["Nd7", "b3", "Bxg5"]


def test_a_reply_that_still_works_proves_nothing():
    assert better_stops_reply(_Engine(18, REPLY_FAILS_CP - 30, ["Bxg5"]), BEFORE_QC8, "Nd7", "b3") is None


def test_a_quiet_answer_cannot_be_named_so_nothing_is_claimed():
    assert better_stops_reply(_Engine(18, 400, ["O-O"]), BEFORE_QC8, "Nd7", "b3") is None


def test_a_reply_that_is_not_legal_after_the_better_move():
    out = better_stops_reply(_Engine(0, 0, []), BEFORE_QC8, "Nd7", "Ke2")
    assert out["text"] == "After Nd7, Ke2 is not possible."


def test_on_the_opponents_card_the_owners_swap():
    eng = _Engine(their_best_cp=18, answer_cp=214, answer_line=["Bxg5", "bxc4"])
    out = better_stops_reply(eng, BEFORE_QC8, "Nd7", "b3", mover_is_user=False)
    assert out["text"].endswith("their bishop on e7 takes your bishop on g5.")


def test_after_nd7_b3_fails_to_bxg5_on_the_real_engine():
    path = os.environ.get("STOCKFISH_PATH")
    if not path:
        from config import STOCKFISH_PATH
        path = STOCKFISH_PATH
    if not path or not os.path.exists(path):
        pytest.skip("no Stockfish binary here")
    from stockfish_service import StockfishEngine
    with StockfishEngine(threads=1) as engine:
        assert better_stops_reply(engine, BEFORE_QC8, "Nd7", "b3")["text"] == (
            "After Nd7, b3 does not work: your bishop on e7 takes their bishop on g5.")
        # The move actually played does not stop it: nothing to say, so no pairing.
        assert better_stops_reply(engine, BEFORE_QC8, "Qc8", "b3") is None


class TestTheWhyRoutePairsOnlyWithProof:
    def _ask(self, monkeypatch, proof):
        import asyncio
        from types import SimpleNamespace

        import routes.coach as coach
        import stockfish_service
        from services import rating_resolver, why_differential, why_on_demand, why_queue

        docs = {"games": {"game_id": "g"},
                "game_analyses": {"stockfish_analysis": {"move_evaluations": [{
                    "move_number": 13, "move": "Qc8", "fen_before": BEFORE_QC8, "best_move": "Nd7",
                    "evaluation": "mistake"}]}, "decryption_v5_data": []}}

        class _Db:
            def __getattr__(self, name):
                async def find_one(*a, **k):
                    return docs.get(name)

                async def update_one(*a, **k):
                    return None
                return SimpleNamespace(find_one=find_one, update_one=update_one)

            __getitem__ = __getattr__

        class _NoEngine:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        async def nothing(*a, **k):
            return None

        asked = []
        monkeypatch.setattr(coach, "db", _Db())
        monkeypatch.setattr(coach, "_attach_words", nothing)
        monkeypatch.setattr(why_queue, "known_answer", nothing)
        monkeypatch.setattr(rating_resolver, "resolve_coaching_rating", nothing)
        monkeypatch.setattr(why_differential, "WHY_DIFFERENTIAL_ENABLED", True)
        monkeypatch.setattr(why_differential, "explain", lambda *a, **k: {"found": True})
        monkeypatch.setattr(why_differential, "to_response", lambda d: {
            "found": True, "direction": "received", "move_san": "b3", "better_move": "Nd7",
            "text": "After Qc8, b3 chases your knight."})
        monkeypatch.setattr(stockfish_service, "StockfishEngine", _NoEngine)
        monkeypatch.setattr(why_on_demand, "better_stops_reply",
                            lambda engine, fen, better, reply, **k: asked.append((better, reply)) or proof)
        user = SimpleNamespace(user_id="u", is_reviewer=False)
        return asyncio.run(coach.get_move_why("g", 13, san="Qc8", opponent=False, user=user)), asked

    def test_the_better_move_comes_with_its_proof(self, monkeypatch):
        said = "After Nd7, b3 does not work: your bishop on e7 takes their bishop on g5."
        out, asked = self._ask(monkeypatch, {"text": said, "line": []})
        assert asked == [("Nd7", "b3")]
        assert (out["better_move"], out["better_reason"]) == ("Nd7", said)

    def test_without_proof_the_better_move_is_not_shown_under_the_reason(self, monkeypatch):
        out, _ = self._ask(monkeypatch, None)
        assert "better_move" not in out and out["unproved_better_move"] == "Nd7"
        assert out["text"] == "After Qc8, b3 chases your knight."
