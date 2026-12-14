"""A move that lets in a forced mate is graded as one, at any length.

Two cards on the test copy (2026-12-14):

- 5a26ab68 17.Be3 lets in mate in 8. One depth-18 search of the position
  after the move saw the mate, another did not, and that card read
  "inaccuracy". The search that scores the played move and the best move
  side by side saw it, so the row now takes the mate from there.
- 88fa1cf8 44.Ra4 lets in mate in 13 from a lost position. It was graded a
  blunder, but the card read "Ra4 doesn't change much here", the line kept
  for small slips in a game already lost.

The mate is named in words only when a replayed line proves it within seven
plies (allowed_mate_detector, unchanged here).
"""
import json
import os

import chess
import pytest

import stockfish_service as ss
from services.caption_templates import select_first_match
from stockfish_service import mate_the_pair_saw, measured_loss


class TestTheMateThePairSaw:
    def test_a_white_move_that_lets_black_mate(self):
        # Black mates in 8 after the played move; the best move is -7.6.
        assert mate_the_pair_saw((-760, -9920), mover_is_white=True) == -8

    def test_a_black_move_that_lets_white_mate(self):
        assert mate_the_pair_saw((150, 9870), mover_is_white=False) == 13

    def test_no_mate_after_the_played_move(self):
        assert mate_the_pair_saw((-760, -1500), mover_is_white=True) is None

    def test_mated_after_the_best_move_too(self):
        # Nothing could be done: the rule does not apply.
        assert mate_the_pair_saw((-9950, -9980), mover_is_white=True) is None

    def test_a_mate_for_the_mover_is_not_against_them(self):
        assert mate_the_pair_saw((9990, 9950), mover_is_white=True) is None

    def test_no_pair(self):
        assert mate_the_pair_saw(None, mover_is_white=True) is None


class _Depths:
    def __init__(self, by_depth):
        self.by_depth = by_depth

    def played_vs_best(self, board, best, played, depth):
        return self.by_depth.get(depth)


class TestMeasuredLossShowsItsPair:
    BOARD = chess.Board()
    BEST, PLAYED = chess.Move.from_uci("e2e4"), chess.Move.from_uci("f2f3")

    def test_the_pair_the_answer_came_from(self):
        seen = {}
        measured_loss(_Depths({18: (30, -9920)}), self.BOARD, self.BEST, self.PLAYED, 18,
                      confirm=False, seen=seen)
        assert seen["pair"] == (30, -9920)

    def test_the_deeper_pair_when_the_loss_was_looked_at_again(self):
        seen = {}
        # 95 sits near the 100 line, so depth 22 is asked and its answer stands.
        measured_loss(_Depths({18: (30, -65), 22: (30, -9920)}), self.BOARD, self.BEST, self.PLAYED, 18,
                      confirm=True, seen=seen)
        assert seen["pair"] == (30, -9920)


def _stockfish():
    from config import STOCKFISH_PATH
    path = os.environ.get("STOCKFISH_PATH") or STOCKFISH_PATH
    if not path or not os.path.exists(path):
        pytest.skip("no Stockfish binary here")
    return path


class TestTheRowCarriesTheMate:
    """1.f3 e5 2.g4 lets in Qh4#. The search of the position after 2.g4 is
    made to miss the mate, as the depth-18 search missed Be3's."""

    PGN = "1. f3 e5 2. g4 Nc6 *"

    def _run(self, monkeypatch):
        after_g4 = chess.Board()
        for san in ("f3", "e5", "g4"):
            after_g4.push_san(san)
        real = ss.StockfishEngine.evaluate_position_with_line

        def misses_the_mate(self, board, depth=ss.DEFAULT_DEPTH, pv_length=12):
            if board.board_fen() == after_g4.board_fen() and board.turn == after_g4.turn:
                return -500, None, []
            return real(self, board, depth, pv_length)

        monkeypatch.setattr(ss.StockfishEngine, "evaluate_position_with_line", misses_the_mate)
        monkeypatch.setattr(ss, "ANALYSIS_STOCKFISH_PATH", _stockfish())
        out = ss.analyze_game_with_stockfish(self.PGN, "white", depth=10, prefetch_workers=1)
        rows = {r["move"]: r for r in out["moves"] + out["opponent_moves"]}
        return rows

    def test_the_played_move_carries_the_mate_the_pair_saw(self, monkeypatch):
        g4 = self._run(monkeypatch)["g4"]
        assert g4["mate_info"]["after"] == -1
        assert g4["eval_after"] == -9990

    def test_the_next_move_starts_from_its_own_search(self, monkeypatch):
        # The opponent is not marked for "missing" a mate their own search
        # never saw: Nc6 starts from what the search after 2.g4 said.
        nc6 = self._run(monkeypatch)["Nc6"]
        assert nc6["eval_before"] == -500
        assert (nc6.get("mate_info") or {}).get("before") is None


def _variants(rule):
    path = os.path.join(os.path.dirname(__file__), "..", "data", "captions", rule + ".json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["select_variant"]


class TestNoDoesntChangeMuchOnAMate:
    """Ra4's facts: lost before (-7.9), mate after, a one-search loss of 66."""

    def test_the_basic_mistake_rule(self):
        facts = {"user_is_losing": True, "walked_into_mate": True, "cp_loss": 66}
        pick = select_first_match(_variants("R_PROMOTED_basic_mistake"), facts)
        assert (pick or {}).get("variant") != "with_losing_position"

    def test_the_blunder_rule(self):
        facts = {"mover_is_user": True, "user_is_losing": True, "walked_into_mate": True,
                 "why_clause": None, "best_move_san_differs": True, "cp_loss": 66}
        pick = select_first_match(_variants("R12_blunder"), facts)
        assert (pick or {}).get("variant") != "user_losing_position"

    def test_a_slip_in_a_lost_game_still_gets_the_context_line(self):
        facts = {"user_is_losing": True, "walked_into_mate": False, "cp_loss": 66}
        pick = select_first_match(_variants("R_PROMOTED_basic_mistake"), facts)
        assert pick["variant"] == "with_losing_position"

    def test_the_fallback_ending_stays_off(self):
        from services.caption_fallback_tiers import _eval_suffix
        base = {"mover_is_user": True, "user_is_losing": True}
        assert _eval_suffix(base)
        assert _eval_suffix({**base, "walked_into_mate": True}) == ""
