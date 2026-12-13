"""A trap card says what the bait is, what taking it runs into, how the
trap's line ends, the safe replies, and what setting it costs.

Mohit, game ecc9c3b1 (2026-12-13): "nd4 is an inaccuracy but a known trap,
black shows its pawn is undefended so white can fall for it, the caption
should teach it well." The card said it was "a cunning trap where Black
sacrifices a pawn to deliver checkmate!", and the final check then threw
that out for its mate word and left "Nf6 was stronger".
"""
import chess

from services.caption_pipeline import update_trap_recognition_state
from services.caption_templates import dispatch_promotion
from services.narrator_claim_verifier import verify_caption
from services.trap_recognition import detect_trap_setup, trap_lesson

SETUP = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Nd4"]


def card(user_color, by_user, cp_loss=87):
    rec, *_ = update_trap_recognition_state(
        played_san_so_far=SETUP, move_san="Nd4", is_user=by_user, user_color=user_color,
        full_move_number=3, active_trap=None, active_trap_setup_completed_by_user=False,
        active_trap_step_cursor=0)
    facts = {"move_san": "Nd4", "is_user": by_user, "cp_loss": cp_loss, "trap_record": rec,
             "trap_name": rec["name"], "trap_description": rec["description"],
             "this_move_by_user": by_user, "trap_name_slug": "blackburne_shilling_gambit",
             "trap_user_is_victim": rec["user_is_victim"], "caption_empty": False,
             "trap_next_expected_move": rec["next_expected_move"],
             **{f"trap_{k}": v for k, v in rec["lesson"].items()}}
    return dispatch_promotion(facts)[0]


def checked(text, mate_proved=True):
    board = chess.Board()
    for san in SETUP[:-1]:
        board.push_san(san)
    before = board.fen()
    board.push_san("Nd4")
    return verify_caption(text, {
        "move_san": "Nd4", "fen_before": before, "fen_after": board.fen(), "is_user_move": False,
        "moving_piece_color": "black", "cp_loss": 87, "eval_before_cp": 32, "eval_after_cp": 119,
        "best_move_san": "Nf6", "pv_after_played": ["Nxd4"], "pv_after_best": [],
        "trap_line_mate": mate_proved}, strict_v2=True)


def test_the_facts_are_proved_on_the_board():
    assert trap_lesson(SETUP, detect_trap_setup(SETUP)) == {
        "bait": "the pawn on e5", "bait_unguarded": True, "grab": "Nxe5", "answer": "Qg5",
        "hits_you": "the knight that took it and your pawn on g2",
        "hits_them": "the knight that took it and their pawn on g2",
        "ends_in_mate": True, "safe": "take the knight with Nxd4 or castle"}


def test_the_student_being_tempted_is_warned_before_the_move():
    text = card("white", by_user=False)
    assert text == (
        "Nd4 sets the Blackburne Shilling Gambit. The bait is the pawn on e5: nothing guards it now. "
        "If you take it with Nxe5, Qg5 attacks the knight that took it and your pawn on g2, and a "
        "player who keeps grabbing walks into the trap's checkmate. Don't bite. Nd4 is not a good "
        "move, and the safe answer is to take the knight with Nxd4 or castle.")
    assert checked(text) == []


def test_the_student_who_sets_it_hears_the_idea_and_the_cost():
    text = card("black", by_user=True)
    assert "A good trap to know, but it has a cost: Nd4 is not a good move" in text
    assert "a player who knows the trap will take the knight with Nxd4 or castle" in text
    assert checked(text) == []
    # A trap move the engine does not mind is not called a bad one.
    assert "not a good move" not in card("black", by_user=True, cp_loss=10)


def test_mate_words_still_need_proof():
    text = card("white", by_user=False)
    assert checked(text, mate_proved=False)                    # no replayed mate, no mate words
    assert checked("Nd4 is strong. Qg5 then gives checkmate.", mate_proved=True)   # not said as the trap's line
