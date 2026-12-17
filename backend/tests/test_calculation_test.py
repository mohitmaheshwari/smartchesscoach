"""Grading a calculated line, against the real engine.

These run Stockfish rather than a stub. The whole point of the exercise is that
the engine is the authority on whether a line holds, and a stub would only test
that the code agrees with my own chess -- which is exactly the thing that was
wrong when the Ruy Lopez "pin" turned out to be a skewer.
"""
from __future__ import annotations

import chess
import pytest

from services.calculation_test import (
    FOUND, MISSED, NOT_CHECKED, SOUND, TOO_EASY, UNSOUND,
    grade_line, required_depth,
)
from stockfish_service import StockfishEngine


@pytest.fixture(scope="module")
def engine():
    with StockfishEngine() as wrapper:
        yield wrapper.engine


# A forced mate in one: Qh5xf7 is mate. Nothing to calculate past it.
MATE_IN_ONE = "rnbqkbnr/pppp1ppp/8/4p3/5PPQ/8/PPPPP2P/RNB1KBNR b KQkq - 1 3"
# Scholar's-mate shape, white to move: Qxf7 is mate.
# Step 8A: this FEN used to read "r1bqkbnr/..." -- Black had THREE bishops and
# 17 pieces, python-chess calls it invalid, and Stockfish 17.1 crashes on it
# (exit 0xC0000005), so every test in this file failed against a real engine.
SCHOLARS = "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5Q2/PPPP1PPP/RNB1K1NR w KQkq - 4 4"


def test_the_first_move_decides_whether_they_found_the_idea(engine):
    r = grade_line(SCHOLARS, ["Qxf7#"], engine)
    assert r["found_the_idea"] == FOUND
    assert r["sound_through"] == 1


def test_a_move_that_throws_the_position_away_is_not_the_idea(engine):
    r = grade_line(SCHOLARS, ["Qd1"], engine)
    assert r["found_the_idea"] == MISSED
    assert r["sound_through"] == 0
    assert r["plies"][0]["verdict"] == UNSOUND


def test_grading_stops_at_the_first_unsound_half_move(engine):
    """Everything after a wrong move is a line from a position that would not
    have arisen, so it is not graded and not counted."""
    r = grade_line(SCHOLARS, ["Qd1", "Nf6", "Qxf7#"], engine)
    assert r["sound_through"] == 0
    assert len(r["plies"]) == 1, "it kept grading past the break"


def test_an_unreadable_move_is_reported_not_guessed(engine):
    r = grade_line(SCHOLARS, ["Qxz9"], engine)
    assert r["plies"][0]["verdict"] == "could not read that move"
    assert r["sound_through"] == 0


def test_an_illegal_move_is_not_accepted_as_a_calculation(engine):
    r = grade_line(SCHOLARS, ["Qxf8"], engine)
    assert r["sound_through"] == 0


# ── the opponent is held to a different standard ──────────────────────

def test_a_feeble_reply_for_the_opponent_is_called_out(engine):
    """A player who answers their own best move with a gift for the opponent
    has calculated nothing. This is the trap the exercise exists to catch."""
    # 1...exf4 is fine for black; white then has a strong answer. Giving white
    # a weak one instead should not count as having seen the defence.
    start = "rnbqkbnr/pppp1ppp/8/4p3/5P2/8/PPPPP1PP/RNBQKBNR b KQkq - 0 2"
    r = grade_line(start, ["exf4", "a3"], engine)
    assert r["plies"][1]["by"] == "opponent"
    assert r["plies"][1]["verdict"] == TOO_EASY
    assert r["sound_through"] == 1, "the feeble reply was counted as sound"


def test_the_player_and_the_opponent_alternate(engine):
    """A quiet position on purpose. In SCHOLARS mate is on the board, so ANY
    other first move is correctly unsound and grading stops at ply 1 -- which
    is right, and makes it useless for testing alternation."""
    r = grade_line(chess.STARTING_FEN, ["e4", "e5"], engine)
    assert [p["by"] for p in r["plies"]][:2] == ["you", "opponent"]
    assert r["sound_through"] == 2


# ── depth ─────────────────────────────────────────────────────────────

def test_a_position_that_ends_at_once_needs_no_depth(engine):
    board = chess.Board(SCHOLARS)
    assert required_depth(board, engine) <= 2


def test_stopping_short_is_recorded_separately_from_going_wrong(engine):
    """Two different failures, two different things to tell a player."""
    r = grade_line(SCHOLARS, ["Qxf7#"], engine)
    # A sound line that ran to the end of the position is not "stopped early".
    assert r["stopped_early"] in (False, None)


def test_the_line_may_be_any_length(engine):
    one = grade_line(SCHOLARS, ["Qxf7#"], engine)
    assert one["sound_through"] == 1
    longer = grade_line(
        "rnbqkbnr/pppp1ppp/8/4p3/5P2/8/PPPPP1PP/RNBQKBNR b KQkq - 0 2",
        ["exf4", "Nf3", "g5", "h4"], engine)
    assert len(longer["plies"]) >= 2


# ── judging the end ───────────────────────────────────────────────────

def test_calling_a_won_position_won_is_right(engine):
    r = grade_line(SCHOLARS, ["Qxf7#"], engine, verdict="winning")
    assert r["judged_the_end"]["right"] is True


def test_seeing_the_line_but_misjudging_the_end_is_recorded(engine):
    """A player can calculate correctly and still be wrong about the result.
    Folding that into one score would hide it."""
    r = grade_line(SCHOLARS, ["Qxf7#"], engine, verdict="level")
    assert r["judged_the_end"]["right"] is False
    assert r["judged_the_end"]["actually"] == "winning"
    assert r["sound_through"] == 1, "the misjudgement wrongly cost them the line"


def test_no_verdict_asked_means_none_reported(engine):
    r = grade_line(SCHOLARS, ["Qxf7#"], engine)
    assert r["judged_the_end"] is None


# ── the sound line must start with the best move ─────────────────────
#
# pv_after_best is the continuation AFTER the best move and does not contain
# it. Handing that to the grader starts the line one half-move in, and its
# first move is not even legal from the test position. The symptom was the
# engine's OWN line grading as unsound at ply 1, which is the control that
# caught it.

def test_the_engine_own_line_grades_as_fully_sound(engine):
    """If the sound line is not sound, the grader is wrong. This is the
    control, and it is the one that found the off-by-one."""
    fen = "5N1k/1p4p1/7p/2p1P3/1pP5/4q3/6PP/5K2 b - - 0 37"
    # Step 8A: the line is the engine's own, read with the grader's settings
    # (one thread, cleared hash, depth 18). The stored line Kg8 Nd7 Qd3+ Kf2
    # came from another engine run; at these settings Ng6 is 86 cp better
    # than Nd7 for White, past the opponent's 60 cp slack. The old grader
    # "passed" it only by luck of the hash: two runs gave two different bests.
    board = chess.Board(fen)
    info = engine.analyse(board, chess.engine.Limit(depth=18), game=object())
    line = [m.uci() for m in info["pv"][:4]]
    assert line[0] == "h8g8"          # Kg8, as stored
    r = grade_line(fen, line, engine)
    assert r["sound_through"] == len(line), r["plies"]
    assert r["found_the_idea"] == FOUND


def test_the_continuation_alone_is_not_playable_from_the_position(engine):
    """Proves the off-by-one is real and not a quirk of one grader run."""
    fen = "5N1k/1p4p1/7p/2p1P3/1pP5/4q3/6PP/5K2 b - - 0 37"
    r = grade_line(fen, ["Nd7"], engine)
    assert r["sound_through"] == 0
    assert r["plies"][0]["verdict"] == "could not read that move"


# ── being told the right move is not teaching ────────────────────────

def test_a_wrong_move_comes_back_with_the_line_that_works(engine):
    """"c6 was the move" and nothing else is the empty card this product has
    been criticised for all week. The continuation is what makes it a lesson."""
    r = grade_line(SCHOLARS, ["Qd1"], engine)
    assert r["sound_through"] == 0
    assert len(r["sound_continuation"]) >= 1, r
    assert r["sound_continuation"][0] == "Qxf7#"


def test_a_line_that_holds_needs_no_correction(engine):
    r = grade_line(SCHOLARS, ["Qxf7#"], engine)
    assert r["sound_continuation"] == []


# ── Step 8A: missing evidence is never a verdict ──────────────────────

class _NoScoreEngine:
    """An engine that answers with a line but no evaluation, the way a search
    that was cut short or failed can. The grader must not turn that into
    "nothing given up"."""

    def __init__(self, score_after: int = 0):
        self.calls = 0
        self.score_after = score_after   # answer with no score from this call on

    def analyse(self, board, limit, multipv=None, game=None, root_moves=None):
        self.calls += 1
        move = (root_moves or list(board.legal_moves))[0]
        info = {"pv": [move]}
        if self.calls <= self.score_after:
            info["score"] = chess.engine.PovScore(chess.engine.Cp(0), board.turn)
        return [info] if multipv else info


def test_a_missing_evaluation_is_not_graded_sound():
    """calculation_test.py:182 at 673ce7b6a read `else 0`: a missing evaluation
    gave up nothing, so the move was SOUND and the idea FOUND."""
    r = grade_line(chess.STARTING_FEN, ["e4"], _NoScoreEngine())
    assert r["plies"][0]["verdict"] == NOT_CHECKED
    assert r["plies"][0]["gave_up_cp"] is None
    assert r["found_the_idea"] is None
    assert r["sound_through"] == 0
    assert r["not_checked"] is True
    assert r["stopped_early"] is None


def test_a_missing_evaluation_on_the_opponent_move_stops_the_grading():
    # With every score present, the same two half-moves grade sound.
    first = grade_line(chess.STARTING_FEN, ["e4", "e5"], _NoScoreEngine(score_after=10**6))
    assert first["sound_through"] == 2
    # Scores for White's first move only: the opponent's half-move has none.
    r = grade_line(chess.STARTING_FEN, ["e4", "e5"], _CountingNoScoreAfterFirstPly())
    assert r["plies"][0]["verdict"] == SOUND
    assert r["plies"][1]["verdict"] == NOT_CHECKED
    assert r["sound_through"] == 1
    assert r["not_checked"] is True


class _CountingNoScoreAfterFirstPly(_NoScoreEngine):
    """Scores the first half-move's reads, then stops giving scores."""

    def analyse(self, board, limit, multipv=None, game=None, root_moves=None):
        info = super().analyse(board, limit, multipv=multipv, game=game, root_moves=root_moves)
        rows = info if isinstance(info, list) else [info]
        if board.fullmove_number == 1 and board.turn == chess.WHITE:
            for row in rows:
                row["score"] = chess.engine.PovScore(chess.engine.Cp(30), board.turn)
        return info


def test_a_missing_evaluation_gives_no_required_depth():
    """Before Step 8A the walk skipped a missing evaluation and still returned
    a number of half-moves nobody had measured."""
    assert required_depth(chess.Board(), _NoScoreEngine()) is None
    assert required_depth(chess.Board(), _NoScoreEngine(score_after=1)) is None


def test_no_verdict_is_judged_on_a_line_that_could_not_be_checked():
    r = grade_line(chess.STARTING_FEN, ["e4"], _NoScoreEngine(), verdict="level")
    assert r["judged_the_end"] is None


# ── Step 8A: every good move counts, and a lost position is said so ────

G_S09_18 = "N2k3r/pp2np1p/3p4/4p1N1/4P1Q1/b2P4/PqP1K1PP/2R4R b - - 2 16"


def test_close_moves_are_all_good_moves(engine):
    """In the start position several first moves are inside the slack; the
    test must not name one of them as the only move."""
    r = grade_line(chess.STARTING_FEN, ["d4"], engine)
    assert r["plies"][0]["verdict"] == SOUND
    assert len(r["plies"][0]["good_moves"]) >= 2, r["plies"][0]
    assert "d4" in r["plies"][0]["good_moves"]


def test_the_rf8_case_qxa2_is_not_marked_wrong(engine):
    """G-S09-18 (Step 7): the test said "Rf8 was the move". A multi-line
    search, one thread, cleared hash, depth 18 puts Qxa2 first."""
    r = grade_line(G_S09_18, ["Qxa2"], engine)
    assert r["plies"][0]["verdict"] == SOUND, r["plies"][0]
    assert r["found_the_idea"] == FOUND
    assert r["lost_before_you_moved"] is True


def test_the_rf8_case_names_the_good_moves_and_says_it_was_lost(engine):
    r = grade_line(G_S09_18, ["f5", "exf5", "Qxa2"], engine)
    ply = r["plies"][0]
    assert ply["verdict"] == UNSOUND
    assert "Qxa2" in ply["good_moves"]
    assert "f5" not in ply["good_moves"]
    assert ply["already_lost"] is True
    assert r["lost_before_you_moved"] is True


def test_the_same_position_grades_the_same_every_time(engine):
    """Cleared hash, one thread, fixed depth: the order of earlier work must
    not change the answer."""
    first = grade_line(G_S09_18, ["Rf8"], engine)
    grade_line(chess.STARTING_FEN, ["e4", "e5", "Nf3"], engine)
    again = grade_line(G_S09_18, ["Rf8"], engine)
    assert first["plies"] == again["plies"]
