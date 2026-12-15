"""The tester's R141 review cards: words, badge and trade agree."""
import json

import chess

from services.caption_fallback_tiers import _trade_named
from services.caption_pipeline import describe_line_steps


def _variants(name):
    return json.load(open(f"data/captions/{name}", encoding="utf8"))


def test_an_even_trade_is_named_as_a_trade():
    # e173738a 6...Be6: "runs into Nxe6, taking your bishop", then fxe6.
    facts = {"fen_before": "rn2kbnr/ppp2ppp/3p4/4p1N1/2B1P1b1/8/PPPP1PPP/RNBQK2R b KQkq - 0 1",
             "played_san": "Be6", "pv_after_played": ["Nxe6", "fxe6"], "mover_is_user": True}
    assert chess.Board(facts["fen_before"]).is_valid()
    assert _trade_named(facts, "Nxe6") == "it lets Nxe6 trade their knight for your bishop"


def test_a_piece_not_taken_back_is_not_a_trade():
    facts = {"fen_before": "rn2kbnr/ppp2ppp/3p4/4p1N1/2B1P1b1/8/PPPP1PPP/RNBQK2R b KQkq - 0 1",
             "played_san": "Be6", "pv_after_played": ["Nxe6", "Nf6"], "mover_is_user": True}
    assert _trade_named(facts, "Nxe6") == ""


def test_a_real_mistake_while_losing_is_called_a_mistake():
    # e173738a 13...N8c6: badged Mistake, words "doesn't change much here".
    for name, key in (("R12_blunder.json", "user_losing_position_mistake"),
                      ("R_PROMOTED_basic_mistake.json", "with_losing_position_mistake")):
        data = json.dumps(_variants(name))
        assert key in data
        assert "was a mistake, though you were already losing" in data


def test_a_capture_says_nothing_can_take_back_when_true():
    steps = describe_line_steps("7k/5r2/8/8/2B5/8/8/6K1 w - - 0 1", "Bxf7", [])
    assert steps[0]["text"] == "Bishop takes the rook on f7, and nothing can take it back."
    steps = describe_line_steps("6k1/5r2/8/8/2B5/8/8/6K1 w - - 0 1", "Bxf7+", ["Kxf7"])
    assert "nothing can take" not in steps[0]["text"]
