"""The card's "Best:" line is the engine's own first choice, from the search
that produced the grade -- and a move that IS the first choice gets no line.

The tester's R81-84 retest (report_2026-12-14, game 039ca9bb) found three
false statements on Play with Coach 2 cards:

  * 3.e4 is Stockfish's top move; the card said "Best: c4".
  * 9.Qb3 is the top move; the card badged it "Inaccuracy".
  * 20.Qb5+ scores -6.60; the card said "Best: Qc4", which scores -7.20 --
    the card named a move its own numbers score WORSE.

One cause for all three: the score and the best move came from different
searches. Pass B deepened the after-score and re-searched the best move but
left the before-score at Pass A depth, so the loss compared a shallow before
with a deep after, and the move the card called better came from a search the
numbers never saw.

Run:
    python -m pytest tests/test_the_best_move_is_the_engines_top_move.py -q
"""
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import fast_eval_lines  # noqa: E402
from services import fast_eval_service  # noqa: E402
from services.fast_eval_service import (  # noqa: E402
    UNKNOWN_QUALITY,
    _build_result,
    detect_signals_fast,
)

START = "rnbqkbnr/pppppppp/8/8/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq - 1 3"


# ─── A FAKE ENGINE ────────────────────────────────────────────────
#
# Scores and lines are scripted per FEN so a test can say "the deep search
# disagrees with the shallow one" without running Stockfish.


class _PovScore:
    """What ``score.pov(colour)`` hands back: centipawns for that side."""

    def __init__(self, cp):
        self._cp = cp

    def is_mate(self):
        return False

    def score(self, mate_score=None):
        return self._cp


class _Score:
    def __init__(self, pawns):
        self._pawns = pawns

    def white(self):
        return self

    def is_mate(self):
        return False

    def score(self):
        return int(round(self._pawns * 100))

    def pov(self, colour):
        cp = int(round(self._pawns * 100))
        return _PovScore(cp if colour == chess.WHITE else -cp)


class _FakeEngine:
    """Answers from a script keyed by (board FEN, nodes).

    A multipv search with root_moves is the gap search (_gap_between): it asks
    one search to score two named moves so the card can tell whether the move
    it wants to name is really better. The fake answers it by putting
    ``gap_cp`` between the two roots, from the MOVER's side, so by default the
    named move clearly beats the played one and the card keeps its name. A
    test that cares about the gap passes its own ``gap_cp``.
    """

    def __init__(self, script, gap_cp=300):
        self.script = script
        self.gap_cp = gap_cp
        # `calls` holds the SCORING searches, the ones whose number reaches the
        # card. The gap search is a third search of the same position for a
        # different question, so it is counted apart -- otherwise every test
        # that checks "the before-position was searched once" reads the gap
        # search as a double payment.
        self.calls = []
        self.gap_calls = []

    def _scripted(self, board, nodes):
        key = (board.fen(), nodes)
        if key not in self.script:
            key = board.fen()
        return self.script[key]

    def analyse(self, board, limit, **kwargs):
        # SimpleEngine.analyse takes `game`, and every search behind a card now
        # passes a fresh one so the engine starts from an empty table (see
        # fast_eval_service._fresh_search). A double that refuses the kwarg
        # raises, the caller swallows it, and the card goes silent -- which
        # looked like a scoring bug until the signature was read.
        assert kwargs.get("game") is not None, "the search must ask for a reset"

        nodes = limit.nodes
        pawns, pv_san = self._scripted(board, nodes)

        roots = kwargs.get("root_moves")
        if kwargs.get("multipv") and roots:
            # One info per root, best first, gap_cp apart from the mover's side.
            self.gap_calls.append((board.fen(), nodes))
            sign = 1 if board.turn == chess.WHITE else -1
            out = []
            for i, move in enumerate(roots):
                cp = pawns * 100 - sign * i * self.gap_cp
                out.append({"score": _Score(cp / 100.0), "pv": [move]})
            return out

        self.calls.append((board.fen(), nodes))
        probe, pv = board.copy(stack=False), []
        for san in pv_san:
            move = probe.parse_san(san)
            pv.append(move)
            probe.push(move)
        return {"score": _Score(pawns), "pv": pv}


@pytest.fixture
def engine_script(monkeypatch):
    """Install a scripted engine into both fast-eval modules."""

    def install(script):
        engine = _FakeEngine(script)
        monkeypatch.setattr(fast_eval_service, "_get_engine", lambda: engine)
        monkeypatch.setattr(fast_eval_lines, "_get_engine", lambda: engine)
        return engine

    return install


def _after(fen, uci):
    board = chess.Board(fen)
    board.push(chess.Move.from_uci(uci))
    return board.fen()


# ─── _build_result: THE MOVE THAT IS THE TOP MOVE ─────────────────


def test_the_top_move_gets_no_best_line():
    result = _build_result(
        1.45, 1.45, "e4", chess.WHITE, 10, 150000, 900.0,
        played_is_best=True,
    )
    assert result["best_move"] == ""
    assert result["played_is_best"] is True


def test_a_move_that_is_not_the_top_move_still_names_it():
    result = _build_result(
        -2.33, -2.60, "Bd3", chess.WHITE, 10, 150000, 900.0,
        played_is_best=False, deep_pass_ran=True,
    )
    assert result["best_move"] == "Bd3"
    assert result["played_is_best"] is False


def test_only_the_deeper_pass_may_name_a_better_move():
    """PASS A's own first choice flips between runs of the same position.

    Measured on the four moves the tester reported (game 90c6f085,
    report_2026-12-14, "Retest after releases 96-98"), 8 runs of each
    unchanged position at 80,000 nodes: Nc3/Nf3 on move 3, f4/Nf3 on move 6,
    Be3/Rb1/Rg3 on move 14. The card printed that flip as "Best:" -- naming
    Nf3 over 3.Nc3, which a depth-22 search scores level with it (+141
    each), and e5 over 14.Be3, which that search scores WORSE than the move
    played (+624 against +636).

    So a better move is a claim only the deeper pass is allowed to make. When
    the budget went before it could run, the card says nothing.
    """
    args = (-2.33, -2.60, "Bd3", chess.WHITE, 10, 150000, 900.0)
    shallow_only = _build_result(*args, played_is_best=False)
    deepened = _build_result(*args, played_is_best=False, deep_pass_ran=True)

    assert shallow_only["best_move"] == ""
    assert deepened["best_move"] == "Bd3"
    # The grade and the cost are unchanged -- only the naming is withheld.
    assert shallow_only["move_quality"] == deepened["move_quality"]
    assert shallow_only["cp_loss"] == deepened["cp_loss"]
    # And the engine's own choice is still on the record for the critique.
    assert shallow_only["engine_top_move"] == "Bd3"


def test_withholding_the_name_is_not_withholding_the_blunder():
    """A 300cp move is still graded a blunder with nothing named."""
    result = _build_result(
        1.00, -2.50, "Qd2", chess.WHITE, 10, 80000, 400.0,
        played_is_best=False, user_rating=1200,
    )
    assert result["move_quality"] == "blunder"
    assert result["cp_loss"] == 350
    assert result["best_move"] == ""


def test_the_top_move_cannot_cost_the_student_anything():
    """9.Qb3 was the engine's own first choice and was badged "Inaccuracy".

    Two searches of two positions disagree by a few centipawns; that noise is
    all the "loss" was.
    """
    result = _build_result(
        -3.01, -3.19, "Qb3", chess.WHITE, 10, 150000, 900.0,
        played_is_best=True,
    )
    assert result["cp_loss"] == 0
    assert result["move_quality"] == "good"
    assert result["eval_after"] == result["eval_before"]


def test_the_top_move_rule_holds_for_black_too():
    result = _build_result(
        -1.0, -1.0, "e5", chess.BLACK, 10, 150000, 900.0,
        played_is_best=True,
    )
    assert result["cp_loss"] == 0
    assert result["move_quality"] == "good"


# ─── _build_result: ONE GRADER, AND IT KNOWS THE STUDENT ──────────


def test_the_grade_reads_the_students_band():
    """The same loss is not the same word at every rating.

    fast_eval used to carry a fixed 300/120/60 ladder of its own -- a THIRD
    grader beside quality_for_change and the end screen, and one that graded
    an 800 and an 1900 alike.
    """
    args = (0.0, -1.2, "Nf3", chess.WHITE, 10, 150000, 900.0)
    beginner = _build_result(*args, user_rating=800)
    strong = _build_result(*args, user_rating=1900)
    assert beginner["cp_loss"] == 120
    assert strong["cp_loss"] == 120
    assert beginner["move_quality"] == "inaccuracy"
    assert strong["move_quality"] == "blunder"


def test_the_grade_is_the_one_every_other_surface_reads():
    from services.realtime_coaching_feedback import quality_for_loss

    for rating in (800, 1200, 1600, 1900):
        for pawns in (0.0, 0.4, 0.8, 1.5, 3.0):
            result = _build_result(
                0.0, -pawns, "Nf3", chess.WHITE, 10, 150000, 900.0,
                user_rating=rating,
            )
            assert result["move_quality"] == quality_for_loss(
                result["cp_loss"], rating)


def test_this_file_is_not_a_second_ladder():
    """No private cp_loss -> word table may come back into fast_eval."""
    assert not hasattr(fast_eval_service, "_classify_quality")
    source = open(fast_eval_service.__file__, encoding="utf-8").read()
    for number in ("300", "120", "60"):
        assert f"cp_loss >= {number}" not in source


def test_a_search_that_did_not_happen_is_still_unknown():
    result = _build_result(0.0, 0.0, "", chess.WHITE, 0, 0, 999.0)
    assert result["move_quality"] == UNKNOWN_QUALITY
    assert result["played_is_best"] is False


def test_the_timeout_answer_carries_the_flag():
    assert fast_eval_service._timeout_result(0.5)["played_is_best"] is False


# ─── fast_eval: THE SCORE AND THE MOVE COME FROM ONE SEARCH ───────


def test_the_legacy_path_recognises_its_own_top_move(engine_script):
    engine_script({
        START: (1.45, ["e4", "e5"]),
        _after(START, "e2e4"): (1.45, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4")
    assert result["played_is_best"] is True
    assert result["best_move"] == ""
    assert result["cp_loss"] == 0


def test_the_legacy_path_still_names_a_better_move(engine_script):
    engine_script({
        START: (1.45, ["c4", "e5"]),
        _after(START, "e2e4"): (0.10, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4")
    assert result["played_is_best"] is False
    assert result["best_move"] == "c4"
    assert result["cp_loss"] == 135


def test_the_cached_score_never_splits_the_pair(engine_script):
    """A cached eval_before beside a separately searched best move is how the
    card came to name a move its own numbers score worse. The cache is now
    only a fallback for a search that failed."""
    engine = engine_script({
        START: (1.45, ["e4", "e5"]),
        _after(START, "e2e4"): (1.45, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4", cached_eval_before=-4.0)
    assert result["eval_before"] == 1.45
    assert result["played_is_best"] is True
    # and it is not paid for twice: one search of the position before.
    before_searches = [c for c in engine.calls if c[0] == START]
    assert len(before_searches) == 1


def test_pass_b_deepens_the_before_score_too(engine_script):
    """Pass B used to deepen only the after-score. The loss then compared a
    shallow before with a deep after -- the tester's 20.Qb5+."""
    engine_script({
        (START, fast_eval_service.PASS_A_NODES): (1.45, ["c4"]),
        (START, fast_eval_service.PASS_B_NODES): (0.20, ["d5"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_A_NODES): (0.10, ["e5"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_B_NODES): (0.15, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4")
    assert result["eval_before"] == 0.2, "the deep before-score is the one kept"
    assert result["engine_top_move"] == "d5", "and the deep search names the move"
    assert result["cp_loss"] == 5
    # 5 centipawns is nothing at this rating, so the student is shown no
    # better move -- but the deep search's choice is still on the record.
    assert result["best_move"] == ""


# ─── PASS B RUNS WHENEVER A BETTER MOVE IS ABOUT TO BE NAMED ──────
#
# It used to run only when PASS A already reported 80cp or more. All four
# moves the tester reported on game 90c6f085 lost less than that, so all
# four were graded, and had a better move named, by PASS A alone -- and
# PASS A's first choice is not steady enough to name one.


def test_a_move_about_to_be_named_is_looked_at_again(engine_script):
    """PASS A says 35cp -- an inaccuracy at 1200, so it was about to put a
    better move in front of the student. That used to be the end of it: PASS B
    ran only from 80cp up.

    This is 6.f4. PASS A preferred Nf3; a 1,000,000-node search preferred f4
    in 8 runs out of 8.
    """
    engine = engine_script({
        (START, fast_eval_service.PASS_A_NODES): (1.45, ["c4"]),
        (START, fast_eval_service.PASS_B_NODES): (1.45, ["e4"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_A_NODES): (1.10, ["e5"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_B_NODES): (1.45, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4")

    assert [c for c in engine.calls
            if c[1] == fast_eval_service.PASS_B_NODES], \
        "the deeper pass must run before a better move is named"
    # And it changed the answer: e4 IS the deeper search's first choice, so
    # the student is told nothing at all.
    assert result["played_is_best"] is True
    assert result["cp_loss"] == 0
    assert result["best_move"] == ""


def test_a_cheap_off_top_move_is_not_paid_for(engine_script):
    """The second search is bought only where a claim would be made.

    A 1200 does not play the engine's first choice most of the time, so
    deepening on "not the top move" alone would buy a 150,000-node search on
    most moves of most games. A loss under the student's own band is one the
    card says nothing about, so there is nothing there to verify.
    """
    engine = engine_script({
        (START, fast_eval_service.PASS_A_NODES): (1.45, ["c4"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_A_NODES): (1.40, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4", user_rating=1200)

    assert result["cp_loss"] == 5
    assert result["move_quality"] == "good"
    assert result["best_move"] == "", "a good move is told about nothing"
    assert not [c for c in engine.calls
                if c[1] == fast_eval_service.PASS_B_NODES], \
        "nothing was going to be said, so nothing was searched twice"


def test_the_deeper_pass_decides_the_grade_and_the_name_together(engine_script):
    """One answer, not two.

    PASS A calls it 35cp -- an inaccuracy at 1200. PASS B, looking harder,
    makes it 8cp, and the student did NOT play the top move even then. The
    card must not read "Inaccuracy" with no better move beside it: the loss
    PASS B measured is the loss the grade is worked out from, so the grade
    becomes good and the name goes with it. A badge the words contradict is
    the tester's 14.Be3 ("Inaccuracy" above "Be3 is totally fine, so do not
    worry", report_2026-12-14) from the other direction.
    """
    engine_script({
        (START, fast_eval_service.PASS_A_NODES): (1.45, ["c4"]),
        (START, fast_eval_service.PASS_B_NODES): (1.45, ["c4"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_A_NODES): (1.10, ["e5"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_B_NODES): (1.37, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4", user_rating=1200)

    # 7, not 8: 1.45 - 1.37 in floats is 0.0799..., and the loss truncates.
    assert result["cp_loss"] == 7, "the deeper pass's loss, not PASS A's 35"
    assert result["move_quality"] == "good", "and the grade follows that loss"
    assert result["best_move"] == ""
    # The move still is not the engine's choice, and that is still on record
    # -- it is just not something the student is told about.
    assert result["played_is_best"] is False
    assert result["engine_top_move"] == "c4"


def test_pwc2_also_moves_the_grade_and_the_name_together(engine_script):
    engine_script({
        (START, fast_eval_lines.PASS_A_NODES): (1.45, ["c4", "e5"]),
        (START, fast_eval_lines.PASS_B_NODES): (1.45, ["c4", "e5"]),
        (_after(START, "e2e4"), fast_eval_lines.PASS_A_NODES): (1.10, ["e5"]),
        (_after(START, "e2e4"), fast_eval_lines.PASS_B_NODES): (1.37, ["e5"]),
    })
    result = fast_eval_lines.fast_eval(START, "e2e4", user_rating=1200)

    assert result["cp_loss"] == 7
    assert result["move_quality"] == "good"
    assert result["best_move"] == ""
    assert result["line_best"] == [], "no line either, for the same reason"


def test_a_named_move_always_means_the_move_cost_something(engine_script):
    """The direction that must hold everywhere: if a move is named, the grade
    beside it is worse than good, at every band and whichever pass answered.

    The converse does NOT hold, deliberately. A move can be graded worse than
    good with nothing named -- see
    test_a_timeout_keeps_the_grade_but_withholds_the_name. The two halves are
    not equally trustworthy: measured over 8 runs of an unchanged position at
    80,000 nodes, the SIZE of the loss held still (3.Nc3 came back 0cp in 8
    runs out of 8) while the IDENTITY of the best move flipped between three
    different moves. So a grade may rest on PASS A; a name may not.
    """
    scripts = {
        "deep says cheap": (1.10, 1.37),
        "deep says dear": (1.10, 0.60),
        "shallow already cheap": (1.42, 1.42),
    }
    for label, (shallow_after, deep_after) in scripts.items():
        for rating in (800, 1200, 1600, 1900):
            engine_script({
                (START, fast_eval_service.PASS_A_NODES): (1.45, ["c4"]),
                (START, fast_eval_service.PASS_B_NODES): (1.45, ["c4"]),
                (_after(START, "e2e4"), fast_eval_service.PASS_A_NODES):
                    (shallow_after, ["e5"]),
                (_after(START, "e2e4"), fast_eval_service.PASS_B_NODES):
                    (deep_after, ["e5"]),
            })
            r = fast_eval_service.fast_eval(START, "e2e4", user_rating=rating)
            if r["best_move"]:
                assert r["move_quality"] not in ("excellent", "good", "unknown"), (
                    f"{label} at {rating}: named {r['best_move']!r} over a "
                    f"move graded {r['move_quality']}"
                )


def test_a_timeout_keeps_the_grade_but_withholds_the_name(monkeypatch):
    """What "a timeout means silence" means, exactly.

    The budget went before the deeper pass could run. The loss PASS A measured
    still stands -- a 350cp drop is a blunder whoever measured it -- but the
    move PASS A would have named does not, because that is the half that
    moves between runs. The card shows the grade and names nothing.
    """
    result = _build_result(
        1.00, -2.50, "Qd2", chess.WHITE, 8, fast_eval_service.PASS_A_NODES,
        1501.0, played_is_best=False, user_rating=1200, deep_pass_ran=False,
    )
    assert result["cp_loss"] == 350
    assert result["move_quality"] == "blunder", "the grade is not withheld"
    assert result["best_move"] == "", "the name is"
    assert result["engine_top_move"] == "Qd2", "and is still on the record"


def test_the_band_that_buys_the_search_is_the_students_own(engine_script):
    """5cp is nothing to an 800 and something to a 1900, and the decision to
    look again follows the same grader the card is graded by."""
    script = {
        (START, fast_eval_service.PASS_A_NODES): (1.45, ["c4"]),
        (START, fast_eval_service.PASS_B_NODES): (1.45, ["c4"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_A_NODES): (1.37, ["e5"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_B_NODES): (1.37, ["e5"]),
    }
    beginner_engine = engine_script(script)
    fast_eval_service.fast_eval(START, "e2e4", user_rating=800)
    beginner_deep = [c for c in beginner_engine.calls
                     if c[1] == fast_eval_service.PASS_B_NODES]

    strong_engine = engine_script(script)
    fast_eval_service.fast_eval(START, "e2e4", user_rating=1900)
    strong_deep = [c for c in strong_engine.calls
                   if c[1] == fast_eval_service.PASS_B_NODES]

    assert not beginner_deep, "8cp is nothing at 800 -- nothing to check"
    assert strong_deep, "8cp clears 1900's band, so the claim gets checked"


def test_the_top_move_is_not_searched_twice(engine_script):
    """When PASS A's own choice IS the move played, nothing is named and
    nothing more is searched. The extra pass is paid for only where a claim
    would otherwise be made."""
    engine = engine_script({
        START: (1.45, ["e4", "e5"]),
        _after(START, "e2e4"): (1.45, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4")
    assert result["best_move"] == ""
    assert not [c for c in engine.calls
                if c[1] == fast_eval_service.PASS_B_NODES]


def test_the_deeper_pass_can_confirm_the_move_really_was_worse(engine_script):
    """14.Be3: PASS A flipped between Be3 and Rb1, and a 1,000,000-node
    search called Rb1 best in 8 runs out of 8, by about 0.68 pawns. When the
    deeper pass agrees the move cost something, the card speaks."""
    engine = engine_script({
        (START, fast_eval_service.PASS_A_NODES): (1.45, ["c4"]),
        (START, fast_eval_service.PASS_B_NODES): (1.45, ["c4"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_A_NODES): (1.10, ["e5"]),
        (_after(START, "e2e4"), fast_eval_service.PASS_B_NODES): (0.77, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4")
    assert result["cp_loss"] == 68
    # "Inaccuracy" is what the tester's card said on Be3, and at 1200 that is
    # the right word for 68cp. The badge was never the problem; the move it
    # named beside the badge was.
    assert result["move_quality"] == "inaccuracy"
    assert result["best_move"] == "c4", "the deeper pass named it, so it is said"
    assert engine.calls[-1][1] == fast_eval_service.PASS_B_NODES


def test_the_reported_node_count_is_the_pass_that_actually_ran(engine_script):
    """A card that says 150,000 nodes over a PASS A answer is a card lying
    about its own evidence."""
    engine_script({
        START: (1.45, ["e4", "e5"]),
        _after(START, "e2e4"): (1.45, ["e5"]),
    })
    shallow = fast_eval_service.fast_eval(START, "e2e4")
    assert shallow["nodes"] == fast_eval_service.PASS_A_NODES

    engine_script({
        START: (1.45, ["c4"]),
        _after(START, "e2e4"): (0.10, ["e5"]),
    })
    deep = fast_eval_service.fast_eval(START, "e2e4")
    assert deep["nodes"] == fast_eval_service.PASS_B_NODES


def test_pwc2_looks_again_too(engine_script):
    engine = engine_script({
        (START, fast_eval_lines.PASS_A_NODES): (1.45, ["c4", "e5"]),
        (START, fast_eval_lines.PASS_B_NODES): (1.45, ["e4", "e5"]),
        (_after(START, "e2e4"), fast_eval_lines.PASS_A_NODES): (1.10, ["e5"]),
        (_after(START, "e2e4"), fast_eval_lines.PASS_B_NODES): (1.45, ["e5"]),
    })
    result = fast_eval_lines.fast_eval(START, "e2e4")
    assert [c for c in engine.calls if c[1] == fast_eval_lines.PASS_B_NODES]
    assert result["played_is_best"] is True
    assert result["best_move"] == ""
    assert result["line_best"] == []


def test_both_evaluators_gate_on_the_same_thing():
    """One rule, not two. The shared builder owns it and both callers pass
    the flag."""
    import inspect

    builder = inspect.getsource(fast_eval_service._build_result)
    assert "deep_pass_ran" in builder

    for module in (fast_eval_service, fast_eval_lines):
        source = inspect.getsource(module.fast_eval)
        assert "best_move_uci != uci_move" in source, module.__name__
        assert "deep_pass_ran=deep_pass_ran" in source, module.__name__


# ─── fast_eval_lines: THE SAME, FOR PLAY WITH COACH 2 ─────────────


def test_pwc2_recognises_its_own_top_move(engine_script):
    engine_script({
        START: (1.45, ["e4", "e5", "Nc3"]),
        _after(START, "e2e4"): (1.45, ["e5", "Nc3"]),
    })
    result = fast_eval_lines.fast_eval(START, "e2e4")
    assert result["played_is_best"] is True
    assert result["best_move"] == ""
    assert result["line_best"] == [], "no line either: there is nothing better"
    assert result["cp_loss"] == 0
    assert result["move_quality"] == "good"


def test_pwc2_still_names_a_better_move_and_its_line(engine_script):
    engine_script({
        START: (1.45, ["c4", "e5", "Nc3"]),
        _after(START, "e2e4"): (0.10, ["e5", "Nc3"]),
    })
    result = fast_eval_lines.fast_eval(START, "e2e4")
    assert result["best_move"] == "c4"
    assert result["line_best"][0] == "c4"
    assert result["played_is_best"] is False


def test_pwc2_pass_b_takes_score_line_and_move_from_one_search(engine_script):
    engine = engine_script({
        (START, fast_eval_lines.PASS_A_NODES): (1.45, ["c4", "e5"]),
        (START, fast_eval_lines.PASS_B_NODES): (0.20, ["d5", "Nc6"]),
        (_after(START, "e2e4"), fast_eval_lines.PASS_A_NODES): (0.10, ["e5"]),
        (_after(START, "e2e4"), fast_eval_lines.PASS_B_NODES): (0.15, ["e5"]),
    })
    result = fast_eval_lines.fast_eval(START, "e2e4")
    assert result["eval_before"] == 0.2
    assert result["engine_top_move"] == "d5"
    assert result["best_move"] == "", "5 centipawns is nothing to show"
    assert result["line_best"] == []
    # The deep before-search happened exactly once, not once for the score and
    # once for the move.
    deep_before = [c for c in engine.calls
                   if c == (START, fast_eval_lines.PASS_B_NODES)]
    assert len(deep_before) == 1
    # The gap search is the third one, and it also searches the position
    # before -- one search, both roots, so the two numbers can be subtracted.
    assert engine.gap_calls == [(START, fast_eval_lines.PASS_B_NODES)]


def test_pwc2_pass_b_can_discover_the_move_was_best_after_all(engine_script):
    """The shallow search preferred something else; the deep one agrees with
    the student. The card must then drop its "Best:" line."""
    engine_script({
        (START, fast_eval_lines.PASS_A_NODES): (1.45, ["c4"]),
        (START, fast_eval_lines.PASS_B_NODES): (0.10, ["e4"]),
        (_after(START, "e2e4"), fast_eval_lines.PASS_A_NODES): (0.10, ["e5"]),
        (_after(START, "e2e4"), fast_eval_lines.PASS_B_NODES): (0.08, ["e5"]),
    })
    result = fast_eval_lines.fast_eval(START, "e2e4")
    assert result["played_is_best"] is True
    assert result["best_move"] == ""
    assert result["line_best"] == []
    assert result["cp_loss"] == 0


def test_pwc2_keeps_the_played_line_whatever_happens(engine_script):
    engine_script({
        START: (1.45, ["e4", "e5"]),
        _after(START, "e2e4"): (1.45, ["e5", "Nc3"]),
    })
    result = fast_eval_lines.fast_eval(START, "e2e4")
    assert result["line_played"] == ["e5", "Nc3"]


def test_pwc2_grades_by_the_students_band(engine_script):
    engine_script({
        START: (0.0, ["c4"]),
        _after(START, "e2e4"): (-1.2, ["e5"]),
    })
    beginner = fast_eval_lines.fast_eval(START, "e2e4", None, 800)
    engine_script({
        START: (0.0, ["c4"]),
        _after(START, "e2e4"): (-1.2, ["e5"]),
    })
    strong = fast_eval_lines.fast_eval(START, "e2e4", None, 1900)
    assert beginner["move_quality"] == "inaccuracy"
    assert strong["move_quality"] == "blunder"


# ─── THE COMPARISON IS UCI, NEVER THE STUDENT'S OWN NOTATION ──────


def test_the_match_is_on_uci_not_san():
    """SAN disambiguation differs between python-chess and the browser's
    chess.js. The string the student reads is never what we compare."""
    source = open(fast_eval_lines.__file__, encoding="utf-8").read()
    assert "best_move_uci == uci_move" in source
    service = open(fast_eval_service.__file__, encoding="utf-8").read()
    assert "best_move_uci == uci_move" in service


# ─── THE PRAISE SIGNAL SURVIVES THE BLANK ─────────────────────────


def test_a_best_move_is_still_called_strong():
    """is_strong_move used to compare SAN strings against best_move. Blanking
    best_move exactly when the student played the top move would have silenced
    every piece of praise in the game."""
    board_before = chess.Board(START)
    board_after = board_before.copy()
    board_after.push(chess.Move.from_uci("e2e4"))
    signals = detect_signals_fast(
        board_before, board_after, chess.WHITE,
        {"cp_loss": 0, "move_quality": "good", "best_move": "",
         "played_is_best": True, "eval_before": 1.45, "eval_after": 1.45},
    )
    assert signals["is_strong_move"] is True


def test_a_merely_fine_move_is_not_called_strong():
    board_before = chess.Board(START)
    board_after = board_before.copy()
    board_after.push(chess.Move.from_uci("e2e4"))
    signals = detect_signals_fast(
        board_before, board_after, chess.WHITE,
        {"cp_loss": 20, "move_quality": "good", "best_move": "c4",
         "played_is_best": False, "eval_before": 1.45, "eval_after": 1.25},
    )
    assert signals["is_strong_move"] is False


def test_an_unevaluated_move_is_never_called_strong():
    board_before = chess.Board(START)
    board_after = board_before.copy()
    board_after.push(chess.Move.from_uci("e2e4"))
    signals = detect_signals_fast(
        board_before, board_after, chess.WHITE,
        fast_eval_service._timeout_result(1.45),
    )
    assert signals["is_strong_move"] is False


# ─── A BETTER MOVE ONLY WHEN THE MOVE COST SOMETHING ──────────────


def test_a_costless_move_is_not_told_about_a_better_one(engine_script):
    """On the tester's 10.Nxc3 the card said "Best: a3" over a move that lost
    nothing: at that depth the engine preferred another move by a couple of
    centipawns. Naming it tells the student their good move was not good."""
    engine_script({
        START: (1.45, ["c4"]),
        _after(START, "e2e4"): (1.44, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4")
    assert result["move_quality"] == "good"
    assert result["best_move"] == "", "nothing to show the student"
    assert result["engine_top_move"] == "c4", "the engine's choice is still known"


def test_a_move_that_did_cost_something_still_names_the_better_one(engine_script):
    engine_script({
        START: (1.45, ["c4"]),
        _after(START, "e2e4"): (0.10, ["e5"]),
    })
    result = fast_eval_service.fast_eval(START, "e2e4")
    assert result["move_quality"] != "good"
    assert result["best_move"] == "c4"
    assert result["engine_top_move"] == "c4"


def test_what_counts_as_costing_something_is_the_students_own_band(engine_script):
    """25 centipawns is nothing to an 800 and an inaccuracy to an 1900."""
    for rating, shown in ((800, ""), (1900, "c4")):
        engine_script({
            START: (1.45, ["c4"]),
            _after(START, "e2e4"): (1.20, ["e5"]),
        })
        result = fast_eval_service.fast_eval(START, "e2e4", None, rating)
        assert result["best_move"] == shown, rating
        assert result["engine_top_move"] == "c4", rating


def test_pwc2_drops_the_line_with_the_move(engine_script):
    engine_script({
        START: (1.45, ["c4", "e5"]),
        _after(START, "e2e4"): (1.44, ["e5"]),
    })
    result = fast_eval_lines.fast_eval(START, "e2e4")
    assert result["best_move"] == ""
    assert result["line_best"] == []
    assert result["line_played"] == ["e5"]


def test_pwc2_keeps_the_line_when_there_is_a_move_to_show(engine_script):
    engine_script({
        START: (1.45, ["c4", "e5"]),
        _after(START, "e2e4"): (0.10, ["e5"]),
    })
    result = fast_eval_lines.fast_eval(START, "e2e4")
    assert result["best_move"] == "c4"
    assert result["line_best"] == ["c4", "e5"]


def _critique_quality(eval_result, uci="a2a3", fen=START, cp_loss=4.0):
    """Drive the route's own deviation-critique step over a real board."""
    import chess
    from routes.coach_play import quality_after_deviation_critique

    board = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    assert move in board.legal_moves
    return quality_after_deviation_critique(board, move, eval_result, cp_loss, "good")


def test_the_critique_still_sees_a_move_whose_card_names_none():
    """Decision 1 blanks best_move on a move that cost nothing. The critique
    exists for exactly that move, so it must not go blind with the card: it
    reads the engine's own choice, which is still there."""
    import chess
    from routes.coach_play import quality_after_deviation_critique
    from services import move_critique

    cheap = {"move_quality": "good", "best_move": "", "engine_top_move": "e4"}
    seen = {}
    real = move_critique.classify_move

    def spy(board, played, played_san, best_move, best_san, **kw):
        seen["best_san"] = best_san
        return real(board, played, played_san, best_move, best_san, **kw)

    move_critique.classify_move = spy
    try:
        board = chess.Board(START)
        quality_after_deviation_critique(
            board, chess.Move.from_uci("a2a3"), cheap, 4.0, "good")
    finally:
        move_critique.classify_move = real
    assert seen.get("best_san") == "e4", (
        "the critique must still be handed the engine's move"
    )


def test_reading_only_the_student_facing_field_would_have_gone_blind():
    """With engine_top_move taken away -- what the old read saw the moment
    best_move went blank -- the critique is never consulted at all."""
    import chess
    from routes.coach_play import quality_after_deviation_critique
    from services import move_critique

    blinded = {"move_quality": "good", "best_move": "", "engine_top_move": ""}
    calls = []
    real = move_critique.classify_move
    move_critique.classify_move = lambda *a, **k: calls.append(a) or real(*a, **k)
    try:
        quality_after_deviation_critique(
            chess.Board(START), chess.Move.from_uci("a2a3"), blinded, 4.0, "good")
    finally:
        move_critique.classify_move = real
    assert calls == []


def test_the_two_floors_do_not_meet_so_the_upgrade_never_speaks():
    """MEASURED 2026-12-14, and reported to the coordinator rather than
    quietly fixed.

    The upgrade only runs on a move graded "good", and the harshest band
    stops calling a move good at 31 centipawns. move_critique returns a
    gentle ON_PLAN_NUDGE for anything under 60 (commit 6f5fd57da,
    2026-06-08, "don't classify sub-60cp moves as harsh deviations").
    Between 31 and 59 there is no grade that is both "good" and eligible,
    so the upgrade has been unreachable since that commit -- before
    Decision 1, and still. This test fails the day either floor moves,
    which is the day the upgrade comes back to life.
    """
    import chess
    from routes.coach_play import quality_after_deviation_critique
    from services.realtime_coaching_feedback import quality_for_loss

    board = chess.Board(START)
    move = chess.Move.from_uci("a2a3")
    result = {"move_quality": "good", "best_move": "", "engine_top_move": "e4"}

    reachable = [
        (rating, cp)
        for rating in (600, 800, 1000, 1200, 1400, 1600, 1900, 2200)
        for cp in range(0, 400)
        if quality_for_loss(cp, rating) == "good"
        and quality_after_deviation_critique(
            board, move, result, float(cp), "good") != "good"
    ]
    assert reachable == [], f"the upgrade became reachable again: {reachable}"


def test_a_move_the_engine_itself_chose_is_not_critiqued():
    on_plan = {"move_quality": "good", "best_move": "", "engine_top_move": "e4"}
    assert _critique_quality(on_plan, uci="e2e4") == "good"


def test_a_move_already_graded_is_left_alone():
    graded = {"move_quality": "mistake", "best_move": "e4", "engine_top_move": "e4"}
    import chess
    from routes.coach_play import quality_after_deviation_critique

    board = chess.Board(START)
    assert quality_after_deviation_critique(
        board, chess.Move.from_uci("a2a3"), graded, 120.0, "mistake") == "mistake"


def test_an_unparsable_move_never_crashes_the_card():
    nonsense = {"move_quality": "good", "best_move": "", "engine_top_move": "Qz9"}
    assert _critique_quality(nonsense) == "good"


def test_the_timeout_answer_names_no_move_either_way():
    answer = fast_eval_service._timeout_result(1.0)
    assert answer["best_move"] == ""
    assert answer["engine_top_move"] == ""
