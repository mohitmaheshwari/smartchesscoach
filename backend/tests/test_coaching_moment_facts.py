"""The comparison set a coach needs, and the fact a forcedness claim rests on.

2026-12-08. Stored analysis carries no `candidates` on 99.2% of user moves
(measured over 400 games / 12,294 moves), so "what else was playable" has to be
computed at the moments the coach selects. These tests run on a fake engine so
they need no binary; the real-engine numbers are in the integration test at the
bottom, which skips when no Stockfish is present.

Run: python3 -m pytest backend/tests/test_coaching_moment_facts.py
"""
import os
import shutil
import sys

import chess
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.coaching_moment_facts import (  # noqa: E402
    build_moment_facts,
    cached_moment_facts,
    clear_facts_cache,
    facts_cache_stats,
    legal_replies_after,
)


@pytest.fixture(autouse=True)
def _no_cache_between_tests():
    """Each test pays for its own search; the cache is the thing under test."""
    clear_facts_cache()
    yield
    clear_facts_cache()

MISTAKE_FEN = "r1b2rk1/ppp1n3/4p1p1/5nQR/2B1q3/2P5/PBPP1PP1/2KR4 w - - 1 17"
CHOICE_FEN = "r2qk2r/2pb1pp1/p1n5/1pbNp2p/1P6/2P5/P1BP1PPP/R1BQ1RK1 b kq - 0 15"
# Ra8+ leaves the king exactly one square. The positive control for forcedness.
FORCED_FEN = "7k/6p1/7p/8/8/8/8/R6K w - - 0 1"


class FakeEngine:
    """Returns a scripted MultiPV answer, and records what it was asked."""

    def __init__(self, rows, fallback_cp=None):
        self._rows = rows
        self._fallback_cp = fallback_cp
        self.candidate_calls = 0
        self.analyse_calls = 0

    def get_candidate_lines(self, board, num=8, depth=18, pv_length=8):
        self.candidate_calls += 1
        return list(self._rows)

    # Mirrors StockfishEngine, which holds the raw engine on `.engine`.
    @property
    def engine(self):
        outer = self

        class _Raw:
            def analyse(self, board, limit, **kw):
                outer.analyse_calls += 1
                if outer._fallback_cp is None:
                    raise RuntimeError("no eval available")
                return {"score": chess.engine.PovScore(
                    chess.engine.Cp(outer._fallback_cp), board.turn)}

        return _Raw()


def test_legal_replies_is_exact_and_needs_no_engine():
    board = chess.Board(MISTAKE_FEN)
    assert legal_replies_after(board, "Rh8+") == ("Kf7", "Kg7", "Kxh8")
    assert legal_replies_after(chess.Board(FORCED_FEN), "Ra8+") == ("Kh7",)


def test_forcedness_is_a_property_of_the_reply_set():
    rows = [{"move_san": "Ra8+", "move_uci": "a1a8", "eval_cp": 900,
             "line_san": ["Ra8+", "Kh7"]}]
    facts = build_moment_facts(fen_before=FORCED_FEN, played_san="Ra8+",
                               move_number=1, engine=FakeEngine(rows))
    assert facts.played.reply_is_forced is True
    assert facts.played.legal_replies == ("Kh7",)


def test_the_played_move_is_always_present_even_outside_the_top_moves():
    """Rh8+ is a blunder, so the engine never names it. It is still the subject."""
    rows = [
        {"move_san": "Bd3", "move_uci": "c4d3", "eval_cp": 912, "line_san": ["Bd3", "Qc6"]},
        {"move_san": "Bb5", "move_uci": "c4b5", "eval_cp": 681, "line_san": ["Bb5", "Ng7"]},
    ]
    engine = FakeEngine(rows, fallback_cp=317)  # +317 for the OPPONENT after Rh8+
    facts = build_moment_facts(fen_before=MISTAKE_FEN, played_san="Rh8+",
                               move_number=17, engine=engine)
    assert facts.played.san == "Rh8+"
    assert facts.played.is_played is True
    assert facts.played.is_engine_best is False
    # The opponent's +317 is the mover's -317. Getting this sign wrong would tell
    # a player who threw the game away that he was still winning.
    assert facts.played.eval_cp == -317
    assert engine.analyse_calls == 1, "one extra call, only when the move is outside the top"
    assert [o.san for o in facts.alternatives] == ["Bd3", "Bb5"]


def test_no_second_engine_call_when_the_played_move_is_already_there():
    rows = [
        {"move_san": "Bg4", "move_uci": "d7g4", "eval_cp": -51, "line_san": ["Bg4", "Qe1"]},
        {"move_san": "Ba7", "move_uci": "c5a7", "eval_cp": -93, "line_san": ["Ba7", "Ne3"]},
    ]
    engine = FakeEngine(rows)
    facts = build_moment_facts(fen_before=CHOICE_FEN, played_san="Ba7",
                               move_number=15, engine=engine)
    assert engine.analyse_calls == 0
    assert facts.played.eval_cp == -93


def test_spread_separates_a_forced_choice_from_a_free_one():
    """The deterministic signal for which conversation this is."""
    narrow = build_moment_facts(
        fen_before=CHOICE_FEN, played_san="Ba7", move_number=15,
        engine=FakeEngine([
            {"move_san": "Bg4", "move_uci": "d7g4", "eval_cp": -51, "line_san": ["Bg4"]},
            {"move_san": "Bd6", "move_uci": "c5d6", "eval_cp": -71, "line_san": ["Bd6"]},
            {"move_san": "Ba7", "move_uci": "c5a7", "eval_cp": -93, "line_san": ["Ba7"]},
        ]))
    wide = build_moment_facts(
        fen_before=MISTAKE_FEN, played_san="Rh8+", move_number=17,
        engine=FakeEngine([
            {"move_san": "Bd3", "move_uci": "c4d3", "eval_cp": 912, "line_san": ["Bd3"]},
        ], fallback_cp=317))
    assert narrow.spread_cp() == 42
    assert wide.spread_cp() == 1229
    assert narrow.spread_cp() < wide.spread_cp()


def test_stored_analysis_is_carried_not_overwritten():
    facts = build_moment_facts(
        fen_before=CHOICE_FEN, played_san="Ba7", move_number=15,
        stored={"cp_loss": 32, "evaluation": "inaccuracy", "best_move": "Bg4"},
        engine=FakeEngine([
            {"move_san": "Ba7", "move_uci": "c5a7", "eval_cp": -93, "line_san": ["Ba7"]}]))
    assert facts.stored["cp_loss"] == 32          # stored frame, untouched
    assert facts.played.eval_cp == -93            # engine frame, labelled
    assert facts.engine["frame"] == "mover_relative"
    assert facts.engine["source"] == "lazy_at_selected_moment"


def test_an_unscored_engine_does_not_fabricate_a_number():
    facts = build_moment_facts(
        fen_before=MISTAKE_FEN, played_san="Rh8+", move_number=17,
        engine=FakeEngine([
            {"move_san": "Bd3", "move_uci": "c4d3", "eval_cp": 912, "line_san": ["Bd3"]}],
            fallback_cp=None))
    assert facts.played.eval_cp is None
    assert facts.spread_cp() is None  # one scored option is not a spread


@pytest.mark.skipif(
    not (os.environ.get("COACHING_TEST_STOCKFISH") or shutil.which("stockfish")),
    reason="needs a Stockfish binary; set COACHING_TEST_STOCKFISH",
)
def test_real_engine_agrees_on_both_demonstration_positions():
    from stockfish_service import StockfishEngine

    path = os.environ.get("COACHING_TEST_STOCKFISH") or shutil.which("stockfish")
    with StockfishEngine(path=path, threads=2, hash_mb=256) as eng:
        mistake = build_moment_facts(fen_before=MISTAKE_FEN, played_san="Rh8+",
                                     move_number=17, engine=eng)
        choice = build_moment_facts(fen_before=CHOICE_FEN, played_san="Ba7",
                                    move_number=15, engine=eng)
    # Directional, not exact: engine version and depth move the numbers, and a
    # test that pinned them would fail on the next Stockfish release.
    assert mistake.played.eval_cp is not None and mistake.played.eval_cp < 0
    assert mistake.alternatives[0].eval_cp > 500
    assert mistake.spread_cp() > 800
    assert mistake.played.legal_replies == ("Kf7", "Kg7", "Kxh8")
    assert choice.spread_cp() < 200
    assert {o.san for o in choice.options} >= {"Ba7", "Bg4"}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


# ------------------------------------------------- reusing the same evidence

def test_the_same_position_is_not_searched_twice():
    """§3. The reply turn ran the whole MultiPV search again for facts it had.

    The student's answer does not move the board, so the evidence behind the
    coach's reply is the evidence behind its question. That second search was
    most of the 24-30s a speaking turn cost.
    """
    rows = [{"move_san": "Bd3", "move_uci": "c4d3", "eval_cp": 912,
             "line_san": ["Bd3", "Qc6"]}]
    engine = FakeEngine(rows, fallback_cp=317)

    first = build_moment_facts(fen_before=MISTAKE_FEN, played_san="Rh8+",
                               move_number=17, engine=engine)
    assert engine.candidate_calls == 1

    second = build_moment_facts(fen_before=MISTAKE_FEN, played_san="Rh8+",
                                move_number=17, engine=engine)
    assert engine.candidate_calls == 1, "the reply must not search again"
    assert second is first
    assert facts_cache_stats()["hits"] == 1


def test_the_cache_can_be_read_without_an_engine_at_all():
    """So the caller can skip even starting Stockfish on a reply."""
    rows = [{"move_san": "Bd3", "move_uci": "c4d3", "eval_cp": 912,
             "line_san": ["Bd3", "Qc6"]}]
    assert cached_moment_facts(fen_before=MISTAKE_FEN, played_san="Rh8+") is None
    build_moment_facts(fen_before=MISTAKE_FEN, played_san="Rh8+",
                       move_number=17, engine=FakeEngine(rows, fallback_cp=317))
    got = cached_moment_facts(fen_before=MISTAKE_FEN, played_san="Rh8+")
    assert got is not None and got.played_san == "Rh8+"


def test_a_different_position_is_a_different_entry():
    """Keyed on the board, so one game's evidence can never answer another's."""
    rows = [{"move_san": "Bd3", "move_uci": "c4d3", "eval_cp": 912,
             "line_san": ["Bd3", "Qc6"]}]
    engine = FakeEngine(rows, fallback_cp=317)
    build_moment_facts(fen_before=MISTAKE_FEN, played_san="Rh8+",
                       move_number=17, engine=engine)
    other = "7k/6p1/7p/8/8/8/8/R6K w - - 0 1"
    assert cached_moment_facts(fen_before=other, played_san="Ra8+") is None
    build_moment_facts(fen_before=other, played_san="Ra8+", move_number=1,
                       engine=FakeEngine([{"move_san": "Ra8+", "move_uci": "a1a8",
                                           "eval_cp": 50, "line_san": ["Ra8+"]}]))
    assert engine.candidate_calls == 1
