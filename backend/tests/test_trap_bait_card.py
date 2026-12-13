"""The move that takes a named trap's bait says so: which trap, what the
answer attacks, how the line ends, what this game then did, and for the
student who took it, the safe reply for next time.

Before this, the student taking the Blackburne Shilling bait read "Nxe5 lets
Qg5 attack the knight on e5" with no trap named, and the opponent taking the
student's bait read "White takes the pawn - a natural but losing move!".
"""
import chess

from services.caption_config import MAX_CAPTION_WORDS
from services.caption_pipeline import update_trap_recognition_state
from services.caption_templates import dispatch_promotion
from services.narrator_claim_verifier import verify_caption
from services.trap_recognition import _load_traps, trap_outcome

BLACKBURNE = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Nd4"]
LINE_AFTER_GRAB = ["Qg5", "Nxf7", "Qxg2", "Rf1", "Qxe4+", "Be2", "Nf3#"]


def bait_card(setup, grab, user_took_it, game_after, cp_loss=200):
    board = chess.Board()
    for san in setup:
        board.push_san(san)
    grabber = "white" if board.turn else "black"
    user_color = grabber if user_took_it else ("black" if grabber == "white" else "white")
    _, active, by_user, cursor = update_trap_recognition_state(
        played_san_so_far=list(setup), move_san=setup[-1], is_user=not user_took_it,
        user_color=user_color, full_move_number=len(setup) // 2, active_trap=None,
        active_trap_setup_completed_by_user=False, active_trap_step_cursor=0)
    rec, *_ = update_trap_recognition_state(
        played_san_so_far=list(setup) + [grab], move_san=grab, is_user=user_took_it,
        user_color=user_color, full_move_number=len(setup) // 2 + 1, active_trap=active,
        active_trap_setup_completed_by_user=by_user, active_trap_step_cursor=cursor)
    rec["outcome"] = trap_outcome(rec["trap"], rec["grab_ply"], game_after)
    facts = {
        "move_san": grab, "is_user": user_took_it, "cp_loss": cp_loss, "trap_record": rec,
        "trap_name": rec["name"], "trap_description": rec["description"],
        "this_move_by_user": user_took_it, "trap_name_slug": rec["name"].lower().replace(" ", "_"),
        "trap_user_is_victim": rec["user_is_victim"], "caption_empty": False,
        "trap_next_expected_move": rec["next_expected_move"], "trap_step_label": rec["step_label"],
        "trap_outcome_kind": (rec["outcome"] or {}).get("kind") or "",
        "trap_outcome_move": (rec["outcome"] or {}).get("move") or "",
        **{f"trap_{k}": v for k, v in (rec["lesson"] or {}).items()}}
    text, source = dispatch_promotion(facts)
    fen_before = board.fen()
    board.push_san(grab)
    violations = verify_caption(text, {
        "move_san": grab, "fen_before": fen_before, "fen_after": board.fen(),
        "is_user_move": user_took_it, "moving_piece_color": grabber, "cp_loss": cp_loss,
        "eval_before_cp": 0, "eval_after_cp": 0, "best_move_san": None,
        "pv_after_played": [], "pv_after_best": [],
        "trap_line_mate": bool((rec["lesson"] or {}).get("ends_in_mate"))}, strict_v2=True)
    return text, source, violations


def test_what_the_game_did_after_the_grab():
    trap = {"trap_line": ["Nxe5"] + LINE_AFTER_GRAB}
    assert trap_outcome(trap, 7, LINE_AFTER_GRAB) == {"kind": "mate", "move": 7}
    assert trap_outcome(trap, 7, LINE_AFTER_GRAB + ["Kd1"]) == {"kind": "whole", "move": 7}
    assert trap_outcome(trap, 7, ["Qg5", "Nxf7", "Qxg2", "Ke2"]) == {"kind": "partial", "move": 5}
    assert trap_outcome(trap, 7, ["Nf6"]) == {"kind": "missed"}
    assert trap_outcome(trap, 7, None) is None        # a game still being played


def test_the_student_who_takes_the_bait_hears_the_trap_and_next_time():
    text, source, violations = bait_card(BLACKBURNE, "Nxe5", True, LINE_AFTER_GRAB)
    assert source == "R_PROMOTED_trap_bait:blackburne_shilling_gambit"
    assert text == (
        "Nxe5 takes the bait in the Blackburne Shilling Gambit: the pawn that was on e5, "
        "left unguarded on purpose. The answer is Qg5, which attacks that knight and your "
        "pawn on g2. Your game went all the way down the trap line, to checkmate on move 7. "
        "Next time, take the knight with Nxd4 or castle.")
    assert violations == []


def test_an_opponent_who_misses_the_answer_is_named():
    text, _, violations = bait_card(BLACKBURNE, "Nxe5", True, ["Nf6", "Nxc6"])
    assert "This time your opponent missed Qg5." in text
    assert "the trap's checkmate" in text and violations == []


def test_the_opponent_taking_the_students_bait_gets_the_setter_card():
    text, _, violations = bait_card(BLACKBURNE, "Nxe5", False, LINE_AFTER_GRAB)
    assert text.startswith("Nxe5 takes your bait in the Blackburne Shilling Gambit")
    assert text.endswith("You played the trap all the way to checkmate on move 7.")
    assert "Next time" not in text and violations == []


def test_live_play_leaves_out_what_has_not_happened():
    text, _, violations = bait_card(BLACKBURNE, "Nxe5", True, None)
    assert "Your game" not in text and "missed" not in text
    assert text.endswith("Next time, take the knight with Nxd4 or castle.") and violations == []


def test_a_grab_that_costs_nothing_is_not_called_taking_the_bait():
    text, source, _ = bait_card(BLACKBURNE, "Nxe5", True, LINE_AFTER_GRAB, cp_loss=20)
    assert not str(source).startswith("R_PROMOTED_trap_bait")


def test_every_trap_with_a_proved_bait_both_sides_every_outcome():
    seen = set()
    for trap in _load_traps():
        setup, line = trap["setup_moves"], trap["trap_line"]
        rest = line[1:]
        for user_took_it in (True, False):
            for after in (rest, rest[:2] + ["a3"], ["h3"], None):
                try:
                    text, source, violations = bait_card(setup, line[0], user_took_it, after)
                except (ValueError, TypeError, KeyError):
                    break
                if not str(source).startswith("R_PROMOTED_trap_bait"):
                    break
                seen.add((trap["name"], user_took_it))
                assert violations == [], (text, violations)
                assert len(text.split()) <= MAX_CAPTION_WORDS, text
    assert len(seen) >= 12, seen
