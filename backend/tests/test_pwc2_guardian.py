"""The pre-move guardian inside the unified Play with Coach experience.

Home tells every student "I will stop you before the mistakes"
(services/coach_invitation.py). The legacy flow keeps that promise by calling
/coach/play/evaluate before each move; the unified flow skips that call, and
until 2026-12-09 held a move only when the caption pipeline could also explain
it. A lost queen with no verified caption went through in silence.

Every engine answer here is White's view, which is what fast_eval returns.
"""
from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

import chess
import chess.engine
import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import services.fast_eval_service as fast_eval_service  # noqa: E402
import services.fast_eval_lines as fast_eval_lines  # noqa: E402
import services.unified_pwc_coaching_2 as unified  # noqa: E402

# The real game of 2026-09-10, before Qxe6+ lost the queen for a pawn.
QUEEN_FEN = "rnbqkbnr/ppp2ppp/4p3/8/P7/5p2/1PPPQPPP/RNB1KB1R w KQkq - 0 5"
QUEEN_UCI = "e2e6"
# The same position with the colours swapped: the student is Black.
BLACK_QUEEN_FEN = chess.Board(QUEEN_FEN).mirror().fen()
BLACK_QUEEN_UCI = "e7e3"


def _engine(before, after, *, depth=10):
    loss = abs(int((before - after) * 100))
    return lambda *_a, **_k: {
        "eval_before": before, "eval_after": after, "cp_loss": loss,
        "best_move": "", "move_quality": "unknown", "depth": depth,
        "nodes": 80000, "elapsed_ms": 200,
    }


def _run(monkeypatch, *, fen=QUEEN_FEN, uci=QUEEN_UCI, color="white",
         engine=None, caption=None, **session):
    monkeypatch.setattr(
        fast_eval_lines, "fast_eval", engine or _engine(0.5, -8.0))
    monkeypatch.setattr(
        unified, "build_verified_caption",
        lambda **_k: caption or {"verified": False, "caption": ""})
    doc = {
        "game_mode": "coach", "current_fen": fen, "user_color": color,
        "user_rating": 1200, "move_history": [], "evaluations": [],
        "coaching_decisions": [], "coaching_context": None, **session,
    }
    return asyncio.run(unified.evaluate_unified_pending(
        session_doc=doc, fen_before=fen, uci=uci, user_rating=1200))


def _held(response):
    return (
        response["shouldAutoCommit"] is False
        and response["coachingDecision"]["layer"] == "critical_interrupt"
        and response["coachingDecision"]["requiresHold"] is True
        and response["coachingMoment"] is not None
    )


def test_a_queen_blunder_is_stopped_even_when_no_caption_can_explain_it(monkeypatch):
    response = _run(monkeypatch)
    assert _held(response), response["coachingDecision"]
    assert response["coachingDecision"]["text"] == (
        "Are you sure? After Qxe6+, your queen on e6 can be taken. "
        "Look again before you play it."
    )


def test_a_student_playing_black_is_stopped_too(monkeypatch):
    response = _run(monkeypatch, fen=BLACK_QUEEN_FEN, uci=BLACK_QUEEN_UCI,
                    color="black", engine=_engine(-0.5, 8.0))
    assert _held(response), response["coachingDecision"]
    assert "your queen on e3 can be taken" in response["coachingDecision"]["text"]


CAPTION = {
    "verified": True, "has_teaching_content": True,
    "caption": "Qxe6+ was a bad mistake. Qxf3 was better.",
    "category": "piece_safety", "concept_key": "TAC_HANGING_PIECE",
}


def test_the_pause_asks_instead_of_giving_the_answer(monkeypatch):
    """The move is not played yet. The caption speaks as if it were, and names
    the better move; the guardian's question is the one to ask first."""
    response = _run(monkeypatch, caption=CAPTION)
    assert _held(response)
    assert response["coachingDecision"]["text"].startswith("Are you sure?")
    assert "Qxf3" not in response["coachingDecision"]["text"]


def test_a_blunder_with_nothing_to_point_at_is_not_stopped(monkeypatch):
    """The board proves no danger, so there is nothing true to warn about.
    The verified caption is still said, once the move has been played."""
    response = _run(monkeypatch, fen=chess.STARTING_FEN, uci="a2a3", caption={
        **CAPTION, "caption": "a3 was a bad mistake. e4 was better — it frees your bishop."})
    assert response["shouldAutoCommit"] is True
    assert response["coachingMoment"] is None
    assert response["coachingDecision"]["layer"] == "advisory"
    assert response["coachingDecision"]["text"] == (
        "a3 was a bad mistake. e4 was better — it frees your bishop.")


def test_a_stop_never_carries_the_better_move_anywhere(monkeypatch):
    engine = lambda *_a, **_k: {**_engine(0.5, -8.0)(), "best_move": "Qxf3"}
    response = _run(monkeypatch, caption=CAPTION, engine=engine)
    assert _held(response)
    public = {k: v for k, v in response.items() if k != "_engineEvidence"}
    assert "Qxf3" not in repr(public)


@pytest.mark.parametrize("fen,uci,why", [
    ("4k3/8/2n5/4p3/8/5N2/8/4K2R w - - 0 1", "f3e5",
     "a knight for a pawn is a real loss, so this is the control"),
    ("4k3/8/2n5/4n3/8/5N2/8/4K3 w - - 0 1", "f3e5",
     "a knight for a knight is a trade, not a danger"),
    ("3qk3/8/8/8/3P4/8/3B4/3QK3 w - - 0 1", "d2c3",
     "the pawn it leaves behind is protected twice"),
])
def test_only_a_danger_that_really_costs_something_stops_a_move(
        monkeypatch, fen, uci, why):
    response = _run(monkeypatch, fen=fen, uci=uci, engine=_engine(0.0, -3.5))
    assert _held(response) is ("control" in why), (why, response)


def test_a_piece_left_behind_is_a_danger_too(monkeypatch):
    """The student moves something else while a pawn attacks the knight."""
    fen = "4k3/p7/8/8/2n5/1P6/8/4K2R b - - 0 1"
    response = _run(monkeypatch, fen=fen, uci="a7a6", color="black",
                    engine=_engine(1.0, 5.0))
    assert _held(response), response["coachingDecision"]
    assert "your knight on c4 can be taken" in response["coachingDecision"]["text"]


FOOLS_MATE = "rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2"


def test_walking_into_checkmate_is_stopped(monkeypatch):
    """Found with the real engine: 2.g4 graded a blunder, and nobody spoke."""
    response = _run(monkeypatch, fen=FOOLS_MATE, uci="g2g4",
                    engine=_engine(0.2, -100.0))
    assert _held(response)
    assert "checkmate you on the next move" in response["coachingDecision"]["text"]


def test_a_lost_position_is_not_nagged_about_a_mate_it_cannot_avoid(monkeypatch):
    response = _run(monkeypatch, fen=FOOLS_MATE, uci="g2g4",
                    engine=_engine(-100.0, -100.0))
    assert response["shouldAutoCommit"] is True


def test_moving_the_queen_to_a_square_where_it_can_be_taken(monkeypatch):
    """Not a capture, so the legacy guardian's own rules never looked at it."""
    fen = "rnbqkb1r/pppppppp/5n2/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 1"
    response = _run(monkeypatch, fen=fen, uci="d1g4", engine=_engine(0.4, -7.0))
    assert _held(response)
    assert "your queen on g4 can be taken" in response["coachingDecision"]["text"]


def test_the_guardian_still_stops_a_lost_queen_after_three_captions(monkeypatch):
    """The caption cap limits talking. It must not switch the safeguard off."""
    earlier = [{"source": unified.UNIFIED_DECISION_SOURCE,
                "layer": "critical_interrupt"}] * 3
    assert _held(_run(monkeypatch, coaching_decisions=earlier))


def test_a_spent_guardian_budget_lets_the_move_through(monkeypatch):
    """Same budget as legacy: three moves pushed through a warning, then quiet."""
    response = _run(monkeypatch, remaining_interventions=0)
    assert response["shouldAutoCommit"] is True


def test_a_move_the_engine_likes_is_never_stopped(monkeypatch):
    """A queen sacrifice that works looks exactly like a queen blunder."""
    response = _run(monkeypatch, engine=_engine(2.0, 2.1))
    assert response["shouldAutoCommit"] is True
    assert response["coachingDecision"]["layer"] == "silent"


def test_play_mode_has_no_coach_and_no_guardian(monkeypatch):
    assert _run(monkeypatch, game_mode="play")["shouldAutoCommit"] is True


def test_the_guardian_works_when_the_engine_is_down(monkeypatch):
    """Legacy falls back to the board here. Unified must not be weaker."""
    response = _run(monkeypatch, engine=_engine(0.3, 0.3, depth=0))
    assert _held(response)
    assert response["coachingDecision"]["degradedEval"] is True
    assert response["moveEvaluation"]["moveQuality"] == "unknown"


def test_a_pinned_attacker_is_not_called_a_threat(monkeypatch):
    """The guardian's heuristic counts pinned attackers. The sentence must not.

    Black's knight on e6 is pinned to its king, so it cannot take the queen.
    Remove the pin and the same move is stopped.
    """
    pinned = "4k3/8/4n3/8/3p4/8/8/3QR1K1 w - - 0 1"
    assert chess.Board(pinned).is_pinned(chess.BLACK, chess.E6)
    response = _run(monkeypatch, fen=pinned, uci="d1d4", engine=_engine(6.0, 1.0))
    assert response["shouldAutoCommit"] is True

    free = "4k3/8/4n3/8/3p4/8/8/3Q2K1 w - - 0 1"
    assert _held(_run(monkeypatch, fen=free, uci="d1d4", engine=_engine(6.0, -3.0)))


def test_the_stored_score_is_never_reused_as_the_score_before_this_move(monkeypatch):
    """It is in the player's frame and predates the coach's reply.

    Reusing it made every move of a lost game a "blunder" for Black.
    """
    seen, ratings = [], []

    def engine(_fen, _uci, cached=None, rating=1200):
        seen.append(cached)
        ratings.append(rating)
        return _engine(0.5, -8.0)()

    _run(monkeypatch, engine=engine, evaluations=[{"eval_after": -3.0, "score": -3.0}])
    assert seen and all(value is None for value in seen)
    # And the search is told whose move it is grading: fast_eval reads the
    # student's band now rather than a fixed 300/120/60 ladder of its own.
    assert ratings and all(value == 1200 for value in ratings)


def test_the_route_loads_the_guardian_budget_for_unified():
    source = io.open(BACKEND / "routes" / "coach_play.py", encoding="utf-8").read()
    start = source.index("async def evaluate_pending_move(")
    body = source[start:source.index("evaluate_unified_pending(", start)]
    assert '"remaining_interventions": 1' in body


@pytest.mark.parametrize("fen,uci,color", [
    # White mates, then the mirror: Black mates.
    ("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", "a1a8", chess.WHITE),
    ("r5k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1", "a8a1", chess.BLACK),
])
def test_delivering_checkmate_is_worth_the_most_not_the_least(fen, uci, color):
    board = chess.Board(fen)
    board.push(chess.Move.from_uci(uci))
    assert board.is_checkmate()
    # What python-chess reports for "mate in 0" from the mated side's view.
    info = {"score": chess.engine.PovScore(chess.engine.Mate(0), not color)}
    assert fast_eval_service._white_pawns(info) == (
        100.0 if color == chess.WHITE else -100.0)


@pytest.mark.parametrize("fen,san,color", [
    # Qxd4 Bxh2+ wins the queen.
    ("r2q1rk1/pp3ppp/2nbp3/8/3PB3/8/PP3PPP/R1BQ1RK1 b - - 0 13", "Nxd4", "black"),
    # Kxe4 lets the pawn become a queen.
    ("8/1p6/p2P2p1/2P2k1p/1P2Rb2/P7/6K1/7R w - - 1 37", "d7", "white"),
    # Rxc1 Bxb5: queen for queen, and a rook already won.
    ("r3r1k1/p4pp1/1p5p/1Q6/2b5/7P/PPq2PP1/2R2RK1 b - - 1 20", "Qxc1", "black"),
    # The new queen was only ever a pawn.
    ("1r4k1/P7/8/8/8/8/8/7K w - - 0 1", "a8=Q", "white"),
])
def test_no_warning_about_a_piece_that_cannot_be_taken_for_gain(monkeypatch, fen, san, color):
    worse = -8.0 if color == "white" else 8.0
    response = _run(monkeypatch, fen=fen, uci=chess.Board(fen).parse_san(san).uci(),
                    color=color, engine=_engine(0.0, worse))
    assert not _held(response)
    assert "can be taken" not in str(response["coachingDecision"].get("text"))


def test_a_forced_mate_is_named_before_a_lost_piece(monkeypatch):
    fen = "r2q3r/ppp2kpp/2np4/b5N1/3Pn1b1/2P1B3/PP4PP/RN1Q1RK1 b - - 1 11"
    uci = chess.Board(fen).parse_san("Kg6").uci()
    response = _run(monkeypatch, fen=fen, uci=uci, color="black", engine=_engine(-1.0, 100.0))
    assert _held(response)
    assert response["coachingDecision"]["text"] == (
        "Are you sure? After Kg6, I can force checkmate. "
        "Look again before you play it."
    )
    # No mate in it: the piece is the news.
    response = _run(monkeypatch, fen=fen, uci=uci, color="black", engine=_engine(-1.0, 8.0))
    assert "your bishop on g4 can be taken" in response["coachingDecision"]["text"]
