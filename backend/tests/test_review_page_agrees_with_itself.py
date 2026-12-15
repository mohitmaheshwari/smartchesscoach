"""Faults found reading five whole games on the phone review, 2026-12-10.

Each one put two statements on one page that could not both be true.
"""
import chess

from blunder_intelligence_service import infer_mistake_type_from_eval
from services.game_ledger import build_ledger
from services.game_story_plan import event_text
from services.game_summary_service import build_move_scoreboard


def _ledger(row, color, observation=None):
    return build_ledger(move_evaluations=[row], user_color=color, outcome="win",
                        observations=[observation] if observation else [])


def test_the_mate_you_delivered_is_not_a_mate_you_missed():
    """"Nc7# would have started a forced mate. You played Nc7# instead.\""""
    row = {"move": "Nc7#", "move_number": 21, "best_move": "Nc7#", "cp_loss": 0,
           "fen_before": "k6r/pp3ppp/8/1N1p1b2/1Q1P4/4B3/PPP2PnP/2KR3R w - - 0 21",
           "eval_before": 9990, "eval_after": 10000, "mate_info": {"before": 1, "after": 0}}
    assert not [e for e in _ledger(row, "white")["events"] if e["kind"] == "missed_mate"]


def test_a_missed_mate_in_one_is_called_checkmate():
    e = {"kind": "missed_mate", "san": "Nd6", "evidence": {"best": "Nc7#"}}
    assert event_text(e, {}) == "Nc7# was checkmate. You played Nd6 instead."


def test_a_move_that_walked_into_mate_is_not_the_best_move_of_the_game():
    """Stored as best, no cost: both scores were capped. The card says blunder."""
    board = chess.Board("4r3/p2p1k1p/1p6/3p3p/4bp2/8/q3BP1P/2R1K1R1 b - - 0 29")
    move = next(iter(board.legal_moves))
    row = {"move": board.san(move), "move_number": 29, "best_move": board.san(move), "cp_loss": 0,
           "fen_before": board.fen(), "eval_before": 1261, "eval_after": 9960,
           "evaluation": "best", "mate_info": {"before": None, "after": 4}}
    obs = {"move_number": 29, "move_san": row["move"], "found_best_in_critical": True}
    assert not [e for e in _ledger(row, "black", obs)["events"] if e["kind"] == "your_good_move"]
    held = {**row, "eval_after": 1261, "mate_info": None}
    assert [e for e in _ledger(held, "black", obs)["events"] if e["kind"] == "your_good_move"]


def test_a_threat_to_the_king_needs_at_least_a_check():
    e = {"kind": "your_mistake", "side": "you", "san": "g5", "move_number": 7, "punished": False,
         "decisive": True, "label": "ignored_king_attack",
         "danger": {"kind": "chance", "reply": "d3"}, "evidence": {"their_reply": "fxg5"}}
    names = {(7, "g5"): "Missed a threat to your king"}
    assert event_text(e, names) == ("g5 gave them a big chance. d3 was strong for them, "
                                    "but they played fxg5.")
    e["danger"]["reply"] = "Qh5+"
    assert event_text(e, names).startswith("g5: Missed a threat to your king.")


def _mv(san, severity, **more):
    return {"move_number": 5, "move_san": san, "severity": severity, "is_user_move": True,
            "phase": "middlegame", "plan": {}, **more}


def test_the_serious_tier_is_counted_as_the_mistake_the_card_calls_it():
    out = build_move_scoreboard([_mv("Nd6", "serious", decisiveness_changed=True)])
    assert out["you"]["mistake"] == 1 and out["moments"][0]["severity"] == "mistake"


def test_the_list_uses_the_word_on_the_card():
    out = build_move_scoreboard([_mv("Rxc5", "blunder", caption_severity_word="mistake",
                                     decisiveness_changed=True)])
    assert out["moments"][0]["severity"] == "mistake"
    out = build_move_scoreboard([_mv("Qxc6", "mistake", severity_practical="good",
                                     decisiveness_changed=True)])
    assert out["moments"] == []


def test_black_is_not_ahead_when_white_is():
    """"You lose focus after gaining advantage", to a player losing since move four."""
    row = {"move_number": 22, "cp_loss": 900, "eval_before": 712, "eval_after": 1612,
           "fen_before": "r1b3k1/pp1p3p/8/2Bp2pB/5p2/2qP4/P4PPP/2RQ1K1R b - - 1 22"}
    assert infer_mistake_type_from_eval(row) == "material_blunder"
    assert infer_mistake_type_from_eval({**row, "eval_before": -712, "eval_after": 200}) == "blunder_when_ahead"


def test_the_list_is_in_the_order_the_moves_were_played():
    """The student is Black: 5.d3 comes before 5...Nd6, which answered it."""
    theirs = {**_mv("d3", "opp_blunder"), "is_user_move": False}
    out = build_move_scoreboard([theirs, _mv("Nd6", "blunder")])
    assert [m["move_san"] for m in out["moments"]] == ["d3", "Nd6"]


def test_a_mate_allowed_once_in_a_lost_game_is_not_why_it_was_lost():
    from services.game_coach_summary import compute_game_summary

    fen = "5rk1/4bppp/P7/8/4q3/6P1/3n1PKP/5R2 w - - 3 29"
    quiet = {"cp_loss": 0, "best_move": "h4", "is_opponent_move": False, "fen_before": fen}
    moves = [{**quiet, "move": "Nxe5", "move_number": 15, "cp_loss": 240, "eval_before": 352,
              "eval_after": 112},
             {**quiet, "move": "Qa4+", "move_number": 22, "cp_loss": 389, "eval_before": -430,
              "eval_after": -814},
             {**quiet, "move": "Kg1", "move_number": 29, "cp_loss": 900, "eval_before": -991,
              "eval_after": -9950, "mate_info": {"before": None, "after": -4}},
             {**quiet, "move": "a7", "move_number": 30, "eval_before": -9940,
              "eval_after": -9940, "mate_info": {"before": -4, "after": -3}}]
    out = compute_game_summary(moves, "0-1", "white", "", termination="resignation")
    assert out["diagnosis"] != "MATE_BLIND", out


def test_the_piece_lost_is_read_off_the_board():
    from services.game_coach_summary import _hung_piece

    # The better move was a bishop's; what went was the queen. The rook on c5
    # was not hung: 17.Bxa8 wins a rook straight back, and the whole stored
    # line has to leave a piece lost (services/line_balance.py).
    assert _hung_piece({"fen_before": "r2qk2r/4bppp/5n2/1Rp1n3/8/P2P2P1/4PPBP/2BQ1RK1 w kq - 0 16",
                        "san": "Rxc5", "best_move": "Bf4",
                        "pv_after_played": ["Bxc5", "Bxa8", "Qxa8", "d4", "Bd6", "dxe5",
                                            "Bxe5", "Qb3", "O-O"]}) == ""
    assert _hung_piece({"fen_before": "q3k2r/4bppp/6n1/8/3PP3/P5P1/5P1P/3Q1RK1 w k - 1 22",
                        "san": "Qa4+", "best_move": "h4",
                        "pv_after_played": ["Qxa4", "Re1", "O-O", "h4", "h5", "Rb1", "Kh8",
                                            "Kg2", "Qxd4", "Rb5", "Qxe4+", "Kg1"]}) == "your queen"
    # Walking into mate loses no piece, and an unknown line claims nothing.
    assert _hung_piece({"fen_before": "5rk1/4bppp/P7/8/4q3/6P1/3n1PKP/5R2 w - - 3 29",
                        "san": "Kg1", "best_move": "f3", "pv_after_played": ["Nf3+", "Kh1"]}) == ""
    assert _hung_piece({"san": "Kg1", "best_move": "f3"}) == ""
