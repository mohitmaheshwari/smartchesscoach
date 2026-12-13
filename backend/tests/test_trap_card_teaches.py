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
        "bait": "the pawn on e5", "bait_was": "the pawn that was on e5",
        "bait_unguarded": True, "grab": "Nxe5", "answer": "Qg5",
        "hits_you": "that knight and your pawn on g2",
        "hits_them": "that knight and their pawn on g2",
        "ends_in_mate": True, "safe": "take the knight with Nxd4 or castle"}


def test_the_student_being_tempted_is_warned_before_the_move():
    text = card("white", by_user=False)
    assert text == (
        "Nd4 sets the Blackburne Shilling Gambit. The bait is the pawn on e5, unguarded. "
        "If you take it with Nxe5, Qg5 attacks that knight and your pawn on g2, and more "
        "grabbing ends in the trap's checkmate. Don't bite: take the knight with Nxd4 or castle. "
        "Nd4 itself is not a good move.")
    assert checked(text) == []


def test_the_student_who_sets_it_hears_the_idea_and_the_cost():
    text = card("black", by_user=True)
    assert text.endswith(
        "A good trap, but Nd4 is not a good move: anyone who knows it will take the knight "
        "with Nxd4 or castle.")
    assert checked(text) == []
    # A trap move the engine does not mind is not called a bad one.
    assert "not a good move" not in card("black", by_user=True, cp_loss=10)


def test_mate_words_still_need_proof():
    text = card("white", by_user=False)
    assert checked(text, mate_proved=False)                    # no replayed mate, no mate words
    assert checked("Nd4 is strong. Qg5 then gives checkmate.", mate_proved=True)   # not said as the trap's line


def test_every_teaching_trap_card_fits_the_word_cap():
    """The pipeline's last step cuts any card over the cap at a sentence end,
    and the sentence it cut was the safe answer (67 words, 2026-12-13)."""
    from services.caption_config import MAX_CAPTION_WORDS
    from services.trap_recognition import _load_traps
    seen = 0
    for trap in _load_traps():
        setup, board = trap["setup_moves"], chess.Board()
        try:
            for san in setup[:-1]:
                board.push_san(san)
        except ValueError:
            continue
        mover = "white" if board.turn else "black"
        for by_user in (True, False):
            color = mover if by_user else ("black" if mover == "white" else "white")
            rec, *_ = update_trap_recognition_state(
                played_san_so_far=setup, move_san=setup[-1], is_user=by_user,
                user_color=color, full_move_number=len(setup) // 2, active_trap=None,
                active_trap_setup_completed_by_user=False, active_trap_step_cursor=0)
            if not rec or not rec.get("lesson"):
                continue
            out = dispatch_promotion({
                "move_san": setup[-1], "is_user": by_user, "cp_loss": 300,
                "trap_record": rec, "trap_name": rec["name"],
                "trap_description": rec["description"], "this_move_by_user": by_user,
                "trap_name_slug": rec["name"].lower().replace(" ", "_"),
                "trap_user_is_victim": rec["user_is_victim"], "caption_empty": False,
                "trap_next_expected_move": rec["next_expected_move"],
                **{f"trap_{k}": v for k, v in rec["lesson"].items()}})
            if out and " sets the " in out[0]:
                seen += 1
                assert len(out[0].split()) <= MAX_CAPTION_WORDS, out[0]
    assert seen >= 12
