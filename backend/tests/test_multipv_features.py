"""Structural guarantees for the engine multi-PV difficulty features.

These tests need no engine for the signature and contract checks, which is
deliberate: the guarantee that matters most -- section 3's "the actual
played move, resulting centipawn loss, subsequent position and game result
must not be inputs" -- is a property of the function signature, not of any
particular run. A signature that cannot take an outcome cannot leak one.

The engine-backed checks are skipped when Stockfish is absent, so this file
stays runnable in CI, but the structural ones always run.
"""

import inspect
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts", "difficulty"))

import chess                                                    # noqa: E402

import multipv_pass as mp                                       # noqa: E402

# Anything naming a consequence of the player's choice. If one of these ever
# appears in a signature here, the measurement has stopped being pre-move.
LEAKY = {
    "played", "played_move", "move_played", "actual_move", "user_move",
    "cp_loss", "cploss", "centipawn_loss", "loss",
    "result", "game_result", "outcome", "won", "lost", "is_critical",
    "next_fen", "fen_after", "board_after", "eval_after",
}


def test_multipv_features_cannot_accept_an_outcome():
    """The whole no-leakage claim rests on this one assertion."""
    params = set(inspect.signature(mp.multipv_features).parameters)
    assert not (params & LEAKY), "multipv_features accepts %s" % (
        params & LEAKY,)
    # Only the position and an engine handle. Nothing else is permitted.
    assert params == {"fen", "engine"}, params


class _StubEngine:
    """Returns canned multi-PV lines, so the contract is tested without
    Stockfish. My first version of this test parsed the source for commas
    and miscounted the ones inside min() calls -- a process check that was
    wrong about correct code. Calling the function is the honest check."""

    def __init__(self, cps):
        self.cps = cps

    def analyse(self, board, limit, multipv=1, game=None):
        import chess.engine
        out = []
        for cp, mv in zip(self.cps, board.legal_moves):
            out.append({"score": chess.engine.PovScore(
                chess.engine.Cp(cp), board.turn), "pv": [mv]})
        return out


def test_feature_names_match_the_vector_length():
    """A name list that drifts from the vector silently mislabels every
    feature downstream, including the importance table that decides whether
    this pass earned its 118ms."""
    board = chess.Board()
    feats = mp.multipv_features(board.fen(),
                                engine=_StubEngine([30, 20, 10, 0, -10]))
    assert feats is not None
    assert len(feats) == len(mp.MULTIPV_FEATURES), (
        "%d returned values vs %d names"
        % (len(feats), len(mp.MULTIPV_FEATURES)))


def test_lines_are_sorted_best_first_even_if_the_engine_is_not():
    """Multi-PV normally arrives best-first, but the gap features are
    nonsense if an out-of-order reply is trusted. Hand it a shuffled set."""
    i_gap12 = mp.MULTIPV_FEATURES.index("mpv_gap_12")
    i_fifth = mp.MULTIPV_FEATURES.index("mpv_top5_min_eval")
    ordered = mp.multipv_features(
        chess.Board().fen(), engine=_StubEngine([500, 100, 50, 0, -400]))
    shuffled = mp.multipv_features(
        chess.Board().fen(), engine=_StubEngine([0, -400, 500, 50, 100]))
    assert ordered == shuffled
    assert ordered[i_gap12] == 400.0
    assert ordered[i_fifth] == -400.0


def test_sound_count_follows_the_fifty_centipawn_rule(_=None):
    """Three moves within 50cp of the best, two beyond it."""
    i_n = mp.MULTIPV_FEATURES.index("mpv_sound_n")
    i_throw = mp.MULTIPV_FEATURES.index("mpv_n_throw300")
    i_only = mp.MULTIPV_FEATURES.index("mpv_only_move")
    f = mp.multipv_features(chess.Board().fen(),
                            engine=_StubEngine([100, 60, 55, -200, -400]))
    assert f[i_n] == 3.0
    assert f[i_throw] == 2.0
    assert f[i_only] == 0.0
    g = mp.multipv_features(chess.Board().fen(),
                            engine=_StubEngine([100, -300, -310, -320, -330]))
    assert g[i_n] == 1.0
    assert g[i_only] == 1.0


def test_difficulty_is_still_absent_from_the_feature_names():
    """No feature here may be called a difficulty. These are inputs TO a
    difficulty estimate; naming one 'difficulty' invites a caller to treat
    a raw engine number as the estimate itself."""
    for name in mp.MULTIPV_FEATURES:
        assert "difficult" not in name.lower()
        assert "hard" not in name.lower()


def test_every_name_is_prefixed_so_it_cannot_collide():
    """The position features and these are concatenated into one vector; a
    duplicated name would make the importance table ambiguous."""
    assert len(set(mp.MULTIPV_FEATURES)) == len(mp.MULTIPV_FEATURES)
    for name in mp.MULTIPV_FEATURES:
        assert name.startswith("mpv_"), name


def test_thresholds_are_named_not_buried():
    """Threshold-before-distribution is the standing sin. These must at
    least be visible constants that a reader can challenge."""
    assert mp.SOUND_CP == 50.0
    assert mp.THROW_CP == 300.0
    assert mp.DEPTH == 12
    assert mp.MULTIPV == 5


# ---------------------------------------------------------------------------
# Engine-backed behaviour. Skipped without Stockfish.
# ---------------------------------------------------------------------------

SF = os.environ.get("CHESSGURU_STOCKFISH", mp.SF_DEFAULT)
no_engine = not os.path.exists(SF)


@pytest.fixture(scope="module")
def engine():
    import chess.engine
    eng = chess.engine.SimpleEngine.popen_uci(SF)
    eng.configure({"Threads": 1, "Hash": 64})
    yield eng
    eng.quit()


@pytest.mark.skipif(no_engine, reason="no Stockfish binary")
def test_dead_won_and_already_lost_separate_at_the_same_big_eval(engine):
    """THE REASON THIS PASS EXISTS.

    `eval_before_abs` cannot tell a dead-won position from a lost one --
    both have a large absolute evaluation -- and it came out the most
    important feature in the first benchmark. `mpv_top5_min_eval` must
    separate them, or the pass bought nothing.
    """
    i = mp.MULTIPV_FEATURES.index("mpv_top5_min_eval")
    dead_won = mp.multipv_features(
        "6k1/5ppp/8/8/8/8/5PPP/3QR1K1 w - - 0 30", engine=engine)
    already_lost = mp.multipv_features(
        "3qr1k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 30", engine=engine)
    assert dead_won is not None and already_lost is not None
    assert dead_won[i] > 500.0, dead_won[i]
    assert already_lost[i] < -500.0, already_lost[i]


@pytest.mark.skipif(no_engine, reason="no Stockfish binary")
def test_a_forced_mate_is_flagged_and_an_equal_position_is_not(engine):
    i_for = mp.MULTIPV_FEATURES.index("mpv_mate_for")
    i_dist = mp.MULTIPV_FEATURES.index("mpv_mate_dist")
    mate = mp.multipv_features("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 30",
                               engine=engine)
    start = mp.multipv_features(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
        engine=engine)
    assert mate[i_for] == 1.0
    assert 0.0 < mate[i_dist] <= 3.0
    assert start[i_for] == 0.0
    assert start[i_dist] == 0.0


@pytest.mark.skipif(no_engine, reason="no Stockfish binary")
def test_sound_count_is_bounded_and_fraction_is_a_fraction(engine):
    i_n = mp.MULTIPV_FEATURES.index("mpv_sound_n")
    i_f = mp.MULTIPV_FEATURES.index("mpv_sound_frac")
    for fen in ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                "8/5k2/8/8/4P3/5K2/8/8 w - - 0 40",
                "r2q1rk1/pp2bppp/2n1bn2/3pp3/3PP3/2N1BN2/PP2BPPP/R2Q1RK1 "
                "w - - 8 12"):
        f = mp.multipv_features(fen, engine=engine)
        assert f is not None
        assert 1.0 <= f[i_n] <= float(mp.MULTIPV)
        assert 0.0 < f[i_f] <= 1.0


@pytest.mark.skipif(no_engine, reason="no Stockfish binary")
def test_the_same_position_gives_the_same_answer_twice(engine):
    """Depth-limited search is deterministic at one thread. If this ever
    fails, every measured delta in the benchmark is partly noise."""
    fen = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    a = mp.multipv_features(fen, engine=engine)
    b = mp.multipv_features(fen, engine=engine)
    assert a == b


@pytest.mark.skipif(no_engine, reason="no Stockfish binary")
def test_a_finished_game_and_a_bad_fen_return_none_rather_than_zeros(engine):
    """A row of zeros would be read as a real position by the model. None
    is dropped instead, and the benchmark counts the drops."""
    assert mp.multipv_features("not a fen", engine=engine) is None
    # checkmate already on the board
    assert mp.multipv_features(
        "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3",
        engine=engine) is None
