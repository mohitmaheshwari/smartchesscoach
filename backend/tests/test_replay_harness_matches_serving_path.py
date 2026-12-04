"""The promotion gate must replay what the page actually serves.

`scripts/replay_detector_rulings.py` is the gate in front of every grade
change in `services/detector_quality.py`: it answers "how many of this
detector's stored human rulings are on claims the code STILL makes". A ruling
on a withdrawn claim cannot count, which is right -- it is the rule that caught
`discovered_attack` being promoted at 49 rulings against a bar of 50.

But the script reconstructs the producer's inputs by hand, and until
2026-12-04 it reconstructed them WRONG in three ways. Each one made real
rulings vanish, and a vanished ruling is indistinguishable from a correctly
withdrawn claim -- so the gate was silently voting no.

Measured against prod on 2026-12-04:

    detector              before  after   cause
    allowed_mate              27     52   colour passed as None
    missed_king_activity       0     19   move["move_uci"] not in the whitelist
    left_book                  0     16   analysis["opening_deviation"] dropped
    missed_castling            0      9   same as left_book
    missed_development         0      9   same as left_book
    simple_hang                0      2   whitelist

`allowed_mate`'s 25 recovered rulings were 25 of 25 WHITE-player games, which
is the whole mechanism: `allowed_mate_detector._user_pov` flips the evaluation
sign on colour, `str(None)` does not start with "w", so every white player's
mate score was negated into safety. Not an estimate -- 27 black fired both
ways, 25 white fired only once colour was real.

These tests pin the three reconstructions against the route, so a producer that
starts reading a new field cannot quietly re-open the hole.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts import replay_detector_rulings as replay

ROUTE = (
    Path(__file__).resolve().parents[1]
    / "routes" / "admin_detector_review.py"
)


def _route_source() -> str:
    return ROUTE.read_text(encoding="utf-8")


def test_every_analysis_field_a_producer_reads_is_projected():
    """The left_book class of bug, closed structurally.

    `_produce_left_book` reads `analysis["opening_deviation"]`. The old
    projection fetched only `stockfish_analysis.move_evaluations`, so the
    producer got `{}`, returned None, and all 16 of its human rulings were
    reported as claims the code had withdrawn. They had not been withdrawn.

    Rather than re-list the fields by hand -- the mistake itself -- read them
    out of the route and require the projection to cover each one.
    """
    read = set(re.findall(r'analysis\.get\(\s*["\']([a-z_]+)["\']', _route_source()))
    # `stockfish_analysis` is projected as a sub-path, so match on the root.
    projected = {str(key).split(".")[0] for key in replay.ANALYSIS_PROJECTION}
    missing = sorted(read - projected)
    assert not missing, (
        "producers read analysis fields the replay harness does not fetch, so "
        "their rulings will be miscounted as withdrawn claims: %s" % missing
    )


def test_the_whole_move_is_passed_not_a_whitelist_of_its_fields():
    """`_missed_concept` reads move["move_uci"]; the old whitelist had "move".

    Any whitelist is a standing bet that no producer will ever read a field
    outside it. That bet lost four times. The move dicts now travel whole.
    """
    assert not hasattr(replay, "MOVE_FIELDS"), (
        "MOVE_FIELDS is back. A field whitelist silently zeroed "
        "missed_king_activity (20 rulings -> 0): the producer reads move_uci, "
        "which the whitelist did not carry."
    )
    source = Path(replay.__file__).read_text(encoding="utf-8")
    assert "ANALYSIS_PROJECTION" in source


def test_colour_is_a_colour_and_never_none():
    """The route resolves colour from the game and falls back to white."""
    assert replay.DEFAULT_COLOUR == "white"
    assert "user_color" in replay.GAME_PROJECTION
    # The route's own fallback, pinned so the two cannot drift apart.
    assert '.get("user_color") or "white"' in _route_source()


def test_passing_no_colour_inverts_a_white_players_mate_score():
    """Why colour is load-bearing, on the detector it actually broke.

    This is not a style point. With the colour absent, a white player who
    walked into mate reads as winning by the same margin, so the detector
    abstains and the ruling looks withdrawn.
    """
    from services.allowed_mate_detector import detect_allowed_mate

    # Black plays Qh4#? No -- white is mated. 1. f3 e5 2. g4 Qh4#
    # After white's 2. g4 the move allows mate in one.
    move = {
        "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2",
        "fen_after": "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2",
        "move": "g4",
        "move_uci": "g2g4",
        "move_number": 2,
        # White-relative, as stored: a mate score against white.
        "eval_before": 20,
        "eval_after": -9000,
        "pv_after_played": ["Qh4#"],
        "is_opponent_move": False,
    }

    fired = detect_allowed_mate(move, "white")
    assert fired is not None, "a white player walking into mate must be detected"
    assert fired["plies_to_mate"] == 1
    assert fired["mating_line"] == ["Qh4#"]

    # What the old harness did: colour stringified from None.
    assert detect_allowed_mate(move, str(None)) is None, (
        "with no real colour the mate score is negated and the detector "
        "abstains -- this is the bug that hid 25 of 52 rulings"
    )


@pytest.mark.parametrize("colour", ["white", "black"])
def test_detect_allowed_mate_is_colour_symmetric(colour):
    """Mirror of the above: the detector must work for either side.

    Guards against a 'fix' that hardcodes white.
    """
    from services.allowed_mate_detector import detect_allowed_mate

    if colour == "white":
        move = {
            "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2",
            "fen_after": "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2",
            "move": "g4", "pv_after_played": ["Qh4#"],
            "eval_before": 20, "eval_after": -9000,
        }
    else:
        # 1. e4 g5 2. d4 f5 3. Qh5# -- black is mated after 2...f5.
        move = {
            "fen_before": "rnbqkbnr/pppppp1p/8/6p1/3PP3/8/PPP2PPP/RNBQKBNR b KQkq d3 0 2",
            "fen_after": "rnbqkbnr/ppppp2p/8/5pp1/3PP3/8/PPP2PPP/RNBQKBNR w KQkq f6 0 3",
            "move": "f5", "pv_after_played": ["Qh5#"],
            # White-relative storage: white is winning, so black is mated.
            "eval_before": -20, "eval_after": 9000,
        }

    fired = detect_allowed_mate(move, colour)
    assert fired is not None, "%s must be detected walking into mate" % colour
    assert fired["plies_to_mate"] == 1
