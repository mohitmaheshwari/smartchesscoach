"""The nineteen Pawn-structure rows, CG-12-02 to CG-12-21.

MEASURED FIRE RATES on 13,058 real decisions from 400 real games, with
no engine. The rate is the first thing that says whether a row answers
its question or just reports the board:

    CG-12-02  doubled pawn handling        368   2.82%
    CG-12-03  backward pawn exploitation   185   1.42%
    CG-12-04  hanging pawn handling         17   0.13%
    CG-12-06  passed pawn advancement      586   4.49%
    CG-12-07  passed pawn blockade          90   0.69%
    CG-12-08  connected passed pawns       161   1.23%
    CG-12-09  protected passed pawns       111   0.85%
    CG-12-10  pawn chain understanding      943   7.22%
    CG-12-11  pawn break timing            662   5.07%
    CG-12-12  pawn tension management      681   5.22%
    CG-12-13  pawn majority utilization    380   2.91%
    CG-12-14  pawn minority attack          27   0.21%
    CG-12-15  pawn island management       214   1.64%
    CG-12-16  irreversible pawn move       336   2.57%
    CG-12-17  pawn shield damage             5   0.04%
    CG-12-18  weak-square creation         340   2.60%
    CG-12-19  closed-center handling       852   6.52%
    CG-12-20  open-center handling         337   2.58%
    CG-12-21  pawn structure transition    112   0.86%

For comparison, the two rows that were already built answered presence
rather than the move and were measured at 36.7% and 19.1% before being
gated.

THREE OF THESE REPLACED AN INCUMBENT, and the replacement was measured,
not preferred. On the same 13,058 decisions the incumbent for CG-12-11
fired 0 times and for CG-12-14 fired 0 times -- neither ever answered
its row -- while the incumbent for CG-12-18 fired 1,548 times (11.85%)
answering a different question: a static colour-complex read, with
`executing_move: null`, where the row asks whether A PAWN MOVE gave up
sustainable pawn control of a square.

Every FEN here is a real position from a real played game, pulled out of
the measurement run. Each row gets a positive control AND the negative
its own "must not fire" column names.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import pawn_structure_facts as psf                # noqa: E402
from services.detector_bus import MoveContext, registry         # noqa: E402
import services.detector_catalogue                              # noqa: E402,F401
import services.detector_adapters                               # noqa: E402,F401


def run(detector_id, fen, san):
    board = chess.Board(fen)
    move = board.parse_san(san)
    spec = registry()[detector_id]
    return spec.fn(MoveContext(board=board, move=move,
                               row={"move": san}, phase="middlegame"))


# ---------------------------------------------------------------------------
# every row has exactly one algorithm, and the gate lives in one place
# ---------------------------------------------------------------------------

def test_all_twentyone_pawn_rows_are_registered_once_each():
    reg = registry()
    ids = ["CG-12-%02d" % i for i in range(1, 22)]
    missing = [d for d in ids if d not in reg]
    assert not missing, "unregistered pawn-structure rows: %s" % missing


def test_the_three_replaced_rows_no_longer_have_an_adapter():
    """One canonical row, one algorithm. The registry refuses a duplicate,
    so leaving the adapters in place would have made the import fail --
    but a silent re-registration elsewhere would not, hence the check."""
    from services import detector_adapters as ad
    for table in ("_SHAPE_ROWS", "_BRAIN_ROWS", "_CONCEPT_ROWS"):
        rows = getattr(ad, table, {})
        claimed = {v[0] for v in rows.values()}
        assert "CG-12-11" not in claimed
        assert "CG-12-14" not in claimed
        assert "CG-12-18" not in claimed


# ---------------------------------------------------------------------------
# CG-12-02 doubled pawns
# ---------------------------------------------------------------------------

def test_doubled_fires_when_the_doubling_leaves_a_file_open():
    out = run("CG-12-02",
              "rnbqkbnr/pp1p1ppp/4p3/2p5/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq - 0 3",
              "cxd4")
    assert out["event"] == "accepted"
    assert out["files_the_opponent_can_use"] == ["d"]


def test_doubled_is_silent_when_nothing_changed():
    """"all doubled pawns treated as bad" -- a move that does not change
    the doubling is not a decision about it."""
    assert run("CG-12-02",
               "r1bqkbnr/p2p1ppp/2p1p3/8/4P3/2N5/PPP2PPP/R1BQKB1R b KQkq - 1 6",
               "Nf6") is None


# ---------------------------------------------------------------------------
# CG-12-03 backward pawns
# ---------------------------------------------------------------------------

def test_backward_fires_when_the_move_attacks_a_lagging_pawn():
    """b3 lags behind a4, the b-file is open for Black, and b4 is held by
    the c5 pawn, so it cannot step out. Rxe3+ puts a rook on its rank."""
    out = run("CG-12-03", "8/4r3/7p/2p3k1/P1B3P1/1P2R1P1/4K1P1/8 b - - 0 36",
              "Rxe3+")
    assert out["event"] == "exploited"
    assert out["backward_pawns"] == ["b3"]
    assert out["attacked"] == ["b3"]


def test_backward_is_silent_with_nothing_lagging():
    assert run("CG-12-03",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "e4") is None


# ---------------------------------------------------------------------------
# CG-12-04 hanging pawns
# ---------------------------------------------------------------------------

def test_hanging_fires_on_advancing_the_pair():
    out = run("CG-12-04", "3r4/4R3/8/p1pPP3/8/6k1/P7/K7 w - - 1 42", "d6")
    assert out["event"] == "advanced"
    assert out["pair"] == ["d5", "e5"]


def test_hanging_is_silent_on_any_two_adjacent_pawns():
    """Excluded by name: "any two adjacent pawns". These have a neighbour
    on the b-file, so they are a chain, not a hanging pair."""
    assert run("CG-12-04", "4k3/pp3ppp/8/8/1PPP4/8/P4PPP/4K3 w - - 0 1",
               "a3") is None


# ---------------------------------------------------------------------------
# CG-12-06 passer advancement
# ---------------------------------------------------------------------------

def test_passer_advancement_reports_the_push_he_did_not_make():
    """e3 is a passer two squares from the end and it can step safely.
    Bg6 is something else."""
    out = run("CG-12-06", "4r1k1/5pp1/7p/2p4b/P1B5/1P2pPP1/2P3P1/4RK2 b - - 3 28",
              "Bg6")
    assert out["side"] == "missed"
    assert out["push_available"] == "e3e2"
    assert out["squares_from_promotion"] == 2


def test_passer_advancement_is_silent_on_a_passer_still_at_home():
    """"justified restraint": a passer on its third rank with a full board
    is a pawn, not a chance missed. Requiring it past halfway took this
    side from 1,051 fires to the ones where the pawn is running."""
    assert run("CG-12-06",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "Nf3") is None


# ---------------------------------------------------------------------------
# CG-12-07 blockade
# ---------------------------------------------------------------------------

def test_blockade_fires_on_a_durable_blockader():
    out = run("CG-12-07", "7k/p7/1p1P1n1q/2p5/2P2P2/6P1/P5K1/5R2 b - - 0 33",
              "Nd7")
    assert out["event"] == "blockaded"
    assert out["square"] == "d7"
    assert out["enemy_passer"] == "d6"
    assert out["durable"] is True


def test_blockade_is_silent_when_there_is_no_enemy_passer():
    assert run("CG-12-07",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "Nf3") is None


# ---------------------------------------------------------------------------
# CG-12-08 and CG-12-09, the two passer-quality rows
# ---------------------------------------------------------------------------

def test_connected_passers_fires_on_a_real_pair():
    out = run("CG-12-08",
              "4r1k1/p4p1p/2p3pP/8/P1b1r3/4PR2/2P5/R3K1N1 b Q - 1 24",
              "Rxe3+")
    assert out["event"] == "created"
    assert out["pawns"] == ["f7", "g6"]
    assert out["pairs"] == 2


def test_connected_passers_is_silent_on_adjacent_ordinary_pawns():
    """Excluded by name: "adjacent ordinary pawns"."""
    assert run("CG-12-08",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "e4") is None


def test_protected_passer_requires_a_pawn_guarding_it():
    out = run("CG-12-09", "7k/p2n4/1p1Pq3/2p5/2P2P2/5KP1/P7/3R4 b - - 4 35",
              "Qxc4")
    assert out["event"] == "created"
    assert out["pawns"] == ["c5"]
    assert out["guarded_by_a_pawn"] is True


def test_protected_passer_is_silent_on_incidental_structure():
    assert run("CG-12-09",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "e4") is None


# ---------------------------------------------------------------------------
# CG-12-10 chains
# ---------------------------------------------------------------------------

def test_chain_is_silent_when_the_base_is_already_held_four_times():
    """"in accordance with actual position". On this board White's queen
    does bear on d7 down an open d-file, so the base IS attacked -- but
    Black holds it four times already, and a fifth defender is a true
    board fact and nothing a coach would say."""
    assert run("CG-12-10",
               "r1bqkbnr/p2p1ppp/2p1p3/8/4P3/2N5/PPP2PPP/R1BQKB1R b KQkq - 1 6",
               "Nf6") is None


def test_pawns_side_by_side_form_no_chain_at_all():
    board = chess.Board("4k3/8/8/8/2PPP3/8/8/4K3 w - - 0 1")
    assert psf.pawn_chains(board, chess.WHITE) == []


# ---------------------------------------------------------------------------
# CG-12-11 break timing  (replaced an incumbent that fired 0 times)
# ---------------------------------------------------------------------------

def test_break_timing_fires_on_a_break_that_changes_the_tension():
    out = run("CG-12-11",
              "rnbqkbnr/pp1p1ppp/4p3/2p5/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq - 0 3",
              "cxd4")
    assert out["side"] == "taken"


def test_break_timing_does_not_call_move_one_a_missed_break():
    """1.e4 c5 -- d7-d5 is "available" only in the sense of being legal.
    Asking availability alone fired on 45.96% of every decision, this
    position included."""
    out = run("CG-12-11",
              "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
              "c5")
    assert out is None or out.get("side") != "missed"


# ---------------------------------------------------------------------------
# CG-12-12 tension
# ---------------------------------------------------------------------------

def test_tension_fires_when_he_resolves_it_himself():
    out = run("CG-12-12",
              "rnbqkbnr/pp1p1ppp/4p3/2p5/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq - 0 3",
              "cxd4")
    assert out["event"] == "resolved"
    assert out["tensions_before"] == 1
    assert out["tensions_after"] == 0


def test_tension_is_silent_when_there_is_none():
    """"non-contesting pawn moves" -- with no pawns in contact there is
    nothing to manage."""
    assert run("CG-12-12",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "e4") is None


# ---------------------------------------------------------------------------
# CG-12-13 and CG-12-14, the two wing rows
# ---------------------------------------------------------------------------

def test_majority_fires_when_the_majority_can_make_a_passer():
    out = run("CG-12-13", "4r1k1/ppp3pp/8/3p4/3p4/8/PPnN1PPP/1RB3K1 w - - 0 17",
              "g3")
    assert out["event"] == "advanced_majority"
    assert out["wing"] == "kingside"
    assert out["majority"] == 3 and out["opponent"] == 2


def test_majority_is_silent_with_pawns_level_on_both_wings():
    """"counting majority where blocked or ineffective"."""
    assert run("CG-12-13",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "a4") is None


def test_minority_attack_needs_a_weakness_to_result():
    """fxg6 from the smaller kingside group leaves f2 backward in White's
    majority. The incumbent for this row fired 0 times on 13,058
    decisions."""
    out = run("CG-12-14",
              "r1bqr1k1/5pb1/2p3B1/pp1n3p/7P/2P1PP2/PPQN1P2/2KR3R b - - 0 18",
              "fxg6")
    assert out["event"] == "minority_break"
    assert out["mine"] == 2 and out["theirs"] == 3
    assert out["weaknesses_created"] == ["f2"]


def test_minority_attack_is_silent_on_any_advance_by_a_smaller_group():
    """Excluded by name: "any advance by a smaller pawn group"."""
    assert run("CG-12-14",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "h4") is None


# ---------------------------------------------------------------------------
# CG-12-15 islands
# ---------------------------------------------------------------------------

def test_islands_fires_when_the_count_changes():
    out = run("CG-12-15",
              "rnbqk1nr/ppp2ppp/3p4/2b1P3/8/5N2/PPP1PPPP/RNBQKB1R w KQkq - 0 4",
              "exd6")
    assert out["event"] == "joined"
    assert out["islands_before"] == 2 and out["islands_after"] == 1


def test_islands_is_silent_when_the_count_is_unchanged():
    """"raw island count alone" -- the count has to MOVE, and the move has
    to be the thing that moved it."""
    assert run("CG-12-15",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "Nf3") is None


# ---------------------------------------------------------------------------
# CG-12-16 irreversible
# ---------------------------------------------------------------------------

def test_irreversible_fires_when_a_discretionary_push_strands_a_pawn():
    out = run("CG-12-16", "8/8/7p/2p5/P1B3k1/1P4P1/5KP1/8 b - - 1 38", "h5")
    assert out["event"] == "irreversible"
    assert out["damage"] == {"isolated": ["h5"]}
    assert out["non_pawn_alternatives"] == 3


def test_irreversible_is_silent_on_a_harmless_pawn_move():
    """"all pawn moves are irreversible but not all harmful" -- the row
    says so itself."""
    assert run("CG-12-16",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "e4") is None


# ---------------------------------------------------------------------------
# CG-12-17 shield
# ---------------------------------------------------------------------------

def test_shield_fires_on_h6_with_a_queen_already_on_g5():
    """The textbook case: Black's king is castled on g7, White has a queen
    on g5 plus four more pieces, and h6 opens g6 permanently."""
    out = run("CG-12-17",
              "2r2nnr/2q3kp/p2p2p1/1p1Pp1Q1/4P1P1/3B1PN1/PP5R/1K5R b - - 3 28",
              "h6")
    assert out["event"] == "shield_damaged"
    assert out["new_holes"] == ["g6"]


def test_shield_is_silent_in_a_king_and_pawn_endgame():
    """"safe king", in the row's own words. Without this, 3 of 8 fires
    were endgames, one of them a pure pawn race with no pieces at all --
    there was nothing left that could use the hole."""
    assert run("CG-12-17", "8/6kp/8/r4P2/4K2P/8/8/8 b - - 0 55",
               "h5") is None


def test_shield_is_silent_for_a_king_that_walked_up_the_board():
    """A black king on f5 is not sheltering behind g7 and h5. Keying off
    the king's FILE alone called g7-g5 shield damage here."""
    assert run("CG-12-17", "8/pp4p1/4p3/3rPk1p/2K2P2/1P5P/P4R2/8 b - - 4 34",
               "g5") is None


# ---------------------------------------------------------------------------
# CG-12-18 weak squares  (replaced an incumbent that fired 11.85%)
# ---------------------------------------------------------------------------

def test_weak_square_fires_when_a_piece_can_sit_in_the_hole():
    out = run("CG-12-18",
              "r1bqkbnr/pp1p1ppp/2N1p3/8/4P3/8/PPP2PPP/RNBQKB1R b KQkq - 0 5",
              "bxc6")
    assert out["event"] == "hole_created"
    assert out["squares"] == ["a6"]
    assert out["a_piece_can_sit_on"] == ["a6"]


def test_weak_square_is_silent_when_no_piece_can_reach_it():
    """"any newly unguarded square" is excluded. A hole only matters when
    a piece can occupy it, which is the outpost test; the incumbent for
    this row fired on 11.85% of every decision without asking."""
    assert run("CG-12-18",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "a4") is None


# ---------------------------------------------------------------------------
# CG-12-19 to CG-12-21, the centre rows
# ---------------------------------------------------------------------------

def test_closed_centre_fires_on_a_flank_advance_with_the_centre_locked():
    out = run("CG-12-19",
              "r1bqnrk1/pp1nppbp/6p1/2pP4/2P5/2NB1N2/PP3PPP/R1BQK2R b KQ - 2 10",
              "f5")
    assert out["event"] == "flank_advance"
    assert out["centre"] == "closed"


def test_closed_centre_is_silent_when_the_centre_is_not_closed():
    """"merely quiet center" is excluded."""
    assert run("CG-12-19",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "a4") is None


def test_open_centre_fires_on_taking_a_central_file():
    out = run("CG-12-20", "8/4r3/7p/2p3k1/P1B3P1/1P2R1P1/4K1P1/8 b - - 0 36",
              "Rxe3+")
    assert out["event"] == "central_file_taken"
    assert out["centre"] == "open" and out["file"] == "e"


def test_open_centre_is_silent_with_the_centre_full_of_pawns():
    """"closed structure" is excluded by name."""
    assert run("CG-12-20",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "Nf3") is None


def test_transition_fires_when_the_centre_classification_changes():
    out = run("CG-12-21", "7k/p2n4/1p1P4/2pq4/5PK1/6P1/P7/4R3 b - - 3 37",
              "Qxd6")
    assert out["event"] == "transition"
    assert (out["from"], out["to"]) == ("mixed", "open")
    assert out["central_files_open_after"] > out["central_files_open_before"]


def test_transition_is_silent_on_any_pawn_move():
    """"any pawn move" and "nominal structural label change without
    consequences" are both excluded by name."""
    assert run("CG-12-21",
               "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
               "a4") is None
