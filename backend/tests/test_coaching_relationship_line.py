"""line_wrong's two sources: he found the idea and did not finish the line.
Rows are built with the REAL board provers (services/tactic_opportunity) on
real positions; only the engine's grade is written by hand."""
from services import coaching_relationship as cr
from services.tactic_opportunity import opportunities

# Black king e8, rook a8. 11.Nc7+ forks both; after 11...Kd8 the rook on a8
# is free, and he plays 12.Ke2 instead.
FORK_FEN = "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1"
AFTER_FEN = "r2k4/2N5/8/8/8/8/8/4K3 w - - 1 2"


def _row(ply, fen, uci, best, cp, quality, color="white", gid="g1"):
    return {"game_id": gid, "ply": ply, "color": color, "fen_before": fen, "move_uci": uci,
            "cp_loss": cp, "execution_quality": quality,
            "tactic_opportunity": opportunities(fen, uci, engine={
                "best_move_uci": best, "evaluation": quality, "cp_loss": cp})}


def _line(fork_cp=0, fork_quality="best", next_uci="e1e2", next_cp=480, next_quality="blunder"):
    return [_row(21, FORK_FEN, "b5c7", "b5c7", fork_cp, fork_quality),
            _row(23, AFTER_FEN, next_uci, "c7a8", next_cp, next_quality)]


def test_found_the_fork_and_did_not_collect():
    hits = cr.line_not_finished(_line())
    assert hits == [{"game_id": "g1", "ply": 21, "motif": "fork", "found_uci": "b5c7",
                     "next_ply": 23, "played_uci": "e1e2", "collect_uci": ["c7a8"]}]


def test_collected_is_no_hit():
    assert cr.line_not_finished(_line(next_uci="c7a8", next_cp=0, next_quality="best")) == []


def test_the_fork_must_be_engine_true():
    assert cr.line_not_finished(_line(fork_cp=120, fork_quality="mistake")) == []
    # A missing grade: cp_loss 0 is the stored default, not the engine's word.
    assert cr.line_not_finished(_line(fork_cp=0, fork_quality=None)) == []
    assert cr.line_not_finished(_line(fork_cp=40, fork_quality="good"))


def test_the_missed_capture_needs_the_engine_witness():
    # Not graded an error, or under the coachable floor: no claim.
    assert cr.line_not_finished(_line(next_cp=60, next_quality="inaccuracy")) == []
    assert cr.line_not_finished(_line(next_cp=480, next_quality="good")) == []


def test_not_the_same_line():
    # A real free piece was left (the bishop on g2, Kxg2 proved and coachable),
    # but the knight on c7 does not reach it: not the fork's line.
    rows = _line()
    other = "3k4/2N5/8/8/8/8/6b1/5K2 w - - 1 2"
    rows[1] = _row(23, other, "f1e1", "f1g2", 320, "blunder")
    free = rows[1]["tactic_opportunity"]["free_material"]
    assert free["eligible"] and free["fires"] and free["coachable"] is True
    assert cr.line_not_finished(rows) == []


def test_next_move_must_be_his_very_next_in_the_same_game():
    rows = _line()
    rows[1] = {**rows[1], "ply": 25}
    assert cr.line_not_finished(rows) == []
    rows = _line()
    rows[1] = {**rows[1], "game_id": "g2"}
    assert cr.line_not_finished(rows) == []


def test_diagnostic_line_wrong():
    assert cr.diagnostic_line_wrong({"step_verdicts": ["UNDERSTOOD", "MISSING"]})
    assert cr.diagnostic_line_wrong({"step_verdicts": ["UNDERSTOOD", "UNDERSTOOD", "PARTIAL"]})
    assert not cr.diagnostic_line_wrong({"step_verdicts": ["UNDERSTOOD", "UNDERSTOOD"]})
    assert not cr.diagnostic_line_wrong({"step_verdicts": ["MISSING"]})
    assert not cr.diagnostic_line_wrong({"step_verdicts": None, "verdict": "MISSING"})
    assert not cr.diagnostic_line_wrong({"step_verdicts": ["PARTIAL", "MISSING"]})


def test_taking_another_of_the_forks_pieces_is_collecting():
    """Measured case: 12...Bxg2+ forked rook f1 and knight f3; he took the
    rook (not free, the king defends it) instead of Bxf3 mate. Not "did not
    collect"."""
    fen = "rn2k1r1/pp3p1p/2p2p1b/4p3/2B1P3/5N2/PPP2PbP/RN3RK1 b - - 1 13"
    rows = [_row(24, "rn2k1r1/pp3p1p/2p2p1b/4p3/2B1P3/5N1b/PPP2PPP/RN3R1K b - - 7 12", "h3g2", "h3g2", 0, "best",
                 color="black", gid="g"),
            _row(26, fen, "g2f1", "g2f3", 470, "blunder", color="black", gid="g")]
    assert not rows[0]["tactic_opportunity"]["fork"]["fires"]
    assert rows[1]["tactic_opportunity"]["free_material"]["fires"]
    assert cr.line_not_finished(rows) == []
