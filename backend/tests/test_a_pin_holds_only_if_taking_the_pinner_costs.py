"""A pin, skewer or "lines up" card is said only when taking the piece that
makes it costs the taker material.

G-S01-26 move 10 read "Qxd8. Pins the rook on e8 to the king." The rook
takes the queen and nothing takes back: a queen trade, told as a pin. On
466 local games, 95 of 444 pin cards had the same fault. Every position
here is hand-built.
"""
import asyncio
import sys
from pathlib import Path

import chess
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import caption_pipeline, caption_rules  # noqa: E402
from services.caption_facts import extract_facts  # noqa: E402
from services.game_decryption_v5_service import generate_game_decryption_v5  # noqa: E402
from tests.test_card_reason import _NoRows  # noqa: E402

# Like G-S01-26 m10: the queen takes the queen on d8, which lines it up
# with the rook on e8 and the king on g8. Rxd8 takes back; nothing else.
QUEEN_TRADE = ("1. d4 d5 2. c4 dxc4 3. Nf3 Nf6 4. e3 e6 5. Bxc4 c5 6. O-O a6 "
               "7. dxc5 Bxc5 8. a3 O-O 9. b4 Ba7 10. Bb2 Re8 11. Qxd8 Rxd8 *")
# Bh6 "pins" the bishop on g7 against the rook on f8, but Bxh6 Qxh6 is a
# plain bishop trade.
BISHOP_OFFER = "1. e4 g6 2. d4 Bg7 3. Nc3 d6 4. Be3 Nf6 5. Qd2 O-O 6. Bh6 *"
# A real pin: the queen on d2 can take the bishop, but the a5 pawn takes
# the queen back.
REAL_PIN = "1. d4 a5 2. Qd3 e6 3. Qd2 Bb4 *"
# The pinned knight cannot take, but the a6 pawn can, and it wins a piece
# for a pawn.
THIRD_PIECE = "1. e4 a6 2. d4 e5 3. Nf3 d6 4. Nc3 Nc6 5. Bb5 *"


def _facts(pgn):
    board = chess.Board()
    moves = pgn.replace("*", "").split()
    sans = [m for m in moves if not m.endswith(".")]
    for san in sans[:-1]:
        board.push_san(san)
    return extract_facts(fen_before=board.fen(), played_san=sans[-1])


def _card(pgn, san, monkeypatch, distilled=False):
    monkeypatch.setattr(caption_pipeline, "_DISTILLED_CAPTIONS_ENABLED", distilled)
    cards = asyncio.run(generate_game_decryption_v5(
        pgn, "white", [], "u1", _NoRows(), game_id="g1",
        opponent_move_evaluations=[], persist_learning_side_effects=False,
        allow_llm_polish=False))
    return next(c for c in cards if c["move_san"] == san)


def _without_reply(pgn):
    return pgn.replace(" Rxd8 *", " *")


def test_a_capture_taken_back_evenly_is_said_as_the_trade(monkeypatch):
    f = _facts(_without_reply(QUEEN_TRADE))
    assert caption_rules._r03_trigger(f)
    assert caption_rules._r03_render(f).caption == "Qxd8 trades queens: Rxd8 takes back."
    card = _card(QUEEN_TRADE, "Qxd8", monkeypatch)
    assert "Pins" not in card["caption"]
    assert card["caption"] == "Qxd8 trades queens: Rxd8 takes back."


@pytest.mark.parametrize("distilled", [False, True])
def test_the_queen_trade_never_reads_as_a_pin_with_either_switch(monkeypatch, distilled):
    card = _card(QUEEN_TRADE, "Qxd8", monkeypatch, distilled)
    assert "pins" not in card["caption"].lower()


def test_a_quiet_move_whose_piece_is_traded_off_drops_the_pin(monkeypatch):
    f = _facts(BISHOP_OFFER)
    shape = caption_rules._r03_shapes(f)[0]
    move, swap = caption_rules._r03_take_back(f, shape)
    assert chess.Board(f["fen_after"]).san(move) == "Bxh6" and swap == 0
    assert not caption_rules._r03_trigger(f)
    card = _card(BISHOP_OFFER, "Bh6", monkeypatch)
    assert "pins" not in card["caption"].lower()


def test_a_real_pin_stays(monkeypatch):
    f = _facts(REAL_PIN)
    shape = caption_rules._r03_shapes(f)[0]
    move, swap = caption_rules._r03_take_back(f, shape)
    assert chess.Board(f["fen_after"]).san(move) == "Qxb4" and swap < 0
    card = _card(REAL_PIN, "Bb4", monkeypatch)
    assert card["caption"] == "Bb4. Pins the queen on d2 to the king."


def test_a_third_piece_that_takes_the_pinner_counts_too(monkeypatch):
    f = _facts(THIRD_PIECE)
    shape = caption_rules._r03_shapes(f)[0]
    assert shape["front_piece_square"] == "c6"
    move, swap = caption_rules._r03_take_back(f, shape)
    assert chess.Board(f["fen_after"]).san(move) == "axb5" and swap > 0
    assert not caption_rules._r03_trigger(f)
    card = _card(THIRD_PIECE, "Bb5", monkeypatch)
    assert "pins" not in card["caption"].lower()


def test_the_swap_count_lets_the_king_take_back_only_where_nothing_guards():
    # Black's rook takes the rook on e1. White's king on f1 takes back...
    open_square = chess.Board("8/8/8/8/8/5k2/4r3/4RK2 b - - 0 1")
    assert caption_rules.swap_for_taker(open_square, chess.Move.from_uci("e2e1")) == 0
    # ...unless Black's king on d2 guards e1: then the rook is simply won.
    guarded = chess.Board("8/8/8/8/8/8/3kr3/4RK2 b - - 0 1")
    assert caption_rules.swap_for_taker(guarded, chess.Move.from_uci("e2e1")) == 5


def test_a_pawn_that_takes_back_and_becomes_a_queen_is_counted():
    # Rd8 lines up the queen on c8 and the rook on a8. ...Qxd8 takes a rook,
    # cxd8=Q takes the queen and becomes one, Rxd8 takes that: Black ends a
    # queen down for a rook. Taking costs Black, so the line holds.
    b = chess.Board("r1q5/2P2pk1/8/8/8/8/5PPP/3R2K1 w - - 0 1")
    b.push_san("Rd8")
    assert caption_rules.swap_for_taker(b, b.parse_san("Qxd8")) < 0


def test_a_pawn_that_promotes_is_not_said_to_claim_space():
    # When the pin line gave way on G-S07-32 40.a8=Q, the next rule said
    # "You push the a-pawn, claiming a little space."
    from services.caption_fallback_tiers import tier23_caption
    fen = "6k1/P7/8/8/8/8/5PPP/6K1 w - - 0 1"
    facts = extract_facts(fen_before=fen, played_san="a8=Q+", mover_is_user=True)
    facts["is_check"] = False  # the sentence under test, not the check branch
    caption, rule = tier23_caption(facts)
    assert "space" not in caption
    assert (caption, rule) == ("You promote the a-pawn to a queen.", "R_TIER2_promotes")


def test_a_piece_that_can_be_traded_off_is_not_on_a_safe_spot(monkeypatch):
    # With the pin line gone, the distilled sentence said Bh6 went "to a
    # calm, safe spot". Black takes it with Bxh6.
    card = _card(BISHOP_OFFER, "Bh6", monkeypatch, distilled=True)
    assert "safe" not in card["caption"].lower()
    assert "pins" not in card["caption"].lower()


def test_a_capture_won_by_taking_back_again_says_so():
    # Bxd6 Bxd6 Qxd6 wins a pawn. It read "Bxd6 wins the pawn for the
    # bishop", as if a bishop had been given for it.
    from services.caption_templates import render_rule
    before = chess.Board("4k3/4b3/3p4/8/5B2/8/8/3QK3 w - - 0 1")
    after = before.copy()
    after.push_san("Bxd6")
    f = {"fen_before": before.fen(), "fen_after": after.fen(), "played_san": "Bxd6"}
    shape = {"attacker_square": "d6", "front_piece_type": "bishop", "front_piece_square": "e7",
             "rear_piece_type": "king", "rear_piece_square": "f8", "rear_piece_value_cp": 0}
    got = caption_rules._r03_trade(f, [shape])
    assert got is not None
    facts = dict(got[1], played_san="Bxd6", front_piece_type="bishop", rear_piece_type="king",
                 front_square="e7", rear_square="f8")
    assert got[1]["trade"] == "up_again"
    assert render_rule("R03_aligned_pieces", facts) == "Bxd6 wins a pawn: Bxd6 takes back, and Qxd6 takes again."


def test_a_capture_that_gives_the_queen_for_two_rooks_only_takes_a_rook():
    from services.caption_templates import render_rule
    before = chess.Board("6kb/8/8/8/q7/8/8/R2R2K1 b - - 0 1")
    after = before.copy()
    after.push_san("Qxa1")
    f = {"fen_before": before.fen(), "fen_after": after.fen(), "played_san": "Qxa1"}
    shape = {"attacker_square": "a1", "front_piece_type": "rook", "front_piece_square": "d1",
             "rear_piece_type": "king", "rear_piece_square": "g1", "rear_piece_value_cp": 0}
    got = caption_rules._r03_trade(f, [shape])
    facts = dict(got[1], played_san="Qxa1", front_piece_type="rook", rear_piece_type="king",
                 front_square="d1", rear_square="g1")
    assert got[1]["trade"] == "takes_again"
    assert render_rule("R03_aligned_pieces", facts) == "Qxa1 takes a rook: Rxa1 takes back, and Bxa1 takes again."
