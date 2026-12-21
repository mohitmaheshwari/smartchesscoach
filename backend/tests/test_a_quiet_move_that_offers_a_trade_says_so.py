"""A quiet move the other side can answer with an even trade is an offer to
trade, not "a calm move that keeps your position solid" (R158 review: 28
cards, e.g. ...Bh6 with a bishop on g7). Hand-built positions only."""
import io
import os
import sys

import chess
import chess.pgn

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.caption_fallback_tiers import tier23_caption
from services.caption_rules import trade_offer


def after(pgn):
    return chess.pgn.read_game(io.StringIO(pgn)).end().board().fen()


# White to play Bh6 against the bishop on g7; the queen on d2 takes back.
BH6 = after("1. e4 g6 2. d4 Bg7 3. Nc3 d6 4. Be3 Nf6 5. Qd2 O-O *")
# Be4 (from h1) walks into the f6 knight; the d3 pawn takes back: bishop for knight.
BE4 = "4k3/8/5n2/8/8/3P4/8/4K2B w - - 0 1"


def card(fen, san, cp=0, user=True):
    return tier23_caption({"fen_before": fen, "played_san": san, "mover_cp_loss": cp,
                           "mover_is_user": user, "piece_type": "bishop"})


def test_a_bishop_against_a_bishop_offers_a_bishop_trade():
    assert trade_offer(BH6, "Bh6") == {"moved_piece": "bishop", "taker_piece": "bishop",
                                       "take_san": "Bxh6", "retake_san": "Qxh6"}
    assert card(BH6, "Bh6") == ("Bh6 offers a bishop trade: if Bxh6, Qxh6 takes back.",
                                "R_TIER3_trade_offer")


def test_different_pieces_of_the_same_worth_are_named_both():
    text, rule = card(BE4, "Be4")
    assert text == "Be4 offers to trade the bishop for the knight: if Nxe4, dxe4 takes back."
    assert rule == "R_TIER3_trade_offer"


def test_no_take_back_is_no_offer():
    # Without the d3 pawn the bishop just hangs: that is never an offer.
    assert trade_offer("4k3/8/5n2/8/8/8/8/4K2B w - - 0 1", "Be4") is None


def test_a_take_that_wins_is_no_offer():
    # A pawn can take the bishop: the other side wins material.
    assert trade_offer("4k3/8/8/5p2/8/3P4/8/4K2B w - - 0 1", "Be4") is None


def test_a_capture_a_pawn_move_and_a_king_move_are_not_offers():
    assert trade_offer(BH6, "e5") is None
    assert trade_offer("4k3/8/8/8/8/8/8/4K3 w - - 0 1", "Kd2") is None
    assert trade_offer("4k3/8/5n2/8/4p3/3P4/8/4K2B w - - 0 1", "Bxe4") is None


def test_a_quiet_move_with_no_trade_stays_calm():
    text, rule = card("4k3/8/8/8/8/8/2B5/4K3 w - - 0 1", "Bd3")
    assert rule == "R_TIER3_calm" and text.startswith("A calm move")


def test_a_move_the_engine_faults_is_never_offered_as_calm_or_trade():
    _, rule = card(BH6, "Bh6", cp=300)
    assert rule not in ("R_TIER3_trade_offer", "R_TIER3_calm")


def test_an_unreadable_board_falls_back_to_calm():
    assert trade_offer(None, "Bh6") is None
    assert trade_offer(BH6, "Zz9") is None
    assert card("not a fen", "Bh6")[1] == "R_TIER3_calm"


def test_the_trade_sentence_unlocks_no_tactic_tag():
    # An even swap wins and loses nothing, so "takes back" is not about material.
    from services.card_reason import allowed_topics, subjects
    assert subjects("Bh6 offers a bishop trade: if Bxh6, Qxh6 takes back.") == set()
    assert allowed_topics("Be4 offers to trade the bishop for the knight: if Nxe4, dxe4 takes back.") == []
    # Anything else on the card still counts.
    assert "piece_safety" in allowed_topics(
        "Bh6 offers a bishop trade: if Bxh6, Qxh6 takes back. It leaves the knight on c3 hanging.")


def test_a_decided_game_keeps_the_sentence_when_the_move_was_the_best_one():
    # The gate drops "X was better" in a decided game. When the move played IS
    # the best move, a sentence naming it is about the move, not a better one.
    from services.caption_pipeline import CrossMoveState, MoveInputs, build_move_teaching_decision
    d = build_move_teaching_decision(MoveInputs(
        fen_before=BH6, played_san="Bh6", mover_is_user=False, mover_is_white=True,
        user_color="black", full_move_number=6, move_history_san=[],
        best_move_san="Bh6", best_move_uci="e3h6", eval_before_cp=900, eval_after_cp=899,
        cp_loss=1, opp_cp_loss=0, pv_after_played=[], pv_after_best=[]), CrossMoveState())
    assert d.text.caption == "Bh6 offers a bishop trade: if Bxh6, Qxh6 takes back.", d.text.caption
    assert "DECIDED_SILENT" not in (d.text.rule_name or "")
