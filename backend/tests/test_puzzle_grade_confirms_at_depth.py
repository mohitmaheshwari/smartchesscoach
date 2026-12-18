"""A move is graded right only when that holds at depth, and never the game's own mistake.

R148 gate (FOUNDATION/m9/9G_R148/report.md, "Other things wrong" 1): the
student re-played the game's own move Qd8, stored at 222 lost with only Qf2
accepted. One 150,000-node search put Qd8 within 39 of Qf2 -- under the 50 bar
-- and the page said "Excellent! Yes -- Qd8". Depth 22 puts the gap at about
179 (Stockfish 17.1, checked locally on that position: 33 at 150k nodes, three
runs of three; 179 at depth 22).

Two rules now:
  1. the game's own move is graded by the stored verdict, with no new search;
  2. any other move the quick search calls "as good" is searched again at
     CONFIRM_DEPTH before it is graded right.
"""
from contextlib import contextmanager

import chess

from services import verified_puzzle_runtime as runtime
from services.verified_puzzle_admission import AdmissionStatus, AdmissionVerdict

# Hand-built; the same frame as test_practice_equal_move_is_solved.
FEN = "r6k/ppp4p/1b1q1p2/1N3b1p/1P1p4/P4NPP/6PK/3R1R2 b - - 0 1"
GAME_MOVE = "d6e5"     # the move he played in the game
ANSWER = "d6d5"        # the stored answer
OTHER = "d6d7"         # some other move


def _puzzle(**extra):
    verdict = AdmissionVerdict(
        status=AdmissionStatus.GENERIC, reason_codes=("generic_answer_verified",),
        source_kind="canonical_test", source_fingerprint="a" * 64,
        analysis_fingerprint="b" * 64, reconstructed_fen=FEN, played_move_uci=GAME_MOVE,
        acceptable_moves_uci=(ANSWER,), concept_id=None, broad_category=None,
        detector_id=None, detector_version=None, verifier_id=None, verifier_version=None,
        quality_id=None, quality_grade=None, detector_facts=(), verifier_facts=(),
    ).to_document()
    return {"fen": FEN, "best_move_san": "Qd5", "best_move_uci": ANSWER, "cp_loss": 222,
            "pattern_type": "piece_safety", "verified_admission": verdict, **extra}


def _fake_engine(monkeypatch, quick_gap, deep_gap):
    """The real _as_good_as_the_answer, with the search answers fixed."""
    monkeypatch.undo()   # drop conftest's stub: this test is about the real rule
    import services.engine_pool as pool
    import services.fast_eval_service as fe

    class Engine:
        def configure(self, _):
            pass

    @contextmanager
    def scope(**_):
        yield Engine()

    calls = []

    def gap(engine, board, best, played, nodes, depth=None):
        calls.append(depth)
        return deep_gap if depth else quick_gap

    monkeypatch.setattr(pool, "warm_engine_scope", scope)
    monkeypatch.setattr(fe, "_gap_between", gap)
    return calls


def test_the_games_own_mistake_is_never_graded_right(monkeypatch):
    calls = _fake_engine(monkeypatch, quick_gap=33, deep_gap=33)   # even if every search said "as good"
    grade = runtime.grade_resolved_puzzle(_puzzle(game_move_uci=GAME_MOVE), GAME_MOVE)
    assert grade["correct"] is False
    assert calls == [], "the stored verdict decides; no new search"


def test_the_games_own_move_is_found_from_the_stored_san_too(monkeypatch):
    _fake_engine(monkeypatch, quick_gap=33, deep_gap=33)
    grade = runtime.grade_resolved_puzzle(_puzzle(played_move="Qe5"), GAME_MOVE)
    assert grade["correct"] is False


def test_a_quick_as_good_that_fails_at_depth_is_a_miss(monkeypatch):
    calls = _fake_engine(monkeypatch, quick_gap=33, deep_gap=179)
    grade = runtime.grade_resolved_puzzle(_puzzle(game_move_uci=GAME_MOVE), OTHER)
    assert grade["correct"] is False
    assert calls == [None, runtime.CONFIRM_DEPTH]


def test_a_quick_as_good_that_holds_at_depth_is_solved(monkeypatch):
    _fake_engine(monkeypatch, quick_gap=33, deep_gap=20)
    grade = runtime.grade_resolved_puzzle(_puzzle(game_move_uci=GAME_MOVE), OTHER)
    assert grade["correct"] is True and grade["is_acceptable"] is True


def test_a_quick_miss_needs_no_deep_search(monkeypatch):
    calls = _fake_engine(monkeypatch, quick_gap=120, deep_gap=0)
    assert runtime.grade_resolved_puzzle(_puzzle(), OTHER)["correct"] is False
    assert calls == [None]


def test_the_game_move_is_not_sent_to_the_page():
    payload = runtime.public_puzzle_payload(_puzzle(game_move_uci=GAME_MOVE))
    assert "game_move_uci" not in payload
