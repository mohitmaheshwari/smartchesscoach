"""A trap's bait moment in the coach plan says what it is and asks about it.

Before: the move that took a trap's bait was labelled "An opportunity you
didn't notice" and asked "I stopped counting before the final recapture",
neither of which is what happened. Now the label is "A trap you walked into"
(or "A trap that worked" when the opponent took the student's bait), the
answers are about the trap, each has a short reply, and the line to keep is
the safe move for next time.
"""
from services.caption_facts import LegalMaterialLossCause, PieceOnSquare
from services.caption_pipeline import (
    CaptionExplanation,
    MoveTeachingDecision,
    TeachingMeta,
    TextSurface,
)
from services.detector_quality import QualitySurface
from services.game_review_contracts import EventActor, EventOutcome
from services.game_review_event_adapter import (
    MoveEventContext,
    adapt_move_teaching_decision,
)
from services.personal_curriculum import PIC_CANONICAL_SOURCE, PIC_CONTENT_ID
from services.review_reflection_service import build_review_event_reflection_prompt
from quick_tag_registry import generate_quick_tags

CARD = (
    "Nxe5 takes the bait in the Blackburne Shilling Gambit: the pawn that was on e5, "
    "left unguarded on purpose. The answer is Qg5, which attacks that knight and your "
    "pawn on g2. Your game went all the way down the trap line, to checkmate on move 7. "
    "Next time, take the knight with Nxd4 or castle.")
RULE = "R12_blunder→R_PROMOTED_trap_bait:blackburne_shilling_gambit"
FEN_BEFORE = "r1bqkbnr/pppp1ppp/8/4p3/2BnP3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"


def _event(by_user=True, safe="take the knight with Nxd4 or castle", rule=RULE):
    lesson = {"bait_was": "the pawn that was on e5", "answer": "Qg5"}
    if safe:
        lesson["safe"] = safe
    cause = LegalMaterialLossCause(
        affected=PieceOnSquare("knight", "e5"),
        attacker=PieceOnSquare("queen", "g5"),
        punishment_san="Qxe5",
        material_loss_cp=300,
        best_move_san="Nxd4",
        best_move_purpose="removes_attacker",
        best_move_from="f3",
        best_move_to="d4",
        played_purposes=(),
    )
    decision = MoveTeachingDecision(
        text=TextSurface(caption=CARD, rule_name=rule),
        teaching_meta=TeachingMeta(
            mover_state_before="balanced", mover_state_after="losing",
            decisiveness_changed=True),
        explanation=CaptionExplanation(
            board_explanation=CARD, transferable_instruction="Legacy principle",
            final_verified=True, confidence="verified"),
        cause=cause,
        trap_record={"bait_taken": True, "name": "Blackburne Shilling Gambit",
                     "this_move_by_user": by_user, "lesson": lesson},
    )
    return adapt_move_teaching_decision(decision, MoveEventContext(
        game_id="trap-game", ply=7, move_number=4, san="Nxe5",
        actor=EventActor.USER, concept_id="piece_safety.undefended_piece",
        outcome=EventOutcome.ALLOWED, quality_id="gap:piece_safety:simple_hang",
        provenance=("move_observation:trap-game:7",), opportunity_eligible=True,
        requested_surface=QualitySurface.CAPTION, reflection_requested=True,
        content_ref=PIC_CONTENT_ID, canonical_source=PIC_CANONICAL_SOURCE,
        quality_v2_requested=True))


def _prompt(event, rating=1200):
    return build_review_event_reflection_prompt(
        event, fen_before=FEN_BEFORE, user_move="Nxe5", best_move="Nxd4",
        rating=rating, cp_loss=600, move_number=4)


def test_the_students_own_grab_is_a_trap_they_walked_into():
    teaching = _event().teaching
    assert teaching.moment_label == "A trap you walked into"
    assert teaching.moment_kind == "trap_walked_into"
    assert teaching.trap_bait_piece == "pawn"
    assert teaching.principle == (
        "Next time, take the knight with Nxd4 or castle instead of taking the pawn.")
    payload = teaching.contract_dict()
    assert payload["moment_label"] == "A trap you walked into"
    assert payload["trap_bait_piece"] == "pawn"


def test_the_opponent_taking_the_students_bait_is_a_trap_that_worked():
    teaching = _event(by_user=False).teaching
    assert teaching.moment_label == "A trap that worked"
    assert teaching.moment_kind == "trap_worked"
    assert teaching.principle == "When they take the pawn, answer with Qg5."


def test_no_proved_safe_move_keeps_the_general_line():
    teaching = _event(safe="").teaching
    assert teaching.principle.startswith("When something is left unguarded this early")


def test_other_cards_get_no_trap_label():
    teaching = _event(rule="R12_blunder→REASON_DOUBLES_PAWNS").teaching
    assert teaching.moment_label == "" and teaching.moment_kind == ""
    assert "moment_label" not in teaching.contract_dict()


def test_the_question_asks_about_the_trap_with_a_reply_to_each_answer():
    for rating in (800, 1200, 2000):          # band caps of 4 to 7 options
        prompt = _prompt(_event(), rating)
        options = [item.public_dict() for item in prompt.options]
        assert [o["id"] for o in options] == [
            "took_free_material", "didnt_know_trap", "knew_trap_forgot",
            "saw_danger_took_anyway", "not_sure", "none_of_these"]
        labels = [o["label"] for o in options[:4]]
        assert labels == [
            "I saw a free pawn and took it", "I didn't know this trap",
            "I knew it but forgot", "I saw the danger and took anyway"]
        replies = [o.get("reply", "") for o in options]
        assert all(replies[:4]) and not any(replies[4:])
        assert all(len(r.split()) <= 16 for r in replies)
        assert all("pawn" in r for r in replies[:4])


def test_a_trap_that_worked_keeps_the_normal_question():
    prompt = _prompt(_event(by_user=False))
    ids = [item.option_id for item in prompt.options]
    assert "took_free_material" not in ids


def test_the_legacy_quick_tags_never_show_the_trap_answers():
    result = generate_quick_tags(
        fen_before=FEN_BEFORE, user_move="Nxe5", best_move="Nxd4",
        mistake_category="missed_forcing_move", rating=1200, cp_loss=600,
        move_number=4)
    assert not {"took_free_material", "didnt_know_trap"} & set(result["shown_tag_ids"])
