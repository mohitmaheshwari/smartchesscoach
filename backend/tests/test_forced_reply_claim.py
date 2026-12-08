"""A question's premise is a chess claim. Verify it like any other.

2026-12-08. I wrote "after Rh8+, Kxh8 is forced -- it's his only legal move"
into a coaching question and the product owner caught it: the king also has Kg7
and Kf7. narrator_claim_verifier had _check_forcing_move (is OUR move forcing?)
but nothing that asked whether the OPPONENT's answer is the only legal one, so
the false premise would have shipped past every gate.

Run: python3 -m pytest backend/tests/test_forced_reply_claim.py
"""
import os
import sys

import chess

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.narrator_claim_verifier import (  # noqa: E402
    _check_forced_reply,
    verify_caption,
)

# The position the error was made on: Mohit's game, white to move at move 17.
THREE_REPLIES = "r1b2rk1/ppp1n3/4p1p1/5nQR/2B1q3/2P5/PBPP1PP1/2KR4 w - - 1 17"
# Ra8+ leaves the king exactly one square (h7); g7 is his own pawn.
ONE_REPLY = "7k/6p1/7p/8/8/8/8/R6K w - - 0 1"
# Ra8 is back-rank mate: nothing to reply with at all.
NO_REPLY = "6k1/5ppp/8/8/8/8/8/R5RK w - - 0 1"


def _facts(fen, played="Rh8+", best=None):
    return {
        "fen_before": fen,
        "move_san": played,
        "played_san": played,
        "best_move_san": best or played,
        "is_user_move": True,
    }


def test_board_truth_is_three_replies_not_one():
    """Independent enumeration, so the test does not trust the verifier."""
    board = chess.Board(THREE_REPLIES)
    board.push_san("Rh8+")
    assert sorted(board.san(m) for m in board.legal_moves) == ["Kf7", "Kg7", "Kxh8"]


def test_rejects_the_claim_i_actually_made():
    caption = "After Rh8+, Kxh8 is forced — it's his only legal move."
    out = _check_forced_reply(caption, _facts(THREE_REPLIES))
    assert len(out) == 1, out
    assert out[0]["check"] == "forced_reply"
    detail = out[0]["detail"]
    assert "3 legal replies" in detail
    for san in ("Kf7", "Kg7", "Kxh8"):
        assert san in detail, detail


def test_rejects_no_choice_wording():
    for caption in (
        "Play Rh8+ and your opponent has no choice.",
        "Rh8+ forces a forced reply on h8.",
        "After Rh8+ he is forced to take.",
        "Rh8+ and he must take back.",
        "His only move after Rh8+ is Kxh8.",
    ):
        assert _check_forced_reply(caption, _facts(THREE_REPLIES)), caption


def test_passes_when_the_reply_really_is_the_only_one():
    board = chess.Board(ONE_REPLY)
    board.push_san("Ra8+")
    assert board.legal_moves.count() == 1  # control: the premise is true here
    caption = "Ra8+ and Kh7 is his only legal move."
    assert _check_forced_reply(caption, _facts(ONE_REPLY, played="Ra8+")) == []


def test_mate_is_reported_as_mate_not_as_a_forced_reply():
    board = chess.Board(NO_REPLY)
    board.push_san("Ra8#")
    assert board.is_checkmate()  # control
    caption = "Ra8 and his only legal move is Kh7."
    out = _check_forced_reply(caption, _facts(NO_REPLY, played="Ra8#"))
    assert len(out) == 1, out
    assert "checkmate" in out[0]["detail"]


def test_silent_without_a_forcedness_claim():
    caption = "Rh8+ gives check and picks up the rook on h8."
    assert _check_forced_reply(caption, _facts(THREE_REPLIES)) == []


def test_a_forced_win_is_not_a_forced_reply():
    """'the win is forced' is a mate claim; _check_mate owns it, not this check."""
    caption = "Rh8+ and the win is forced."
    assert _check_forced_reply(caption, _facts(THREE_REPLIES)) == []


def test_only_good_move_wording_is_allowed():
    """A coach may say one reply is the only GOOD one. That is not a legality claim."""
    caption = "After Rh8+, Kxh8 is the only reply that holds the material."
    assert _check_forced_reply(caption, _facts(THREE_REPLIES)) == []


# Both of these are real stored rows, found by scanning 8,446 strings across
# seven caption collections in prod on 2026-12-08. They were the only two hits
# with a FEN, and they must land on opposite sides of the check.
STORED_FALSE = "8/4k3/1Q2P3/1pp2p1p/4bB2/2P1P2P/PR4PK/3r1q2 w - - 5 40"
STORED_CONDITIONAL = "r3k2N/p2qb1p1/1p3n1p/1P6/3B4/P1NP4/2P2P1P/R2QK3 w Qq - 1 18"


def test_catches_a_false_claim_already_in_the_gold_corpus():
    """gold_captions: 'Black is forced to take with Kxe6'. Black has five replies."""
    board = chess.Board(STORED_FALSE)
    board.push_san("Qxc5+")
    assert sorted(board.san(m) for m in board.legal_moves) == [
        "Kd8", "Ke8", "Kf6", "Kxe6", "Rd6"]  # control: enumerated, not assumed
    caption = ("Black is forced to take with Kxe6, but Bg5+ first wins the bishop "
               "on e4 and pushes your e6 pawn to queen, so check before grabbing. "
               "When a check improves your position, play it first and capture second.")
    out = _check_forced_reply(caption, _facts(STORED_FALSE, played="Qxc5+", best="Bg5+"))
    assert len(out) == 1, out
    # Bg5+ leaves two replies and Qxc5+ five, so the charitable reading is Bg5+.
    assert "Bg5+" in out[0]["detail"], out[0]["detail"]
    assert "2 legal replies" in out[0]["detail"], out[0]["detail"]


def test_a_conditional_maxim_is_not_a_claim_about_this_position():
    """authored_caption_overrides: a shipped override the first version rejected."""
    caption = ("Your bishop is under attack, but instead of defending it, you create "
               "an even bigger threat by attacking the rook. Sometimes the best "
               "defense is an active counterattack. If your opponent is forced to "
               "respond to your threat, you gain the time you need.")
    assert _check_forced_reply(caption, _facts(STORED_CONDITIONAL, played="Qf3")) == []


def test_the_guard_is_scoped_to_the_sentence():
    """A conditional in a LATER sentence must not excuse an earlier false claim."""
    caption = ("After Rh8+ his only legal move is Kxh8. If you see a check, play it.")
    assert _check_forced_reply(caption, _facts(THREE_REPLIES)), "guard leaked backwards"


def test_wired_into_strict_v2_but_not_into_deployed_v1():
    caption = "After Rh8+, Kxh8 is forced — it's his only legal move."
    facts = _facts(THREE_REPLIES)
    strict = [v for v in verify_caption(caption, facts, strict_v2=True)
              if v["check"] == "forced_reply"]
    assert len(strict) == 1, strict
    v1 = [v for v in verify_caption(caption, facts) if v["check"] == "forced_reply"]
    assert v1 == []  # V1 stays byte-compatible


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"PASS {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
    print(f"\n{failures} failure(s)")
    sys.exit(1 if failures else 0)


def test_the_past_tense_is_the_same_claim():
    """"Kxh8 was forced" is exactly as false as "Kxh8 is forced".

    The pattern only had the present tense, so a coach writing about a move the
    student already played -- the usual case in a game review -- could assert a
    forced reply and ship it. Found 2026-12-08 when a test that scripted the
    false claim twice watched the second one pass.
    """
    facts = {"fen_before": THREE_REPLIES, "move_san": "Rh8+"}
    for text in ("Kxh8 was forced.",
                 "Kxh8 was still forced there.",
                 "He was forced to take it.",
                 "He had to take it."):
        assert verify_caption(text, facts, strict_v2=True), f"missed: {text!r}"

    # And the single-reply position still passes in the past tense.
    ok = {"fen_before": ONE_REPLY, "move_san": "Ra8+"}
    assert verify_caption("Kg7 was forced.", ok, strict_v2=True) == []
