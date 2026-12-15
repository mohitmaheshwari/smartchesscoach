"""A card names a better move only when the search can tell them apart.

Measured on 14.Be3, the tester's own quiet move, the SAME unchanged position,
multipv=5, three runs at each budget, root moves compared inside ONE search:

    80,000 nodes    top = Rb1, Rb1, Rb1     Be3 outside the top 5 twice
    150,000 nodes   top = Rg3, Be3, Rg3     Be3 +0cp, -8cp, -23cp
    400,000 nodes   top = Rb1, Rg3, Rb1     Be3 -5cp, -16cp, -16cp
    1,000,000       top = Rb1, Rb1, Rb1     Be3 outside the top 5 twice

The engine's own first choice flips at EVERY budget, a million nodes included,
and the top three candidates sit 10-40cp apart. A "better move" inside that
spread is the search disagreeing with itself, not a finding: on that position
the card named Rb1, which a 1,000,000-node multipv search puts 11cp off the top
against Be3's 8cp -- worse than the move the student actually played.

So `MIN_NAMING_GAP_CP` (50, the coordinator's number, 2026-12-14) is the floor,
and the gap is measured in the only honest frame -- both moves as roots of ONE
search. Under it the card names nothing AND grades the move good, because
"Inaccuracy" with no reason beside it is the worst of both.

It floors EVERY band. Measured first non-good cp_loss: 31 at 600-800, 21 at
1000-1200, 11 at 1400-1600, 6 at 1800+. All nine get quieter, not just the
strong ones.
"""
import chess
import pytest

from services import fast_eval_lines, fast_eval_service
from services.fast_eval_service import MIN_NAMING_GAP_CP

# 14.Be3 -- the quiet position above.
QUIET_FEN = "r3kbnr/pppbp1pp/3p4/3P4/1n2PP2/2N5/P1P2K1P/R1BQ2R1 w - - 0 14"
QUIET_PLAYED = "c1e3"   # Be3
QUIET_BEST = "a1b1"     # Rb1, the move the card used to name

# 6.Qg4 -- the queen hangs, ~880cp. A card here must still speak.
BLUNDER_FEN = "rnb2bnr/pppqpkpp/3p4/8/3PP3/2N5/PPP2PPP/R1BQK1NR w KQ - 0 6"
BLUNDER_PLAYED = "d1g4"
BLUNDER_BEST = "f2f4"


class _Score:
    def __init__(self, cp):
        self._cp = cp

    def pov(self, colour):
        return self if colour == chess.WHITE else _Score(-self._cp)

    def white(self):
        return self

    def is_mate(self):
        return False

    def score(self, mate_score=None):
        return self._cp


class _RootAwareEngine:
    """Answers a root_moves search from a per-move score table.

    The real _gap_between asks for multipv=2 with root_moves=[best, played],
    so a fake that ignores root_moves would let a broken gap pass.
    """

    def __init__(self, root_scores, plain_cp=0, fail=False):
        # uci -> centipawns from WHITE's side, which is how python-chess
        # reports a PovScore. _gap_between converts with .pov(board.turn), so
        # this must NOT pre-convert -- doing that once made a Black gap come
        # out as -200 when the production code was right.
        self.root_scores = root_scores
        self.plain_cp = plain_cp
        self.fail = fail
        self.root_calls = []

    def analyse(self, board, limit, multipv=None, root_moves=None, **kwargs):
        # See fast_eval_service._fresh_search: the gap search asks the engine
        # to start from an empty table, so the same position cannot get two
        # different answers depending on who borrowed the engine before.
        assert kwargs.get("game") is not None, "the gap search must ask for a reset"

        if root_moves is None:
            return {"score": _Score(self.plain_cp), "pv": []}
        self.root_calls.append([m.uci() for m in root_moves])
        if self.fail:
            raise RuntimeError("engine said no")
        out = []
        for move in root_moves:
            cp = self.root_scores.get(move.uci())
            if cp is None:
                continue
            out.append({"score": _Score(cp), "pv": [move]})
        return out


# ─── THE GAP ITSELF ───────────────────────────────────────────────


def test_the_gap_is_measured_in_one_search():
    board = chess.Board(QUIET_FEN)
    engine = _RootAwareEngine({QUIET_BEST: 60, QUIET_PLAYED: 49})

    gap = fast_eval_service._gap_between(
        engine, board, QUIET_BEST, QUIET_PLAYED, 150000)

    assert gap == 11
    assert engine.root_calls == [[QUIET_BEST, QUIET_PLAYED]], (
        "the gap must come from ONE search over both moves as roots"
    )


def test_the_gap_is_positive_for_black_too():
    """Black's better move scores LOWER from White's side. Reading the raw
    White score would make every Black gap negative, and the floor would then
    silence nothing at all for Black."""
    board = chess.Board(QUIET_FEN)
    board.push(chess.Move.from_uci(QUIET_PLAYED))  # Black to move
    best, played = "b4c2", "b4a6"
    assert chess.Move.from_uci(best) in board.legal_moves
    assert chess.Move.from_uci(played) in board.legal_moves
    # From White's side, Black doing better is a LOWER number.
    engine = _RootAwareEngine({best: -300, played: -100})

    gap = fast_eval_service._gap_between(engine, board, best, played, 150000)

    assert gap == 200, f"a Black gap came out as {gap}"


def test_an_engine_that_cannot_answer_gives_no_gap():
    """None must never read as 'the gap is small' -- that would silence a real
    blunder."""
    board = chess.Board(QUIET_FEN)
    engine = _RootAwareEngine({}, fail=True)

    assert fast_eval_service._gap_between(
        engine, board, QUIET_BEST, QUIET_PLAYED, 150000) is None


def test_the_same_move_twice_is_a_zero_gap_without_searching():
    board = chess.Board(QUIET_FEN)
    engine = _RootAwareEngine({})

    assert fast_eval_service._gap_between(
        engine, board, QUIET_PLAYED, QUIET_PLAYED, 150000) == 0
    assert engine.root_calls == [], "a move against itself needs no search"


def test_an_illegal_move_gives_no_gap():
    board = chess.Board(QUIET_FEN)
    engine = _RootAwareEngine({})

    assert fast_eval_service._gap_between(
        engine, board, "a8a1", QUIET_PLAYED, 150000) is None


# ─── WHAT THE CARD DOES WITH IT ───────────────────────────────────


def _result(gap, cp_before=1.00, cp_after=0.70, rating=1200, deep=True):
    return fast_eval_service._build_result(
        cp_before, cp_after, "Rb1", chess.WHITE, 10, 150000, 400.0,
        played_is_best=False, user_rating=rating,
        deep_pass_ran=deep, gap_cp=gap,
    )


def test_a_gap_under_the_floor_names_nothing():
    out = _result(MIN_NAMING_GAP_CP - 1)
    assert out["best_move"] == ""


def test_a_gap_under_the_floor_also_drops_the_grade():
    """One quantity, one answer. 'Inaccuracy' with no reason beside it is the
    worst of both."""
    out = _result(MIN_NAMING_GAP_CP - 1)
    assert out["move_quality"] == "good"
    assert out["cp_loss"] == MIN_NAMING_GAP_CP - 1


def test_a_gap_at_the_floor_still_speaks():
    out = _result(MIN_NAMING_GAP_CP)
    assert out["best_move"] == "Rb1"
    assert out["move_quality"] != "good"


def test_no_gap_measured_changes_nothing():
    """gap_cp None means the engine could not answer. 'Nobody knows' must not
    become 'it was fine' -- that is the whole point of _timeout_result."""
    with_none = _result(None)
    assert with_none["best_move"] == "Rb1"
    assert with_none["move_quality"] != "good"


def test_the_gap_never_makes_a_card_louder():
    """A move already graded good must not be talked up by a wide gap."""
    quiet = fast_eval_service._build_result(
        1.00, 1.00, "Rb1", chess.WHITE, 10, 150000, 400.0,
        played_is_best=False, user_rating=1200,
        deep_pass_ran=True, gap_cp=900,
    )
    assert quiet["move_quality"] == "good"
    assert quiet["best_move"] == ""


def test_a_card_that_was_never_evaluated_is_not_regraded_by_the_gap():
    unknown = fast_eval_service._build_result(
        0.0, 0.0, "", chess.WHITE, 0, 0, 999.0,
        played_is_best=False, user_rating=1200,
        deep_pass_ran=False, gap_cp=5,
    )
    assert unknown["move_quality"] == fast_eval_service.UNKNOWN_QUALITY


def test_the_gap_is_reported_so_a_quiet_card_can_be_explained():
    assert _result(12)["gap_cp"] == 12
    assert _result(None)["gap_cp"] is None


# ─── THE FLOOR APPLIES TO EVERY BAND ──────────────────────────────


@pytest.mark.parametrize("rating", [600, 800, 1000, 1200, 1400, 1600, 1800, 2200])
def test_every_band_goes_quiet_under_the_floor(rating):
    """Measured first non-good cp_loss per band: 31 at 600-800, 21 at
    1000-1200, 11 at 1400-1600, 6 at 1800+. All of them are under 50, so the
    floor moves every band -- not only the strong ones."""
    from services.realtime_coaching_feedback import quality_for_loss

    cut = next(cp for cp in range(400)
               if quality_for_loss(cp, rating) not in ("good", "excellent"))
    assert cut < MIN_NAMING_GAP_CP, (
        f"band {rating} first speaks at {cut}cp, which the floor would not move"
    )

    out = _result(cut, rating=rating)
    assert out["move_quality"] == "good"
    assert out["best_move"] == ""


# ─── BOTH EVALUATORS, AND THE WHOLE CALL ──────────────────────────


def test_both_evaluators_ask_for_the_gap():
    import inspect

    for module in (fast_eval_service, fast_eval_lines):
        source = inspect.getsource(module.fast_eval)
        assert "_gap_between(" in source, (
            f"{module.__name__} never measures the gap, so its cards can still "
            "name a move the search cannot tell from the played one"
        )
        assert "gap_cp=gap_cp" in source


def test_the_quiet_position_goes_quiet_end_to_end(monkeypatch):
    """14.Be3 must be quiet. The numbers are the measured ones: Rb1 11cp better
    than Be3 inside one search at 1,000,000 nodes."""
    engine = _RootAwareEngine({QUIET_BEST: 60, QUIET_PLAYED: 49}, plain_cp=60)

    def _search_before(_engine, board, nodes):
        return 0.60, QUIET_BEST, "Rb1"

    monkeypatch.setattr(fast_eval_service, "_get_engine", lambda: engine)
    monkeypatch.setattr(fast_eval_service, "_search_before", _search_before)
    monkeypatch.setattr(
        fast_eval_service, "_quick_eval", lambda _e, _b, _n: 0.30)

    out = fast_eval_service.fast_eval(QUIET_FEN, QUIET_PLAYED, user_rating=1200)

    assert out["gap_cp"] == 11
    assert out["best_move"] == "", "the card named a near-tie as an improvement"
    assert out["move_quality"] == "good"


def test_the_hung_queen_still_speaks_end_to_end(monkeypatch):
    """The gap must not silence a real blunder. 6.Qg4 hangs the queen."""
    engine = _RootAwareEngine(
        {BLUNDER_BEST: 100, BLUNDER_PLAYED: -780}, plain_cp=-780)

    def _search_before(_engine, board, nodes):
        return 1.00, BLUNDER_BEST, "f4"

    monkeypatch.setattr(fast_eval_service, "_get_engine", lambda: engine)
    monkeypatch.setattr(fast_eval_service, "_search_before", _search_before)
    monkeypatch.setattr(
        fast_eval_service, "_quick_eval", lambda _e, _b, _n: -7.80)

    out = fast_eval_service.fast_eval(
        BLUNDER_FEN, BLUNDER_PLAYED, user_rating=1200)

    assert out["gap_cp"] == 880
    assert out["best_move"] == "f4"
    assert out["move_quality"] == "blunder"
