"""A move's loss is measured by scoring it and the best move in ONE search.

The tester's report (2026-12-14, item 6): the review called galsanje
23...Nxf1 "a small mistake ... They missed Qg5". Stockfish at depth 22 has
Nxf1 as Black's best move (+2.23 for White) and Qg5 no better (+2.31).

The loss came from two separate searches: the best move's score from a
search of the position before the move, minus the score of a second search
of the position after it. Two trees carry two lots of noise, and on the test
copy 27 opponent cards called a move a mistake when a single search scored
it within 20 points of the move the card said was missed. One of them is
f0077c42 10.Re1, used below: the stored loss was 30 (36 by the review's own
swing). One search is not steady either at depth 18: the same pair measured
46, 49 and 27 points apart at depths 18, 20 and 22. So a loss over the
inaccuracy bar is looked at again at depth 22, and the deeper answer stands.
"""
import asyncio
import os

import chess
import chess.engine
import pytest

from stockfish_service import _pair_scores, same_root_cp_loss


def _info(move_uci, cp=None, mate=None, turn=chess.WHITE):
    score = chess.engine.Mate(mate) if mate is not None else chess.engine.Cp(cp)
    return {"pv": [chess.Move.from_uci(move_uci)], "score": chess.engine.PovScore(score, turn)}


BEST, PLAYED = chess.Move.from_uci("d3d4"), chess.Move.from_uci("f1e1")


class TestTheArithmetic:
    def test_both_moves_read_from_one_search(self):
        pair = _pair_scores([_info("d3d4", 581), _info("f1e1", 568)], BEST, PLAYED)
        assert pair == (581, 568)
        assert same_root_cp_loss(pair, is_white_move=True) == 13

    def test_black_moves_are_read_from_blacks_side(self):
        # White-POV scores -200 (best) and -150 (played): Black gave up 50.
        assert same_root_cp_loss((-200, -150), is_white_move=False) == 50

    def test_a_played_move_scored_higher_loses_nothing(self):
        assert same_root_cp_loss((100, 120), is_white_move=True) == 0

    def test_a_missing_move_gives_no_answer(self):
        assert _pair_scores([_info("d3d4", 581)], BEST, PLAYED) is None
        assert same_root_cp_loss(None, is_white_move=True) is None

    def test_mates_use_the_evaluate_convention(self):
        pair = _pair_scores([_info("d3d4", mate=3), _info("f1e1", 40)], BEST, PLAYED)
        assert pair[0] == 10000 - 30


RE1 = "r1b1k1nr/p1p2ppp/3b4/1pqnN3/8/1B1P4/PPP2PPP/RNBQ1RK1 w kq - 1 10"


def _stockfish():
    from config import STOCKFISH_PATH
    path = os.environ.get("STOCKFISH_PATH") or STOCKFISH_PATH
    if not path or not os.path.exists(path):
        pytest.skip("no Stockfish binary here")
    return path


class _Depths:
    """An engine whose one-search answer depends only on the depth asked."""

    def __init__(self, by_depth):
        self.by_depth, self.asked = by_depth, []

    def played_vs_best(self, board, best, played, depth):
        self.asked.append(depth)
        return self.by_depth.get(depth)


class TestALossIsConfirmedDeeper:
    """Re1 in f0077c42, measured one search at a time: 46 at depth 18, 27 at 22."""

    def test_a_flagged_loss_is_looked_at_again_and_the_deeper_answer_stands(self):
        from stockfish_service import CONFIRM_DEPTH, measured_loss
        eng = _Depths({18: (576, 530), CONFIRM_DEPTH: (583, 556)})
        assert measured_loss(eng, chess.Board(RE1), BEST, PLAYED, 18) == 27
        assert eng.asked == [18, CONFIRM_DEPTH]

    def test_a_loss_under_the_bar_is_not_searched_again(self):
        from stockfish_service import measured_loss
        eng = _Depths({18: (576, 560)})
        assert measured_loss(eng, chess.Board(RE1), BEST, PLAYED, 18) == 16
        assert eng.asked == [18]

    def test_a_loss_far_from_any_grade_line_keeps_its_first_answer(self):
        # 276 is a "serious" loss at depth 18 and would be one at 22 too: the
        # deeper look cannot change the card, so it is not paid for.
        from stockfish_service import CONFIRM_DEPTH, measured_loss
        eng = _Depths({18: (576, 300), CONFIRM_DEPTH: (590, 310)})
        assert measured_loss(eng, chess.Board(RE1), BEST, PLAYED, 18) == 276
        assert eng.asked == [18]

    def test_a_loss_near_a_grade_line_is_looked_at_again(self):
        from stockfish_service import CONFIRM_DEPTH, measured_loss
        eng = _Depths({18: (576, 481), CONFIRM_DEPTH: (583, 503)})   # 95, near the 100 line
        assert measured_loss(eng, chess.Board(RE1), BEST, PLAYED, 18) == 80
        assert eng.asked == [18, CONFIRM_DEPTH]

    def test_no_deeper_answer_keeps_the_first_one(self):
        from stockfish_service import measured_loss
        eng = _Depths({18: (576, 530)})
        assert measured_loss(eng, chess.Board(RE1), BEST, PLAYED, 18) == 46

    def test_a_black_move_is_read_from_blacks_side(self):
        from stockfish_service import measured_loss
        board = chess.Board("4k3/8/8/8/8/8/8/4K3 b - - 0 1")
        best, played = chess.Move.from_uci("e8d8"), chess.Move.from_uci("e8f8")
        assert measured_loss(_Depths({18: (-20, 0)}), board, best, played, 18) == 20


class TestWithTheEngine:
    def test_the_engine_scores_both_moves_in_one_search(self):
        from stockfish_service import StockfishEngine
        with StockfishEngine(path=_stockfish()) as eng:
            pair = eng.played_vs_best(chess.Board(RE1), BEST, PLAYED, 12)
        assert pair is not None and all(isinstance(x, int) for x in pair)

    def test_the_prefetched_table_answers_the_same_question(self):
        from stockfish_service import StockfishEngine, _PrefetchedEngine, _run_searches
        path = _stockfish()
        job = (RE1, 12, 2, (BEST.uci(), PLAYED.uci()))
        table = _run_searches([job], 1, path)
        assert job in table
        with StockfishEngine(path=path) as eng:
            pre = _PrefetchedEngine(eng, table)
            pair = pre.played_vs_best(chess.Board(RE1), BEST, PLAYED, 12)
        assert pre.hits == 1 and pair is not None

    def test_a_whole_game_stores_how_each_loss_was_measured(self):
        import stockfish_service as ss
        old = ss.ANALYSIS_STOCKFISH_PATH
        ss.ANALYSIS_STOCKFISH_PATH = _stockfish()
        try:
            out = ss.analyze_game_with_stockfish("1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0", "white", depth=8)
        finally:
            ss.ANALYSIS_STOCKFISH_PATH = old
        rows = out["moves"] + out["opponent_moves"]
        # Every fault is measured in one search; a move left to the older
        # arithmetic was under 30 on it, a "good" move either way.
        assert rows and any(r["cp_loss"] >= 30 for r in rows)
        assert all(r["cp_loss_basis"] == "same_root" for r in rows if r["cp_loss"] >= 30)
        assert all(r["cp_loss"] < 30 for r in rows if r["cp_loss_basis"] is None)


# The review: f0077c42, the student is Black. 9...Bd6 10.Re1 Be6.
PGN = ('[SetUp "1"]\n[FEN "r1b1kbnr/p1p2ppp/8/1pqnN3/8/1B1P4/PPP2PPP/RNBQ1RK1 b kq - 0 9"]\n\n'
       "9... Bd6 10. Re1 Be6 *")
MINE = [
    dict(move_number=9, move="Bd6", fen_before="r1b1kbnr/p1p2ppp/8/1pqnN3/8/1B1P4/PPP2PPP/RNBQ1RK1 b kq - 0 9",
         best_move="Ngf6", best_move_uci="g8f6", cp_loss=165, eval_before=425, eval_after=581,
         pv_after_best=[], pv_after_played=[], is_opponent_move=False, evaluation="mistake"),
    dict(move_number=10, move="Be6", fen_before="r1b1k1nr/p1p2ppp/3b4/1pqnN3/8/1B1P4/PPP2PPP/RNBQR1K1 b kq - 2 10",
         best_move="Be6", best_move_uci="c8e6", cp_loss=0, eval_before=545, eval_after=557,
         pv_after_best=[], pv_after_played=[], is_opponent_move=False, evaluation="best"),
]


def _their_re1(**extra):
    from services.game_decryption_v5_service import generate_game_decryption_v5
    from tests.test_card_reason import _NoRows
    theirs = dict(move_number=10, move="Re1", move_uci="f1e1", fen_before=RE1, best_move="d4",
                  best_move_uci="d3d4", cp_loss=30, eval_before=581, eval_after=545,
                  pv_after_best=[], pv_after_played=[], is_opponent_move=True, evaluation="excellent")
    theirs.update(extra)
    cards = asyncio.run(generate_game_decryption_v5(
        PGN, "black", [dict(m) for m in MINE], "u1", _NoRows(), game_id="g1",
        opponent_move_evaluations=[theirs], persist_learning_side_effects=False,
        allow_llm_polish=False))
    return next(c for c in cards if c["move_san"] == "Re1")


class TestTheReviewGradesFromOneSearch:
    def test_old_rows_still_grade_from_the_swing(self):
        # Control: a row stored before this change has no basis, and the
        # review grades it as it always did.
        assert _their_re1()["severity_canonical"] in ("inaccuracy", "opp_inaccuracy")

    def test_a_one_search_loss_under_the_bar_is_not_a_mistake(self):
        card = _their_re1(cp_loss=13, cp_loss_basis="same_root")
        assert card["severity_canonical"] == "good"
        assert "mistake" not in (card.get("caption") or "")

    def test_a_one_search_loss_over_the_bar_still_is(self):
        card = _their_re1(cp_loss=140, cp_loss_basis="same_root")
        assert card["severity_canonical"] in ("mistake", "opp_mistake")


# ---- the first words a new student waits for (2026-12-14) ---------------------------------
# Scoring every move side by side made the first words take 92 s against 27 s on
# 5 test games. The first words only ever show the student's own moves that lost
# first_discovery.MIN_LOSS_CP or more, so only those are scored there, at the
# analysis depth; the full read does the rest.

class TestTheFirstWordsMeasureOnlyWhatTheyCanShow:
    def test_the_bar_is_the_first_moments_own(self):
        from services.first_discovery import MIN_LOSS_CP
        from stockfish_service import FIRST_WORDS_PAIR_FROM_CP
        assert FIRST_WORDS_PAIR_FROM_CP == MIN_LOSS_CP

    def test_no_deeper_look_when_told_not_to(self):
        from stockfish_service import measured_loss
        eng = _Depths({18: (576, 530)})
        assert measured_loss(eng, chess.Board(RE1), BEST, PLAYED, 18, confirm=False) == 46
        assert eng.asked == [18]

    @staticmethod
    def _jobs(monkeypatch, same_root):
        """Run the prefetch on 1.e4 e5 2.Nf3 Nc6 with made-up searches; return every job asked.

        White-POV scores of each position's own search: the student (White)
        loses 150 with 1.e4 and 40 with 2.Nf3; Black loses 350 with 1...e5.
        Every move differs from the engine's, and each side-by-side search
        says the played move is 50 worse."""
        import io

        import chess.pgn

        import stockfish_service as sf
        game = chess.pgn.read_game(io.StringIO("1. e4 e5 2. Nf3 Nc6 *"))
        b, fens = game.board(), []
        for mv in game.mainline_moves():
            fens.append(b.fen())
            b.push(mv)
        fens.append(b.fen())
        evals = dict(zip(fens, [(0, "d2d4"), (-150, "c7c5"), (200, "d2d4"), (160, "d7d6"), (160, "a2a3")]))
        asked = []

        def fake(jobs, workers, path):
            out = {}
            for job in jobs:
                asked.append(job)
                fen, _d, mpv = job[:3]
                if len(job) > 3:
                    turn = chess.Board(fen).turn
                    best, played = (chess.Move.from_uci(u) for u in job[3])
                    cp = evals[fen][0]
                    worse = cp - 50 if turn == chess.WHITE else cp + 50
                    out[job] = [{"score": chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE), "pv": [best]},
                                {"score": chess.engine.PovScore(chess.engine.Cp(worse), chess.WHITE), "pv": [played]}]
                elif mpv == 1 and fen in evals:
                    cp, mv = evals[fen]
                    out[job] = {"score": chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
                                "pv": [chess.Move.from_uci(mv)]}
            return out

        monkeypatch.setattr(sf, "_run_searches", fake)
        sf._prefetch_positions(game, 18, 1, "unused", "white", None, same_root)
        return fens, asked

    def test_first_words_score_only_the_students_costly_moves_and_never_deeper(self, monkeypatch):
        from stockfish_service import CONFIRM_DEPTH
        fens, asked = self._jobs(monkeypatch, "first_words")
        pairs = [j for j in asked if len(j) > 3]
        assert [j[0] for j in pairs] == [fens[0]]          # 1.e4 only: 2.Nf3 lost 40, 1...e5 is Black's
        assert not [j for j in asked if j[1] == CONFIRM_DEPTH]

    def test_the_full_read_scores_every_possible_fault_and_looks_deeper_near_a_line(self, monkeypatch):
        from stockfish_service import CONFIRM_DEPTH
        fens, asked = self._jobs(monkeypatch, "all")
        # 1.e4 (150), 1...e5 (350) and 2.Nf3 (40); 2...Nc6 lost nothing on either number.
        assert sorted(j[0] for j in asked if len(j) > 3 and j[1] == 18) == sorted(fens[:3])
        # each side-by-side answer is 50, on the opponent's 50 line: all three looked at again
        assert sorted(j[0] for j in asked if j[1] == CONFIRM_DEPTH) == sorted(fens[:3])
