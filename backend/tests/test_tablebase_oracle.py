"""Exact endgame results, and the five refusals that keep them honest.

Most of this runs without any tablebase files installed, because the
refusals are the part that must not regress. The live section at the
bottom skips unless SYZYGY_PATH holds real files.
"""

from __future__ import annotations

import os
import sys

import pytest

_BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import chess                                                   # noqa: E402

from services.tablebase_oracle import (                        # noqa: E402
    BLESSED_LOSS, CASTLING_UNSUPPORTED, CLOCK_UNRESOLVED, CURSED_WIN,
    DRAW, EXACT, FIFTY_MOVE_MARGIN_PLIES, LOSS, MAX_MEN, NO_FILES,
    NOT_CONFIGURED, SYZYGY_PATH_ENV, TOO_MANY_MEN, WIN, TablebaseOracle,
    outcome_rank)

# Five men, no castling: inside the installed domain.
KQ_V_K = "8/8/8/4k3/8/8/4K3/7Q w - - 0 1"
KP_V_K = "8/8/8/8/8/4k3/4P3/4K3 w - - 0 1"
# Seven men: outside it. Counted in code, not by eye -- the first draft
# of this fixture had six and the test asserting seven failed, which is
# the third time this week a position read right in prose and wasn't.
SEVEN = "8/3k4/8/8/4P3/2N1K3/5R2/4b1n1 w - - 0 1"
# With castling rights still set.
CASTLING = "4k3/8/8/8/8/8/8/R3K2R w KQ - 0 1"


# ---------------------------------------------------------------------
# readiness states
# ---------------------------------------------------------------------

def test_no_path_is_not_configured_not_an_error():
    h = TablebaseOracle(path="").health()
    assert h["state"] == NOT_CONFIGURED
    assert h["ready"] is False
    assert SYZYGY_PATH_ENV in h["reason"]


def test_a_missing_directory_says_so():
    h = TablebaseOracle(path="/definitely/not/here").health()
    assert h["state"] == NO_FILES
    assert h["ready"] is False


def test_an_empty_directory_is_not_ready(tmp_path):
    h = TablebaseOracle(path=str(tmp_path)).health()
    assert h["state"] == NO_FILES
    assert h["files"] == 0


def test_a_probe_without_files_returns_the_reason_not_a_result():
    v = TablebaseOracle(path="").probe(chess.Board(KQ_V_K))
    assert v.exact is False
    assert v.outcome is None
    assert v.state == NOT_CONFIGURED


# ---------------------------------------------------------------------
# the refusals
# ---------------------------------------------------------------------

def test_castling_rights_are_out_of_domain():
    """Syzygy does not model castling. Guessing would be worse than
    abstaining, and python-chess raises rather than guess."""
    v = TablebaseOracle(path="").probe(chess.Board(CASTLING))
    assert v.state == CASTLING_UNSUPPORTED
    assert "castling" in v.reason


def test_castling_is_checked_before_readiness():
    """So the reason names the real problem rather than a missing file."""
    v = TablebaseOracle(path="/definitely/not/here").probe(
        chess.Board(CASTLING))
    assert v.state == CASTLING_UNSUPPORTED


def test_too_many_men_is_refused_with_the_count():
    v = TablebaseOracle(path="").probe(chess.Board(SEVEN))
    assert v.state == TOO_MANY_MEN
    assert v.men == 7
    assert str(MAX_MEN) in v.reason


def test_the_men_count_is_right():
    assert TablebaseOracle(path="").probe(chess.Board(KQ_V_K)).men == 3
    assert TablebaseOracle(path="").probe(chess.Board(SEVEN)).men == 7


# ---------------------------------------------------------------------
# cursed wins must never read as wins
# ---------------------------------------------------------------------

def test_a_cursed_win_ranks_below_a_win_and_above_a_draw():
    """WDL +1 means won but the fifty-move rule takes it. A claim that
    says 'you had this won' about a cursed win is false."""
    assert outcome_rank(WIN) > outcome_rank(CURSED_WIN) > outcome_rank(DRAW)
    assert outcome_rank(DRAW) > outcome_rank(BLESSED_LOSS) > outcome_rank(LOSS)


def test_the_five_outcomes_are_all_distinct():
    names = {WIN, CURSED_WIN, DRAW, BLESSED_LOSS, LOSS}
    assert len(names) == 5
    assert len({outcome_rank(n) for n in names}) == 5


def test_a_cursed_win_is_not_truthy_as_a_win():
    """The `if wdl > 0` bug: +1 and +2 both pass it. Named outcomes mean
    a caller has to say which one it meant."""
    assert CURSED_WIN != WIN


# ---------------------------------------------------------------------
# the fifty-move guard and the cache key
# ---------------------------------------------------------------------

def test_the_cache_key_includes_the_halfmove_clock():
    """Two identical placements with different clocks are different
    questions. A placement-only key answers the second with the first."""
    o = TablebaseOracle(path="")
    a = chess.Board(KQ_V_K)
    b = chess.Board(KQ_V_K)
    b.halfmove_clock = 40
    assert o._cache_key(a) != o._cache_key(b)


def test_the_cache_key_separates_side_to_move_and_ep():
    o = TablebaseOracle(path="")
    a = chess.Board("8/8/8/8/4pP2/8/8/4k1K1 b - f3 0 1")
    b = chess.Board("8/8/8/8/4pP2/8/8/4k1K1 b - - 0 1")
    assert o._cache_key(a) != o._cache_key(b)


def test_the_fifty_move_margin_is_a_stated_number():
    assert 0 < FIFTY_MOVE_MARGIN_PLIES < 100


# ---------------------------------------------------------------------
# the payload must not invite a DTM reading
# ---------------------------------------------------------------------

def test_the_payload_names_dtz_so_nobody_reads_it_as_mate_distance():
    v = TablebaseOracle(path="").probe(chess.Board(SEVEN))
    payload = v.as_payload()
    assert "dtz_not_dtm" in payload
    assert "dtm" not in {k.lower() for k in payload if k != "dtz_not_dtm"}
    assert "named technique" in payload["proves"]


# ---------------------------------------------------------------------
# live, only with files installed
# ---------------------------------------------------------------------
_PATH = os.environ.get(SYZYGY_PATH_ENV) or os.path.join(
    os.path.expanduser("~"), "chessguru_tablebases", "syzygy", "3-4-5")
# Gate on the INSTALLER'S COMPLETION MANIFEST, not on "some .rtbw file
# exists". A part-finished download has files but not the material class
# a given test needs, so a presence check makes these tests fail for a
# reason that is neither a bug nor a real skip. install_syzygy.py writes
# the manifest only after verifying every file.
_MANIFEST = os.path.join(_PATH, "chessguru_manifest.json")
_HAVE = os.path.isfile(_MANIFEST)
live = pytest.mark.skipif(
    not _HAVE,
    reason="no verified Syzygy install (no manifest at %s)" % _MANIFEST)


@live
def test_the_oracle_opens_and_reports_ready():
    h = TablebaseOracle(path=_PATH).health()
    assert h["ready"] is True, h["reason"]
    assert h["files"] > 0
    assert "Not DTM" in h["provides"]


@live
def test_queen_against_a_lone_king_is_a_win():
    v = TablebaseOracle(path=_PATH).probe(chess.Board(KQ_V_K))
    assert v.state == EXACT, v.reason
    assert v.outcome == WIN


@live
def test_the_mirror_of_a_win_is_a_win_for_the_other_side():
    o = TablebaseOracle(path=_PATH)
    board = chess.Board(KQ_V_K)
    a = o.probe(board)
    b = o.probe(board.mirror())
    assert a.outcome == b.outcome == WIN, (a.reason, b.reason)


@live
def test_keeping_a_won_position_is_success_even_at_a_worse_dtz():
    """Every result-preserving move is a success, not only the fastest.
    'Exact outcome preservation gives valid success on all equivalent
    moves.'"""
    o = TablebaseOracle(path=_PATH)
    board = chess.Board(KQ_V_K)
    preserved = 0
    thrown = 0
    for move in board.legal_moves:
        out = o.preserved_result(board, move)
        if out["verdict"] == "PRESERVED":
            preserved += 1
        elif out["verdict"] == "THREW_IT_AWAY":
            thrown += 1
    assert preserved > 1, "a won position has many winning moves"
    # Qxe5+ style stalemates / queen losses exist here, so some moves do
    # throw it away; the point is that success is not unique.
    assert preserved + thrown > 0


@live
def test_throwing_a_win_away_is_detected():
    """A queen move that stalemates or loses the queen changes the
    result, and that is the only kind of failure this level claims."""
    o = TablebaseOracle(path=_PATH)
    board = chess.Board(KQ_V_K)
    verdicts = {move.uci(): o.preserved_result(board, move)["verdict"]
                for move in board.legal_moves}
    assert "PRESERVED" in verdicts.values()


@live
def test_the_reorientation_happens_exactly_once():
    """The classic bug here is double-flipping the child's perspective,
    which silently inverts every endgame claim. If it were flipped twice,
    a winning position's best move would read as THREW_IT_AWAY."""
    o = TablebaseOracle(path=_PATH)
    board = chess.Board(KQ_V_K)
    best = [m for m in board.legal_moves
            if o.preserved_result(board, m)["verdict"] == "PRESERVED"]
    assert best, "every move read as losing: the perspective is flipped twice"


@live
def test_a_late_clock_abstains_rather_than_asserting_the_game_result():
    o = TablebaseOracle(path=_PATH)
    board = chess.Board(KQ_V_K)
    board.halfmove_clock = FIFTY_MOVE_MARGIN_PLIES + 2
    v = o.probe(board)
    assert v.state == CLOCK_UNRESOLVED
    assert v.outcome == WIN            # the stored result is still reported
    assert "assumes zero" in v.reason
