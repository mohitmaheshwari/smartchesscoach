"""The end screen names a discovered attack only when it proved one.

The tester's end screen said "Move 5. Ng5 (blunder): Opponent can now
execute a discovered attack with their pawn". The answer to Ng5 was hxg5,
which simply takes the knight -- and the in-game card had said exactly that
(report_2026-12-14, item b). The detector returned the first line any legal
move of the opponent's happened to unveil, having asked nothing about
whether playing it won anything, or whether a plain capture won more.

The position is the tester's own, from r75_pwc2_game_log.txt move 5.
"""
import sys
from pathlib import Path

import chess

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from mistake_classifier import (  # noqa: E402
    detect_walked_into_discovered_attack,
    find_discovered_attacks,
)

# r75_pwc2_game_log.txt: "my move 5: Ng5 [DELIBERATE BLUNDER]".
TESTER_FEN = "rnbqkbnr/1pppppp1/p6p/8/3PP3/2N2N2/PPP2PPP/R1BQKB1R w - - 0 20"

# ...Qb7?? and Nd6+ comes with check from the rook on e1, after which the
# queen on b7 falls: a discovered attack that really is the reason.
REAL_FEN = "2q1k3/p5pp/8/8/4N3/8/PP4PP/4R1K1 b - - 0 1"

# The same shape with a knight as the victim. Used for the rendered sentence
# because on REAL_FEN an earlier rule in classify_mistake claims the move
# first (it calls ...Qb7 an executed skewer, which is its own problem and not
# this one's).
KNIGHT_FEN = "3nk3/p5pp/8/8/4N3/8/PP4PP/4R1K1 b - - 0 1"


def _after(fen, san):
    before = chess.Board(fen)
    move = before.parse_san(san)
    after = before.copy()
    after.push(move)
    return before, after, move


def test_the_testers_knight_was_simply_taken():
    _before, after, _move = _after(TESTER_FEN, "Ng5")
    assert after.is_legal(after.parse_san("hxg5")), "hxg5 takes the knight"


def test_the_old_detector_had_something_to_offer_here():
    """Without this the test below would pass for the wrong reason."""
    _before, after, _move = _after(TESTER_FEN, "Ng5")
    raw = []
    for reply in after.legal_moves:
        raw += find_discovered_attacks(after, chess.BLACK, reply)
    assert raw, "the unveiled lines the old code picked its answer from"
    assert all(not d["is_discovered_check"] for d in raw), (
        "none of them was forcing, which is the point"
    )
    assert any(d["moving_piece"]["piece"] == "pawn" for d in raw), (
        "and one was a pawn -- which is the sentence the tester read"
    )


def test_nothing_is_claimed_on_the_testers_position():
    before, after, move = _after(TESTER_FEN, "Ng5")
    assert detect_walked_into_discovered_attack(
        before, after, move, chess.WHITE) is None


def test_a_discovered_check_that_wins_a_queen_is_still_named():
    before, after, move = _after(REAL_FEN, "Qb7")
    found = detect_walked_into_discovered_attack(before, after, move, chess.BLACK)
    assert found, "a forcing discovered attack must still be reported"
    assert found["is_discovered_check"]
    assert found["wins_piece"] == "queen"
    assert found["wins_square"] == "b7"
    assert found["wins_centipawns"] >= 500


def test_it_picks_the_line_that_wins_most_not_the_first_one_generated():
    """The old comment said "the most dangerous one"; the list was in move
    generator order, because the caller built it by extending per move."""
    before, after, move = _after(REAL_FEN, "Qb7")
    found = detect_walked_into_discovered_attack(before, after, move, chess.BLACK)
    assert found["move_san"] == "Nd6+", found["move_san"]


def test_the_sentence_the_student_reads_names_the_piece_and_the_square():
    """Through the real classifier, not the detector alone."""
    from mistake_classifier import classify_mistake

    before, after, _move = _after(KNIGHT_FEN, "Nb7")
    classified = classify_mistake(
        fen_before=before.fen(),
        fen_after=after.fen(),
        move_played="Nb7",
        best_move="Nc6",
        eval_before=0,
        eval_after=300,      # centipawns, from White's side, as callers pass
        user_color="black",
        move_number=1,
    )
    assert classified.mistake_type.value == "walked_into_discovered_attack", (
        classified.mistake_type.value
    )
    reason = (classified.pattern_details or {}).get("reason") or ""
    assert "Nd6+" in reason, reason
    assert "knight on b7" in reason, reason
    assert "execute a discovered attack" not in reason, reason


def test_the_old_wording_is_gone_from_the_source():
    source = (HERE / "mistake_classifier.py").read_text(encoding="utf-8", errors="replace")
    assert "can now execute a discovered attack with their" not in source
