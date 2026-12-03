"""Q must be mover-relative, must refuse the legacy field, and must abstain loudly.

The two hazards these tests exist for were both found in stored prod data
on 2026-12-03, not imagined:

  * `eval_before` on a stored move is white-relative while the legacy
    `candidates` list is mover-relative. 24 of 24 legacy rows checked
    agreed with mover-relative. Getting this backwards inverts every
    judgment row that asks "was something better available".
  * the legacy list contradicts its own row: one row names best_move
    "d5" while ranking "Nf6" above it. So it must not be trusted.
"""
from __future__ import annotations

import os
import shutil
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.candidate_quality import (          # noqa: E402
    SCHEMA, Candidate, CandidateQuality, abstain, compute,
    from_candidate_lines, from_stored, quality_for,
)


# ------------------------------- the stockfish_service adapter
def test_adapter_reuses_the_existing_helper_output():
    """get_top_replies/get_candidate_lines already give mover-relative UCI."""
    board = chess.Board()
    rows = [{"move_san": "e4", "move_uci": "e2e4", "eval_cp": 35},
            {"move_san": "d4", "move_uci": "d2d4", "eval_cp": 20},
            {"move_san": "g4", "move_uci": "g2g4", "eval_cp": -40}]
    q = from_candidate_lines(board, rows, played_uci="g2g4", depth=18)
    assert q.available and q.depth == 18
    assert q.best.uci == "e2e4"
    assert q.rank_of("g2g4") == 3
    assert q.loss_of("g2g4") == 75


def test_adapter_refuses_a_mate_flattened_into_a_centipawn_sentinel():
    """stockfish_service passes mate_score=100000; that cannot be subtracted."""
    board = chess.Board()
    rows = [{"move_san": "e4", "move_uci": "e2e4", "eval_cp": 99994},
            {"move_san": "d4", "move_uci": "d2d4", "eval_cp": 20}]
    q = from_candidate_lines(board, rows)
    assert not q.available
    assert "flattened a mate" in q.abstain_reason
    assert "99994" in q.abstain_reason


def test_adapter_drops_moves_that_are_not_legal_here():
    board = chess.Board()
    rows = [{"move_san": "e5", "move_uci": "e7e5", "eval_cp": 10},
            {"move_san": "e4", "move_uci": "e2e4", "eval_cp": 35}]
    q = from_candidate_lines(board, rows)
    assert q.available
    assert [c.uci for c in q.candidates] == ["e2e4"]


def _engine_path():
    """Where a usable Stockfish is, or None.

    Resolved ONCE, and without opening anything: the first version of
    this helper opened an engine inside each skipif decorator and never
    quit it, so collecting the file leaked four processes. It also
    trusted `shutil.which`, which misses /usr/games on the container
    where this actually runs -- /usr/games is not on PATH there.
    """
    from services.candidate_quality import candidate_engine_paths
    for path in candidate_engine_paths():
        if os.path.exists(path):
            return path
        found = shutil.which(path)
        if found:
            return found
    return None


_ENGINE_PATH = _engine_path()


def _engine():
    """An open analysis engine. Caller quits it."""
    import chess.engine
    return chess.engine.SimpleEngine.popen_uci(_ENGINE_PATH)


# ---------------------------------------------------------------- stored
def test_legacy_candidates_field_is_refused_by_name():
    """The legacy list has no UCI and contradicts best_move: do not use it."""
    row = {
        "fen_before": "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
        "move_uci": "d7d5",
        "candidates": [{"move_san": "e5", "eval_cp": -31},
                       {"move_san": "e6", "eval_cp": -40}],
    }
    q = from_stored(row)
    assert not q.available
    assert "legacy" in q.abstain_reason
    assert "best_move" in q.abstain_reason


def test_missing_candidates_abstains_with_a_reason():
    row = {"fen_before": chess.STARTING_FEN, "move_uci": "e2e4"}
    q = from_stored(row)
    assert not q.available
    assert q.abstain_reason == "no candidate scores are stored for this move"
    assert q.mover_is_white is True


def test_unknown_schema_is_refused():
    row = {"fen_before": chess.STARTING_FEN,
           "candidate_quality": {"schema": "something.v9",
                                 "candidates": [{"uci": "e2e4", "cp": 30}]}}
    q = from_stored(row)
    assert not q.available
    assert "unknown schema" in q.abstain_reason


def test_illegal_stored_move_is_dropped_not_trusted():
    row = {"fen_before": chess.STARTING_FEN,
           "candidate_quality": {
               "schema": SCHEMA, "legal_total": 20,
               "candidates": [{"uci": "e7e5", "cp": 10, "rank": 1}]}}
    q = from_stored(row)
    assert not q.available
    assert "legal" in q.abstain_reason


def test_stored_round_trip_orders_by_mover_benefit():
    row = {
        "fen_before": chess.STARTING_FEN,
        "move_uci": "d2d4",
        "candidate_quality": {
            "schema": SCHEMA, "legal_total": 20, "depth": 12,
            "candidates": [
                {"uci": "d2d4", "cp": 20, "rank": 2},
                {"uci": "e2e4", "cp": 35, "rank": 1},
                {"uci": "g2g4", "cp": -40, "rank": 3},
            ]},
    }
    q = from_stored(row)
    assert q.available and q.source == "stored"
    assert [c.uci for c in q.candidates] == ["e2e4", "d2d4", "g2g4"]
    assert q.best.uci == "e2e4"
    assert q.rank_of("d2d4") == 2
    assert q.loss_of("d2d4") == 15
    assert q.played.uci == "d2d4"
    better = q.alternatives_better_than("d2d4")
    assert [c.uci for c in better] == ["e2e4"]
    # A margin must actually suppress a near-equal alternative.
    assert q.alternatives_better_than("d2d4", margin_cp=50) == ()
    assert q.complete and not q.fully_enumerated


def test_mate_beats_every_centipawn_and_loss_refuses_to_mix_them():
    row = {
        "fen_before": chess.STARTING_FEN,
        "move_uci": "e2e4",
        "candidate_quality": {
            "schema": SCHEMA, "legal_total": 20,
            "candidates": [
                {"uci": "e2e4", "cp": 900},
                {"uci": "d2d4", "mate_in": 3},
                {"uci": "g2g4", "mate_in": -2},
            ]},
    }
    q = from_stored(row)
    assert q.best.uci == "d2d4"          # mating beats +9
    assert [c.uci for c in q.candidates] == ["d2d4", "e2e4", "g2g4"]
    # Subtracting a mate from a centipawn value would be meaningless.
    assert q.loss_of("e2e4") is None
    assert q.loss_of("d2d4") is None


def test_being_mated_sorts_below_any_centipawn_loss():
    row = {"fen_before": chess.STARTING_FEN,
           "candidate_quality": {
               "schema": SCHEMA, "legal_total": 20,
               "candidates": [{"uci": "e2e4", "cp": -900},
                              {"uci": "d2d4", "mate_in": -5}]}}
    q = from_stored(row)
    assert q.best.uci == "e2e4"


# ---------------------------------------------------------------- abstain
def test_abstain_carries_its_reason_and_is_not_available():
    q = abstain(chess.STARTING_FEN, "because")
    assert not q.available and not q.complete
    assert q.abstain_reason == "because"
    assert q.best is None and q.loss_of("e2e4") is None
    assert q.to_document()["candidates"] == []


def test_quality_for_without_an_engine_keeps_the_stored_reason():
    q = quality_for({"fen_before": chess.STARTING_FEN, "move_uci": "e2e4"})
    assert not q.available
    assert q.abstain_reason == "no candidate scores are stored for this move"


# ------------------------------------------------- perspective, no binary
class _FakeEngine:
    """Answers with scores stated the way UCI states them: white-relative.

    This is the whole hazard in one object. python-chess hands back a
    PovScore anchored to WHITE; `compute` must turn it into the mover's
    view via `.pov(board.turn)`. A fake lets that be proved on every
    machine, including the ones with no Stockfish installed, which is
    most of them here.
    """

    def __init__(self, rows):
        self.rows = rows            # [(uci, white_relative_cp_or_mate)]

    def analyse(self, board, limit, multipv=1):
        import chess.engine
        out = []
        for uci, val in self.rows[:multipv]:
            mv = chess.Move.from_uci(uci)
            score = (chess.engine.Mate(val[1]) if isinstance(val, tuple)
                     else chess.engine.Cp(val))
            out.append({
                "pv": [mv],
                # Anchored to WHITE, exactly as a real engine reports it.
                "score": chess.engine.PovScore(score, chess.WHITE),
                "depth": 12,
            })
        return out


def test_white_relative_engine_scores_are_flipped_for_a_black_mover():
    """Black to move, engine says white is losing: the mover must read +."""
    board = chess.Board(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBKBNR1 b KQkq - 0 1")
    eng = _FakeEngine([("e7e5", -250), ("d7d5", -300), ("g7g5", -100)])
    q = compute(board, eng, multipv=3, played_uci="g7g5")

    assert q.available, q.abstain_reason
    assert q.mover_is_white is False
    # White-relative -250 is mover-relative +250 for Black.
    assert q.by_uci("e7e5").cp == 250
    assert q.by_uci("d7d5").cp == 300
    assert q.by_uci("g7g5").cp == 100
    # And the ranking must follow the MOVER's benefit, so d7d5 is best.
    assert q.best.uci == "d7d5"
    assert q.rank_of("g7g5") == 3
    assert q.loss_of("g7g5") == 200
    assert [c.uci for c in q.alternatives_better_than("g7g5")] == [
        "d7d5", "e7e5"]


def test_white_relative_engine_scores_are_kept_for_a_white_mover():
    board = chess.Board()
    eng = _FakeEngine([("e2e4", 35), ("d2d4", 20), ("g2g4", -40)])
    q = compute(board, eng, multipv=3, played_uci="g2g4")
    assert q.mover_is_white is True
    assert q.by_uci("e2e4").cp == 35
    assert q.best.uci == "e2e4"
    assert q.loss_of("g2g4") == 75


def test_a_mate_against_the_black_mover_is_reported_as_negative_mate():
    """White mates in 2; Black is to move, so the mover's mate_in is -2."""
    board = chess.Board(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBKBNR1 b KQkq - 0 1")
    eng = _FakeEngine([("e7e5", ("mate", 2)), ("d7d5", -300)])
    q = compute(board, eng, multipv=2)
    assert q.by_uci("e7e5").mate_in == -2
    # Being mated is worse than any centipawn deficit, so d7d5 ranks first.
    assert q.best.uci == "d7d5"


# ---------------------------------------------------------------- engine
@pytest.mark.skipif(_ENGINE_PATH is None, reason="no analysis engine installed")
def test_engine_scores_are_mover_relative_for_black():
    """The hazard this module exists for.

    After 1.e4 e5 2.Qh5 White threatens nothing decisive and Black is
    fine, but the sign matters: a position good for Black must come back
    POSITIVE when Black is to move. White-relative scoring would make
    every Black row read as a disaster.
    """
    eng = _engine()
    try:
        # Black to move, a queen up: mover-relative must be strongly +.
        board = chess.Board(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBKBNR1 b KQkq - 0 1")
        q = compute(board, eng, depth=8, multipv=3)
        assert q.available, q.abstain_reason
        assert q.mover_is_white is False
        top = q.best
        assert top.is_mate or (top.cp or 0) > 300, (
            "black is a queen up; mover-relative score should be clearly "
            "positive, got %r" % (top.cp,))
    finally:
        eng.quit()


@pytest.mark.skipif(_ENGINE_PATH is None, reason="no analysis engine installed")
def test_engine_finds_the_mate_and_reports_it_as_a_mate():
    eng = _engine()
    try:
        # Back-rank mate in one for White: Ra8#.
        board = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
        q = compute(board, eng, depth=10, multipv=3)
        assert q.available, q.abstain_reason
        assert q.best.is_mate and q.best.mate_in == 1
        assert q.best.uci == "a1a8"
    finally:
        eng.quit()


@pytest.mark.skipif(_ENGINE_PATH is None, reason="no analysis engine installed")
def test_engine_result_is_fully_enumerated_when_few_moves_are_legal():
    eng = _engine()
    try:
        # White king h1, black pawns f2 g2 h2. The g2 pawn checks h1 and
        # nothing defends it, so Kxg2 is the ONLY legal move. (The first
        # fixture here used a black queen on f2, which is stalemate, not
        # "few moves" -- the engine test correctly refused it.)
        # ... and Kxh2 is legal too, since nothing defends h2 either. The
        # count is taken from the board rather than written down here:
        # the hand-written "1" was wrong and this test caught it.
        board = chess.Board("7k/8/8/8/8/8/5ppp/7K w - - 0 1")
        legal = {m.uci() for m in board.legal_moves}
        assert legal == {"h1g2", "h1h2"}, legal
        q = compute(board, eng, depth=8, multipv=8)
        assert q.available, q.abstain_reason
        assert q.legal_total == len(legal)
        assert q.fully_enumerated
        # Every legal move scored, each exactly once.
        assert {c.uci for c in q.candidates} == legal
        assert len({c.uci for c in q.candidates}) == len(q.candidates)
        assert [c.rank for c in q.candidates] == list(
            range(1, len(q.candidates) + 1))
    finally:
        eng.quit()


@pytest.mark.skipif(_ENGINE_PATH is None, reason="no analysis engine installed")
def test_stored_document_round_trips_through_from_stored():
    """What compute() writes must be exactly what from_stored() can read."""
    eng = _engine()
    try:
        board = chess.Board()
        q = compute(board, eng, depth=8, multipv=4, played_uci="e2e4")
        doc = q.to_document()
        again = from_stored({"fen_before": board.fen(), "move_uci": "e2e4",
                             "candidate_quality": doc})
        assert again.available, again.abstain_reason
        assert [c.uci for c in again.candidates] == [
            c.uci for c in q.candidates]
        assert again.rank_of("e2e4") == q.rank_of("e2e4")
    finally:
        eng.quit()


def test_game_over_position_abstains_without_touching_the_engine():
    """Stalemate, not checkmate -- either way there is nothing to score.

    `object()` is passed as the engine on purpose: if the no-legal-moves
    guard ever moves below the engine call, this raises instead of
    quietly asking Stockfish about a finished game.
    """
    board = chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
    assert board.is_stalemate()
    q = compute(board, object(), depth=4)
    assert not q.available
    assert q.abstain_reason == "the position is already over"
