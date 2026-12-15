"""A practice move as good as the stored answer is solved, not "still a stronger move".

report_2026-12-14, item 7: on the piece-safety drill the student played ...Qd7,
the stored answer was ...Qd5, and the drill said "There is still a stronger
move". Real Stockfish, both moves scored as roots of one search with a cleared
hash, puts them 16cp apart, five runs out of five -- under MIN_NAMING_GAP_CP.
"""
import chess

from services import verified_puzzle_runtime as runtime
from services.verified_puzzle_admission import AdmissionStatus, AdmissionVerdict

FEN = "r6k/ppp4p/1b1q1p2/1N3b1p/1P1p4/P4NPP/6PK/3R1R2 b - - 0 1"


def _puzzle():
    verdict = AdmissionVerdict(
        status=AdmissionStatus.GENERIC, reason_codes=("generic_answer_verified",),
        source_kind="canonical_test", source_fingerprint="a" * 64,
        analysis_fingerprint="b" * 64, reconstructed_fen=FEN, played_move_uci="d6e5",
        acceptable_moves_uci=("d6d5",), concept_id=None, broad_category=None,
        detector_id=None, detector_version=None, verifier_id=None, verifier_version=None,
        quality_id=None, quality_grade=None, detector_facts=(), verifier_facts=(),
    ).to_document()
    return {"fen": FEN, "best_move_san": "Qd5", "best_move_uci": "d6d5",
            "pattern_type": "piece_safety", "verified_admission": verdict}


def _engine_says(monkeypatch, verdict):
    seen = []

    def fake(board, answer, played):
        seen.append((board.fen(), answer, played))
        return verdict
    monkeypatch.setattr(runtime, "_as_good_as_the_answer", fake)
    return seen


def test_a_move_as_good_as_the_answer_is_solved(monkeypatch):
    seen = _engine_says(monkeypatch, True)
    grade = runtime.grade_resolved_puzzle(_puzzle(), "d6d7")
    assert grade["correct"] is True
    assert grade["is_acceptable"] is True and grade["is_best"] is False
    assert grade["retry_feedback"] is None
    assert "stronger move" not in grade["feedback"]
    assert seen == [(chess.Board(FEN).fen(), "d6d5", "d6d7")]


def test_a_worse_move_is_still_a_miss(monkeypatch):
    _engine_says(monkeypatch, False)
    grade = runtime.grade_resolved_puzzle(_puzzle(), "a7a6")
    assert grade["correct"] is False


def test_the_answer_itself_never_asks_the_engine(monkeypatch):
    seen = _engine_says(monkeypatch, False)
    assert runtime.grade_resolved_puzzle(_puzzle(), "d6d5")["is_best"] is True
    assert seen == []


def test_no_engine_means_the_stored_answer_decides(monkeypatch):
    # The real function, with the pool unable to give an engine.
    monkeypatch.undo()
    import services.engine_pool as pool

    def broken(*a, **k):
        raise FileNotFoundError("no stockfish")
    monkeypatch.setattr(pool, "warm_engine_scope", broken)
    assert runtime._as_good_as_the_answer(chess.Board(FEN), "d6d5", "d6d7") is None


def test_unchecked_retry_never_claims_a_stronger_move():
    from services.verified_puzzle_feedback import build_verified_puzzle_retry_feedback
    puzzle = _puzzle()
    puzzle["verified_admission"] = dict(puzzle["verified_admission"],
                                        concept_id="piece_safety.destination_safety_exact")
    checked = build_verified_puzzle_retry_feedback(puzzle, "d6d7", primary_uci="d6d5")
    unchecked = build_verified_puzzle_retry_feedback(puzzle, "d6d7", primary_uci="d6d5",
                                                     answer_is_better=False)
    assert checked["concept_result"] == "pass", checked
    assert "stronger move" in checked["why"]
    assert "stronger" not in unchecked["why"]
    # ...Qd7 gives no check, so the hint must not talk about one.
    assert "gives check" not in unchecked["feedback"]


def test_the_lesson_mentions_check_only_after_a_checking_move():
    from services.verified_puzzle_feedback import build_verified_puzzle_feedback
    puzzle = _puzzle()
    puzzle["verified_admission"] = dict(
        puzzle["verified_admission"], status="specific", concept_id="piece_safety.destination_safety_exact",
        detector_facts=[{"piece": "queen", "square": "e5", "winning_reply_uci": "f3e5"}])
    said = build_verified_puzzle_feedback(puzzle, "d6d5", correct=True, primary_uci="d6d5")
    text = " ".join(str(v) for v in said.values())
    assert "queen on e5" in text, text            # the original ...Qe5, taken by Nxe5
    assert "gives check" not in text              # ...Qe5 is not a check
