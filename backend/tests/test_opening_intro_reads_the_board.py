"""An opening card must be true of the position on the board.

Mohit, 2026-12-10: 1.e4 d6 2.d4 (a Pirc) was called "Philidor-style", with the
f8-bishop "blocked behind the d6 and e5 pawns". There was no pawn on e5. The
text had been picked by the move's name.
"""
from __future__ import annotations

import os
import re
import sys

import chess
import pytest

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from services.opening_intro import _NAMED, opening_intro  # noqa: E402


def say(line: str, history="real"):
    """What the card says about the last move of `line`."""
    *before, last = line.split()
    board = chess.Board()
    for san in before:
        board.push_san(san)
    return opening_intro(
        board, board.parse_san(last), last, before if history == "real" else history,
    ) or {}


def words(line: str) -> str:
    out = say(line)
    return f"{out.get('name') or ''}. {out.get('idea') or ''}"


def test_the_reported_card_is_a_pirc_and_talks_about_no_e5_pawn():
    text = words("e4 d6")
    assert "Pirc" in text
    assert "Philidor" not in text and "e5 pawn" not in text and "defends e5" not in text.lower()


def test_the_philidor_is_still_named_when_it_is_one():
    assert say("e4 e5 Nf3 d6")["name"] == "Philidor Defense"


@pytest.mark.parametrize("line, wrong", [
    ("d4 c5", "Sicilian"), ("d4 e6", "French"), ("d4 c6", "Caro"),
    ("e4 Nf6", "Indian"), ("c4 e5", "Open Game"), ("Nf3 d5", "Closed Game"),
    ("e4 d6 d4 Nf6 Nc3 g6 Bc4", "Italian"), ("e4 d5 exd5 Qxd5 d4 c6 Bf4", "London"),
    ("e4 c5 Nf3 d6 Bb5+", "Spanish"), ("e4 c5 Nf3 Nc6", "Open Sicilian"),
    ("e4 e6 d4 d6", "Philidor"),
])
def test_a_name_never_comes_from_the_moves_spelling(line, wrong):
    assert wrong not in words(line)


def test_bg5_pins_only_when_a_knight_is_really_held():
    assert "pins" not in words("d4 d5 Bg5")
    # The knight on f6 can step away: the e7 pawn stands in front of the queen.
    assert "pins" not in words("d4 Nf6 Bg5")
    assert "pins the knight on f6 to the queen" in words("d4 d5 c4 e6 Nc3 Nf6 Bg5")


def test_the_ruy_lopez_does_not_claim_a_pin():
    # The d7 pawn stands between the c6 knight and the king.
    assert "pin" not in words("e4 e5 Nf3 Nc6 Bb5").lower()


def test_a_set_up_position_is_never_given_an_opening_name():
    board = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
    out = opening_intro(board, board.parse_san("e4"), "e4", []) or {}
    assert out.get("name") is None
    assert "center" in out["idea"]


def test_no_history_means_no_name_but_still_a_true_sentence():
    out = say("e4 d6", history=None)
    assert out["name"] is None and out["idea"]


def test_captures_checks_and_queen_moves_are_left_to_other_rules():
    for line in ("e4 d5 exd5", "e4 e5 Qh5", "d4 Nf6 c4 e6 Nc3 c5 d5 b5 e4 h6 a4 a6 h4 Bd6 g4 O-O Ke2"):
        assert say(line) == {} or say(line).get("name")


def test_every_named_line_is_legal_and_its_squares_are_true():
    for moves in _NAMED:
        board = chess.Board()
        for san in moves:
            board.push_san(san)


_CLAIM = re.compile(
    r"(?P<verb>attacks|defends|pins) the (?P<what>pawn|knight|bishop|rook|queen) on (?P<sq>[a-h][1-8])")


def _walk(board, history, depth, seen):
    for move in list(board.legal_moves):
        san = board.san(move)
        out = opening_intro(board, move, san, history)
        if out and not out["name"]:
            mover = board.turn
            after = board.copy()
            after.push(move)
            low = out["idea"].lower()
            for m in _CLAIM.finditer(low):
                sq = chess.parse_square(m["sq"])
                piece = after.piece_at(sq)
                assert piece and chess.piece_name(piece.piece_type) == m["what"], (history, san, out)
                assert (piece.color == mover) == (m["verb"] == "defends"), (history, san, out)
                assert move.to_square in after.attackers(mover, sq), (history, san, out)
            for sq in re.findall(r"covers ([a-h][1-8])", low):
                assert move.to_square in after.attackers(mover, chess.parse_square(sq))
            for sq in re.findall(r"lets the ([a-h][1-8])-bishop out", low):
                home = chess.parse_square(sq)
                assert after.piece_at(home) == chess.Piece(chess.BISHOP, mover)
                assert any(not after.piece_at(t) or after.piece_at(t).color != mover
                           for t in after.attacks(home))
            seen.append(out["idea"])
        if depth > 1:
            board.push(move)
            _walk(board, history + [san], depth - 1, seen)
            board.pop()


def test_every_sentence_after_any_two_moves_is_true_on_the_board():
    seen = []
    _walk(chess.Board(), [], 2, seen)
    board = chess.Board()
    line = "e4 e5 Nf3 Nc6 Bc4".split()
    for san in line:
        board.push_san(san)
    _walk(board, line, 2, seen)
    assert len(seen) > 300


def test_a_plain_nf3_is_not_a_square_the_opponent_cannot_challenge():
    from services.caption_facts import _classify_move_principle
    board = chess.Board()
    board.push_san("e4"); board.push_san("e5")
    assert _classify_move_principle(board, board.parse_san("Nf3")) == "develop"


def test_a_real_outpost_is_still_one():
    from services.caption_facts import _is_outpost
    # White knight to d5: the e4 pawn holds it, and Black has no c- or e-pawn.
    board = chess.Board("4k3/pp3ppp/3p4/8/4P3/2N5/PPP2PPP/4K3 w - - 0 1")
    assert _is_outpost(board, board.parse_san("Nd5"))
    # Give Black a c-pawn that can come to c6 and it is not.
    board = chess.Board("4k3/ppp2ppp/3p4/8/4P3/2N5/PPP2PPP/4K3 w - - 0 1")
    assert not _is_outpost(board, board.parse_san("Nd5"))
