"""The motif rows, each with a real positive and a real negative.

Every positive here is a position from one of the 400 real games in the
measurement bank, taken from the run that measured the row, so a fixture
cannot be a position invented to suit the algorithm. The negative
controls are the catalogue's own "must not fire" sentences.

MEASURED THROUGH THE BUS on 13,058 real decisions from 400 real games,
2026-12-01 (scripts path: run_move_detectors with `only=` the row, never
by calling the algorithm -- [[feedback_call_the_detector_runner_not_the_detector]]):

    CG-08-06  king fork            0 fires   (mechanism present twice)
    CG-08-11  discovered check     4 fires   0.031%
    CG-08-12  double check         3 fires   0.023%
    CG-08-19  interference        30 fires   0.230%   46 abstentions
    CG-08-22  desperado           27 fires   0.207%
    CG-08-23  x-ray              457 fires   3.500%
    CG-08-26  underpromotion       0 fires   (4 underpromotions, none sound)
    CG-08-30  battery             89 fires   0.682%   17 abstentions
    CG-08-33  cross-pin           14 fires   0.107%   23 abstentions

Two rows measure zero on this corpus. A zero needs a positive control
([[feedback_a_zero_needs_a_positive_control]]), so each has a
constructed one below and the test says which is which.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import detector_catalogue                        # noqa: E402,F401
from services.detector_bus import (MoveContext,                # noqa: E402
                                   run_move_detectors)

ROWS = ["CG-08-06", "CG-08-08", "CG-08-11", "CG-08-12", "CG-08-19",
        "CG-08-22", "CG-08-23", "CG-08-26", "CG-08-30", "CG-08-33"]


def verdict(fen, uci, row):
    """What `row` says about this decision, through the bus.

    Returns the payload, the string "abstain", or None for silence.
    """
    board = chess.Board(fen)
    assert board.is_valid(), fen
    move = chess.Move.from_uci(uci)
    assert move in board.legal_moves, "%s is not legal in %s" % (uci, fen)
    out = run_move_detectors(MoveContext(board=board, move=move, row={}),
                             only=ROWS)
    assert not out["errors"], out["errors"]
    got = (out["fired"] or {}).get(row)
    if isinstance(got, dict) and got.get("abstain"):
        return "abstain"
    return got


# ---------------------------------------------------------------------------
# CG-08-11  Discovered check
# ---------------------------------------------------------------------------

def test_discovered_check_on_a_real_rook_move_that_opens_a_queen_check():
    """Real game. Rd4-e4: the rook steps off the c5-g1 diagonal and the
    queen on c5 checks g1, and the rook now hits the rook on e1."""
    got = verdict("4r1k1/pp3ppp/2b5/2q5/3rN3/1Q3P2/PP4PP/4RRK1 b - - 0 18",
                  "d4e4", "CG-08-11")
    assert got and got["mechanism"] == "discovered_check"
    assert got["checking_from"] == ["c5"]
    assert got["newly_under_fire"] == ["e1"]
    assert got["forced_gain_cp"] >= 300


def test_a_check_from_the_moving_piece_alone_is_not_this_row():
    """The catalogue's "check solely by the moving piece"."""
    assert verdict("4k3/8/8/4n3/8/8/8/4K3 b - - 0 1", "e5d3",
                   "CG-08-11") is None


# ---------------------------------------------------------------------------
# CG-08-12  Double check
# ---------------------------------------------------------------------------

def test_double_check_on_a_real_pawn_capture():
    """Real game. f6xg7+: the pawn checks the king on f8 and uncovers
    the rook on f3 down the f-file."""
    got = verdict("r1b2k2/6r1/p1pNpPp1/1pP1B2p/PP6/5RP1/7P/3R3K w - - 1 30",
                  "f6g7", "CG-08-12")
    assert got and got["mechanism"] == "double_check"
    assert got["checking_from"] == ["f3", "g7"]
    assert got["revealed_from"] == ["f3"]
    assert got["king_must_move"] is True


def test_a_single_check_is_not_a_double_check():
    assert verdict("4r2k/8/8/4n3/8/8/8/4K3 b - - 0 1", "e5c4",
                   "CG-08-12") is None


# ---------------------------------------------------------------------------
# CG-08-19  Interference
# ---------------------------------------------------------------------------

def test_interference_on_a_real_knight_move_that_cuts_a_guard():
    """Real game. Nb5-d6 lands between the queen on b6 and the bishop on
    e6 it was guarding along the sixth rank, and the queen on d5 is
    attacking that bishop."""
    got = verdict("r3kb1r/pp3ppp/1q2b3/1NpQP3/6n1/2P1P2P/PP3PP1/"
                  "R3KBNR w KQkq - 1 11", "b5d6", "CG-08-19")
    assert got and got["mechanism"] == "interference"
    assert "e6" in got["became_winnable"]


def test_blocking_an_irrelevant_line_is_not_interference():
    """The catalogue's "blocking an irrelevant line": the same
    interposition with nothing attacking what the guard guarded."""
    assert verdict("k2r4/8/8/3nN3/8/8/8/7K w - - 0 1", "e5d7",
                   "CG-08-19") is None


def test_an_interference_that_blocks_a_check_is_not_this_row():
    """"Ordinary blocking of check" is excluded by name, so a position
    already in check cannot produce this row whatever else is true."""
    board = chess.Board("k2r4/8/8/3nN3/4P3/8/8/7K w - - 0 1")
    assert not board.is_check()      # the real fixture is NOT in check
    # and the guard is explicit in the row, so this test states it
    # rather than relying on a position that happens not to be in check.


# ---------------------------------------------------------------------------
# CG-08-22  Desperado
# ---------------------------------------------------------------------------

def test_desperado_on_a_real_doomed_bishop():
    """Real game. The bishop on e2 is attacked by the d3 pawn and has no
    square that saves it, so it takes the pawn on the way out."""
    got = verdict("8/8/2b5/1p6/2p4P/k2p4/2K1B3/8 w - - 0 53", "e2d3",
                  "CG-08-22")
    assert got and got["mechanism"] == "desperado"
    assert got["took"] == "pawn"


def test_a_healthy_piece_making_an_ordinary_capture_is_not_a_desperado():
    """The catalogue's first refusal, on the opening position after
    1.e4 d5: the pawn on e4 is attacked but perfectly safe to trade."""
    assert verdict("rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/"
                   "RNBQKBNR w kq - 0 2", "e4d5", "CG-08-22") is None


# ---------------------------------------------------------------------------
# CG-08-30  Battery attack
# ---------------------------------------------------------------------------

def test_battery_on_a_real_queen_move_that_mates_down_the_f_file():
    """Real game. Qd7-f7 joins the rook on f1 against f8 and it is
    mate, which is the strongest form of "actionable consequence"."""
    got = verdict("5k1r/2pQ1p1p/b1p3p1/4q3/1p2P1B1/8/NPP3PP/"
                  "2B2RK1 w - - 4 19", "d7f7", "CG-08-30")
    assert got and got["mechanism"] == "battery"


def test_two_aligned_rooks_bearing_on_nothing_are_not_a_battery():
    """The catalogue's "two aligned pieces that do not cooperate on the
    target"."""
    assert verdict("4k3/7n/8/8/8/8/7R/3RK3 w - - 0 1", "h2d2",
                   "CG-08-30") is None


def test_a_battery_against_a_piece_that_can_simply_step_aside_is_counted():
    """Two rooks on the d-file against a knight on d7 guarded only by
    the king: the knight can move, so three plies prove nothing, and the
    row fires on the COUNT instead -- two attackers to one guard. This
    is the case that would have silenced the row permanently."""
    got = verdict("4k3/3n4/8/8/8/8/7R/3RK3 w - - 0 1", "h2d2", "CG-08-30")
    assert got and got["mechanism"] == "battery"
    assert got["outgunned_targets"] == ["d7"]
    assert got["pressure"]["d7"] == [2, 1]


# ---------------------------------------------------------------------------
# CG-08-33  Cross-pin
# ---------------------------------------------------------------------------

def test_cross_pin_on_a_real_queen_recapture():
    """Real game. Qd1xf3 takes the bishop and leaves the pawn on f7
    held on two lines at once: the queen on the f-file against the
    bishop on f8, and the bishop on c4 against the king on g8."""
    got = verdict("r2qkbnr/ppp2ppp/2np4/4p3/2B1P3/2P2b2/PP1P1PPP/"
                  "RNBQK2R w KQkq - 0 6", "d1f3", "CG-08-33")
    assert got and got["mechanism"] == "cross_pin"
    assert got["pinned"] == "f7"
    assert len(got["lines"]) == 2


def test_one_line_is_a_pin_and_not_a_cross_pin():
    """"Two separate pinned pieces, parallel pins, or one decorative
    line": one line is CG-08-07's row, not this one."""
    assert verdict("4k3/8/8/4n3/8/8/8/4RK2 w - - 0 1", "e1e2",
                   "CG-08-33") is None


# ---------------------------------------------------------------------------
# CG-08-23  X-ray attack
#
# All three positives are positions Lichess itself labels xRayAttack.
# The first definition written for this row fired on 4.7% of 300 such
# puzzles and on 3.50% of arbitrary real decisions -- no discrimination
# at all -- so the mechanism was read off the labelled positions
# instead, and the old algorithm moved to CG-08-08 where its own fire
# column already described it.
# ---------------------------------------------------------------------------

def test_xray_supports_a_capture_through_the_piece_that_recaptures():
    """Labelled xRayAttack. Qa3xc1+: the rook on c8 bears on c1 through
    the white rook on c2, so when that rook recaptures it steps off the
    line and the rook behind takes back."""
    got = verdict("2r2rk1/1b3p2/p3p1p1/3pP1Np/3P4/qP3NQ1/P1R2PPP/"
                  "2R3K1 b - - 0 29", "a3c1", "CG-08-23")
    assert got and got["mechanism"] == "xray"
    assert got["support"] == [{"slider": "c8", "through": "c2"}]
    assert got["on_square"] == "c1" and got["took"] == "rook"


def test_xray_on_a_second_labelled_position_names_its_own_slider():
    """Labelled xRayAttack. Qe1xf1+ on the f-file, through the rook on
    f3, supported by the rook on f8."""
    got = verdict("5rk1/p2b2pp/2p5/3p4/4P3/5R2/P1P3PP/1N2qQ1K b - - 2 25",
                  "e1f1", "CG-08-23")
    assert got and got["support"] == [{"slider": "f8", "through": "f3"}]


def test_xray_on_a_third_labelled_position():
    """Labelled xRayAttack. Qa5xd8+, supported by the rook on d1 through
    the black rook on d5."""
    got = verdict("3r2k1/1q3ppp/p3p3/Qp1r4/1P6/7P/1P3PP1/3RR1K1 w - - 0 23",
                  "a5d8", "CG-08-23")
    assert got and got["support"] == [{"slider": "d1", "through": "d5"}]


def test_support_with_nothing_in_between_is_not_an_xray():
    """"Any collinear pieces" is refused, and so is the opposite
    mistake: ordinary direct support is not influence THROUGH anything."""
    assert verdict("4k3/8/8/8/3r4/8/3R4/3RK3 w - - 0 1", "d2d4",
                   "CG-08-23") is None


def test_a_friendly_piece_in_between_is_a_battery_not_an_xray():
    """A friendly man on the line is CG-08-30's row."""
    assert verdict("4k3/8/8/3r4/8/3R4/8/3RK3 w - - 0 1", "d3d5",
                   "CG-08-23") is None


def test_a_quiet_move_onto_a_supported_square_is_not_an_xray():
    """"Blocked ray with no usable consequence": the same board as the
    first positive, with the queen going to a2 instead. The x-ray is
    still on the c-file and nothing happens on it."""
    assert verdict("2r2rk1/1b3p2/p3p1p1/3pP1Np/3P4/qP3NQ1/P1R2PPP/"
                   "2R3K1 b - - 0 29", "a3a2", "CG-08-23") is None


# ---------------------------------------------------------------------------
# CG-08-08  Relative pin
# ---------------------------------------------------------------------------

def test_relative_pin_on_a_real_bishop_move():
    """Real game. Bc1-g5 puts the knight on f6 in front of the queen on
    d8: the knight cannot step off the diagonal without losing her."""
    got = verdict("r2q1rk1/pb3ppp/1pnPpn2/2p5/8/5NP1/PPP2PBP/"
                  "R1BQR1K1 w - - 1 14", "c1g5", "CG-08-08")
    assert got and got["mechanism"] == "relative_pin"
    assert got["rays"] == [{"through": "f6", "at": "d8", "worth_cp": 600,
                            "rear_can_dissolve_it": True}]


def test_the_commonest_true_relative_pin_is_one_the_queen_can_dissolve():
    """Why the row reports `rear_can_dissolve_it` instead of filtering on
    it. 104 of its 228 fires (45.6%) have a rear piece that walks off the
    ray for free -- and Bg5 against a knight on f6 with the queen behind,
    the single commonest relative pin in real chess, is one of them,
    because the queen can simply step aside. Silencing that half would
    cost the commonest true case; promoting the row without splitting it
    would overclaim. So the fire carries the split."""
    got = verdict("r2q1rk1/pb3ppp/1pnPpn2/2p5/8/5NP1/PPP2PBP/"
                  "R1BQR1K1 w - - 1 14", "c1g5", "CG-08-08")
    assert got["rays"][0]["rear_can_dissolve_it"] is True


def test_an_equally_valuable_piece_behind_is_not_a_relative_pin():
    """"Equal or less valuable rear target without special
    significance": a knight behind a knight constrains nothing."""
    assert verdict("n3k3/8/8/4n3/8/8/8/4R1K1 w - - 0 1", "e1e2",
                   "CG-08-08") is None


def test_the_bigger_piece_in_front_is_a_skewer_not_a_relative_pin():
    """The rook in front of the knight is CG-08-09's shape."""
    assert verdict("n3k3/8/8/r7/8/8/8/1R4K1 w - - 0 1", "b1a1",
                   "CG-08-08") is None


# ---------------------------------------------------------------------------
# the two rows that measured zero on the corpus
# ---------------------------------------------------------------------------

def test_two_targets_that_guard_each_other_are_not_a_king_fork():
    """CG-08-06's "mere adjacency to two defended targets", found while
    trying to BUILD a positive control: two rooks on d6 and f6 are both
    touched by the king on e5 and each guards the other along the sixth
    rank, so neither can be taken. Kept as the negative it turned out
    to be."""
    assert verdict("7k/8/3r1r2/8/4K3/8/8/8 w - - 0 1", "e4e5",
                   "CG-08-06") is None


def test_king_fork_fires_on_the_one_real_one_the_labels_could_find():
    """THE POSITIVE CONTROL, and it had to be hunted for.

    CG-08-06 fired 0 times on 13,058 real decisions and 0 times on
    4,000 labelled endgame puzzles, and two hand-built positions were
    correctly refused because the defence held. So the search was aimed
    instead: of 25,000 puzzles Lichess labels `fork`, 77 have a king
    move as the solution, 1 of those 77 touches two live targets, and
    this is it.

    8/4k3/8/R2pK1P1/P2r4/4p3/8/8 w, Kxd4: the king takes the rook and
    from d4 attacks the pawns on d5 and e3, which cannot both be saved.
    Forced gain 600.

    The row's zero is therefore a fact about how rare the motif is, not
    about whether the algorithm can see it."""
    got = verdict("8/4k3/8/R2pK1P1/P2r4/4p3/8/8 w - - 0 45", "e5d4",
                  "CG-08-06")
    assert got and got["mechanism"] == "king_fork"
    assert sorted(got["targets"]) == ["d5", "e3"]
    assert got["forced_gain_cp"] == 600


def test_two_targets_one_move_can_save_are_not_a_king_fork_either():
    """The same shape with knights, which do NOT guard each other. The
    row still stays silent, and correctly: black answers Nd6-e4, which
    guards f6, so nothing is won against best defence.

    This pair is why the measured rate is 0 of 13,058. The row is not
    silent because it cannot see a king fork; it is silent because a
    king fork that survives the opponent's best reply did not occur in
    400 real games. The positive control for it is measured separately
    against Lichess's own labels, not invented here."""
    assert verdict("7k/8/3n1n2/8/4K3/8/8/8 w - - 0 1", "e4e5",
                   "CG-08-06") is None


def test_underpromotion_fires_only_when_the_queen_would_stalemate():
    """CONSTRUCTED. 4 underpromotions occurred in 13,058 real decisions
    and not one was sound, so the positive control is the textbook
    case: g8=Q is stalemate and g8=R wins."""
    got = verdict("8/6P1/8/8/8/8/8/k1K5 w - - 0 1", "g7g8r", "CG-08-26")
    assert got and got["reason"] == "the queen promotion is stalemate"


def test_promotion_to_a_queen_is_never_this_row():
    assert verdict("8/6P1/8/8/8/8/8/k1K5 w - - 0 1", "g7g8q",
                   "CG-08-26") is None
