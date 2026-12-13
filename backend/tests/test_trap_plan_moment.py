"""A coach-plan moment for the move that took a trap's bait is taught as the
trap, and castling in a line reads as castling.

Before: the plan read Nxe5 in the Blackburne Shilling Gambit as "The capture
sequence cost material / Nxe5 began a series of captures that ended badly for
you", and the line under the card said "King goes to g1" for O-O.
"""
from types import SimpleNamespace

import chess

from services.caption_pipeline import describe_line_steps
from services.game_review_contracts import (
    PracticalFrame,
    PracticalFrameKind,
    RelationshipArrow,
    RelationshipArrowRole,
    VisualReference,
)
from services.game_review_event_adapter import _trap_bait_teaching

CARD = (
    "Nxe5 takes the bait in the Blackburne Shilling Gambit: the pawn that was on e5, "
    "left unguarded on purpose. The answer is Qg5, which attacks that knight and your "
    "pawn on g2. Your game went all the way down the trap line, to checkmate on move 7. "
    "Next time, take the knight with Nxd4 or castle.")
ARROWS = VisualReference(
    arrows=(("d8", "g5"),), highlights=("d8", "g5"),
    relationship_arrows=(RelationshipArrow("d8", "g5", RelationshipArrowRole("threat")),))
FRAME = PracticalFrame(
    kind=PracticalFrameKind.MATERIAL_MISSED, state_before="balanced", state_after="balanced",
    headline="The capture sequence cost material",
    lead="Nxe5 began a series of captures that ended badly for you.")


def decision(rule="R12_blunder→R_PROMOTED_trap_bait:blackburne_shilling_gambit", by_user=True):
    return SimpleNamespace(
        text=SimpleNamespace(caption=CARD, rule_name=rule),
        trap_record={"bait_taken": True, "name": "Blackburne Shilling Gambit",
                     "this_move_by_user": by_user,
                     "lesson": {"bait_was": "the pawn that was on e5"}},
        cause=SimpleNamespace(fingerprint="abc"),
        visual=SimpleNamespace(arrows=[], highlight_squares=[]))


def test_the_plan_moment_says_the_trap_not_a_capture_sequence():
    teaching, frame = _trap_bait_teaching(decision(), "Nxe5", FRAME, ARROWS)
    assert teaching.headline == frame.headline == "You took the bait in the Blackburne Shilling Gambit"
    assert teaching.practical_lead == frame.lead == "The pawn that was on e5 was left unguarded on purpose."
    assert teaching.caption == CARD
    assert teaching.explain_from_engine is False
    assert teaching.visual is ARROWS          # a typed cause keeps its own arrows
    assert teaching.cause_fingerprint == "abc"


def test_the_opponent_taking_the_students_bait():
    teaching, _ = _trap_bait_teaching(decision(by_user=False), "Nxe5", FRAME, ARROWS)
    assert teaching.headline == "They took your bait in the Blackburne Shilling Gambit"


def test_any_other_card_is_left_alone():
    assert _trap_bait_teaching(decision(rule="R12_blunder→REASON_DOUBLES_PAWNS"),
                               "Nxe5", FRAME, ARROWS) is None


def test_castling_in_a_line_reads_as_castling():
    board = chess.Board()
    for san in "e4 e5 Nf3 Nc6 Bc4 Nd4".split():
        board.push_san(san)
    said = lambda who: [s["text"] for s in describe_line_steps(
        board.fen(), "Nxe5", ["Qg5", "O-O", "Qxe5"], mover_is_user=who)]
    assert said(True)[2] == "You castle."
    assert said(False)[2] == "They castle."
    assert said(None)[2] == "White castles."
    assert "King goes to g1." not in said(True)
