import chess
import pytest

from services import fast_eval_service
from services import unified_pwc_coaching as unified
from services.unified_pwc_coaching import (
    UNIFIED_DECISION_SOURCE,
    answer_unified_help,
    attach_unified_postgame_to_end_result,
    build_unified_postgame_summary,
    engine_evidence_for_player,
    evaluate_unified_pending,
    select_unified_decision,
)


BASE_EVAL = {
    "eval_before": 0.2,
    "eval_after": -4.0,
    "cp_loss": 420,
}
VERIFIED = {
    "verified": True,
    "caption": "Qh5 leaves your queen open to Nxh5. Check every reply before you commit.",
    "instruction": "Check every reply before you commit.",
    "category": "piece_safety",
    "concept_key": "TAC_HANGING_PIECE",
    "has_teaching_content": True,
    "rule_name": "R12_BLUNDER",
}


def _select(**overrides):
    values = {
        "game_mode": "coach",
        "eval_result": BASE_EVAL,
        "eval_valid": True,
        "caption": VERIFIED,
        "coaching_decisions": [],
        "user_color": "white",
        "user_rating": 1200,
        "coaching_context": {
            "primary_focus": {"topic_key": "piece_safety"},
        },
    }
    values.update(overrides)
    return select_unified_decision(**values)


def test_play_mode_is_silent_even_with_verified_blunder():
    assert _select(game_mode="play")["layer"] == "silent"


def test_unverified_caption_can_never_interrupt():
    assert _select(caption={**VERIFIED, "verified": False})["layer"] == "silent"


def test_engine_failure_can_never_interrupt():
    assert _select(eval_valid=False)["layer"] == "silent"


def test_verified_but_hollow_caption_stays_silent():
    hollow = {
        **VERIFIED,
        "caption": "You played Qh5; Qd2 was stronger.",
        "instruction": "",
        "has_teaching_content": False,
    }
    assert _select(caption=hollow)["layer"] == "silent"


def test_a_caption_about_a_blunder_waits_until_the_move_is_played():
    """Mohit, 2026-12-10: the coach was stopping students before a mistake and
    telling them the better move in the same breath, which plays it for them."""
    result = _select()
    assert result["layer"] == "advisory"
    assert result["requires_hold"] is False
    assert result["focus_match"] is True
    assert result["proof"]["caption_verified"] is True


def test_a_blunder_may_speak_once_more_than_the_usual_limit():
    said = {"source": UNIFIED_DECISION_SOURCE, "layer": "advisory"}
    assert _select(coaching_decisions=[said] * 2)["layer"] == "advisory"
    assert _select(coaching_decisions=[said] * 3)["layer"] == "silent"


def test_noncritical_cadence_is_at_most_two_in_recent_six():
    previous = [
        {"source": UNIFIED_DECISION_SOURCE, "layer": "advisory"},
        {"source": UNIFIED_DECISION_SOURCE, "layer": "silent"},
        {"source": UNIFIED_DECISION_SOURCE, "layer": "advisory"},
    ]
    mild_eval = {"eval_before": 0.2, "eval_after": -1.1, "cp_loss": 130}
    result = _select(eval_result=mild_eval, coaching_decisions=previous)
    assert result["layer"] == "silent"


@pytest.mark.asyncio
async def test_live_evaluation_carries_private_engine_evidence_for_persistence(
    monkeypatch,
):
    monkeypatch.setattr(
        fast_eval_service,
        "fast_eval",
        lambda *_args: {
            **BASE_EVAL,
            "best_move": "d2d4",
            "depth": 12,
        },
    )
    monkeypatch.setattr(unified, "build_verified_caption", lambda **_kwargs: VERIFIED)

    result = await evaluate_unified_pending(
        session_doc={
            "game_mode": "coach",
            "current_fen": chess.STARTING_FEN,
            "user_color": "white",
            "user_rating": 1200,
            "move_history": [],
            "coaching_decisions": [],
            "coaching_context": {
                "primary_focus": {"topic_key": "piece_safety"},
            },
        },
        fen_before=chess.STARTING_FEN,
        uci="e2e4",
        user_rating=1200,
    )

    assert result["_engineEvidence"] == {
        "eval_valid": True,
        "move_quality": "blunder",
        "cp_loss": 420,
        "best_move": "d2d4",
        "eval_before": 0.2,
        "eval_after": -4.0,
    }
    assert result["coachingDecision"]["layer"] == "advisory"
    assert result["shouldAutoCommit"] is True


@pytest.mark.asyncio
async def test_focus_help_reuses_the_canonical_instruction():
    result = await answer_unified_help(
        session_doc={
            "coaching_context": {
                "primary_focus": {
                    "instruction_text": "Before moving, check what becomes loose.",
                },
            },
        },
        action="focus_check",
    )
    assert result["answer"] == "Before moving, check what becomes loose."
    assert result["source"] == "canonical_focus"
    assert result["proof"]["context_verified"] is True


@pytest.mark.asyncio
async def test_asking_why_before_the_coach_has_moved():
    result = await answer_unified_help(
        session_doc={"move_history": [], "coaching_context": {}},
        action="explain_last_move",
    )
    assert result["proof"]["abstained"] is True
    assert "haven’t made a move yet" in result["answer"]


@pytest.mark.asyncio
async def test_why_did_you_play_that_is_always_answered():
    """The coach used to say "I won't guess" about most of its own moves."""
    board = chess.Board()
    board.push_san("e4")
    result = await answer_unified_help(
        session_doc={
            "user_color": "white",
            "move_history": [
                {"by": "player", "move": "e4", "uci": "e2e4"},
                {"by": "coach", "move": "e5", "uci": "e7e5",
                 "fen_before": board.fen()},
            ],
        },
        action="explain_last_move",
    )
    assert result["answer"].startswith("I moved my pawn to e5.")
    assert "guess" not in result["answer"]
    assert result["proof"]["board_verified"] is True


@pytest.mark.parametrize("caption,left", [
    ("Qa5 was a small mistake. Nb6 was better. 6 of your pieces are still on "
     "your side of the board.", "Qa5 was a small mistake. Nb6 was better."),
    ("Qa5 was a mistake. Nb6 was better \u2014 6 of your pieces are still on "
     "your side of the board.", "Qa5 was a mistake. Nb6 was better."),
    # Nothing but the move's own name is left: there is nothing to say.
    ("Qa5. 6 of your pieces are still on your side of the board.", ""),
    ("Qa5 leaves your knight alone.", "Qa5 leaves your knight alone."),
])
def test_counting_the_pieces_at_home_is_never_the_reason(caption, left):
    assert unified._without_the_piece_count(caption, "Qa5") == left


@pytest.mark.asyncio
async def test_unknown_help_action_is_rejected():
    with pytest.raises(ValueError, match="unknown coach help action"):
        await answer_unified_help(session_doc={}, action="tell_me_everything")


def test_black_engine_evidence_is_normalized_to_player_perspective():
    result = engine_evidence_for_player(
        {"eval_before": 1.5, "eval_after": 3.0, "cp_loss": 150},
        "black",
    )
    assert result == {
        "eval_before": -1.5,
        "eval_after": -3.0,
        "cp_loss": 150,
    }


def test_unified_postgame_uses_verified_focus_moment_and_canonical_action():
    result = build_unified_postgame_summary(
        session_doc={
            "game_mode": "coach",
            "coaching_context": {
                "primary_focus": {
                    "topic_key": "piece_safety",
                    "label": "Piece safety",
                    "instruction_text": "Before moving, check what becomes loose.",
                },
                "next_action": {
                    "label": "Practise this check",
                    "href": "/training/pattern/piece_safety",
                },
            },
            "coaching_decisions": [
                {
                    "source": UNIFIED_DECISION_SOURCE,
                    "layer": "critical_interrupt",
                    "category": "piece_safety",
                    "caption_verified": True,
                    "text": "Moving the bishop leaves your knight on e5 undefended.",
                    "cp_loss": 320,
                    "move_index": 12,
                },
                {
                    "source": "legacy",
                    "layer": "critical_interrupt",
                    "caption_verified": True,
                    "text": "This must not enter the story.",
                    "cp_loss": 900,
                },
            ],
            "guardian_overrides": [{"move": "Bg5"}],
        },
    )
    assert result["story"] == "We found 1 clear moment where today's focus mattered."
    assert result["detail"].startswith("Moving the bishop")
    assert result["next_action"]["href"] == "/training/pattern/piece_safety"
    assert result["evidence"] == {
        "verified_moments": 1,
        "focus_moments": 1,
        "warnings_overridden": 1,
    }


def test_unified_postgame_never_calls_no_observation_improvement():
    result = build_unified_postgame_summary(
        session_doc={
            "game_mode": "coach",
            "coaching_context": {
                "primary_focus": {
                    "topic_key": "piece_safety",
                    "label": "Piece safety",
                },
            },
            "coaching_decisions": [],
        },
    )
    assert result["story"] == (
        "I did not see a clear moment to measure this focus in this game, "
        "so I am not claiming you have fixed it yet."
    )
    assert result["turning_point"] is None


def test_unified_play_postgame_promises_review_without_claiming_progress():
    result = build_unified_postgame_summary(
        session_doc={"game_mode": "play"},
    )
    assert result["story"] == "The game is complete. Your review is ready."
    assert result["next_action"] == {"label": "Review the game", "href": "/lab"}


def test_unified_resign_response_carries_personal_focus_into_nested_summary():
    result = {"success": True, "summary": {"move_count": 1}}
    returned = attach_unified_postgame_to_end_result(
        result=result,
        session_doc={
            "experience_version": "unified_v1",
            "game_mode": "coach",
            "coaching_context": {
                "primary_focus": {
                    "topic_key": "piece_safety",
                    "label": "Keep the piece you move safe",
                    "instruction_text": (
                        "Before you move a piece, check whether it can be "
                        "captured on its new square."
                    ),
                },
                "next_action": {
                    "label": "Practise this check",
                    "href": "/training/pattern/piece_safety",
                },
            },
            "coaching_decisions": [],
        },
    )

    assert returned is result
    assert returned["summary"]["move_count"] == 1
    unified_summary = returned["summary"]["unified_summary"]
    assert unified_summary["focus_label"] == "Keep the piece you move safe"
    assert unified_summary["next_action"]["href"] == "/training/pattern/piece_safety"


def test_legacy_end_response_is_unchanged_by_unified_projection():
    result = {"success": True, "summary": {"move_count": 1}}
    original_summary = result["summary"]

    returned = attach_unified_postgame_to_end_result(
        result=result,
        session_doc={"experience_version": "legacy"},
    )

    assert returned is result
    assert returned["summary"] is original_summary
    assert "unified_summary" not in returned["summary"]
