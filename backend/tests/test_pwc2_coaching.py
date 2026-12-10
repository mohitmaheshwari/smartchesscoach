import chess
import pytest

from services import fast_eval_lines
from services import unified_pwc_coaching_2 as unified
from services.unified_pwc_coaching_2 import (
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


def test_the_limit_on_talking_never_hides_a_blunder():
    said = {"source": UNIFIED_DECISION_SOURCE, "layer": "advisory"}
    assert _select(coaching_decisions=[said] * 6)["layer"] == "advisory"


def test_noncritical_cadence_is_at_most_two_in_recent_six():
    previous = [
        {"source": UNIFIED_DECISION_SOURCE, "layer": "advisory", "move_quality": "mistake"},
        {"source": UNIFIED_DECISION_SOURCE, "layer": "silent"},
        {"source": UNIFIED_DECISION_SOURCE, "layer": "advisory", "move_quality": "mistake"},
    ]
    mild_eval = {"eval_before": 0.2, "eval_after": -1.1, "cp_loss": 130}
    result = _select(eval_result=mild_eval, coaching_decisions=previous)
    assert result["layer"] == "silent"


@pytest.mark.asyncio
async def test_live_evaluation_carries_private_engine_evidence_for_persistence(
    monkeypatch,
):
    monkeypatch.setattr(
        fast_eval_lines,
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
    ("Qa5 was a mistake. Nb6 was better. Their rooks can see each other; "
     "yours cannot yet.", "Qa5 was a mistake. Nb6 was better."),
    # Nothing but the move's own name is left: there is nothing to say.
    ("Qa5. Your rook on f8 has very little room.", ""),
    ("Qa5. You still have 3 pieces waiting at home \u2014 bring them out.", ""),
    ("Qa5 leaves your knight alone.", "Qa5 leaves your knight alone."),
])
def test_what_is_true_of_any_position_is_never_the_reason(caption, left):
    assert unified._without_board_state(caption, "Qa5") == left


@pytest.mark.parametrize("rule", [
    "R_FALLBACK\u2192R_PROMOTED_opening_intro", "R15_good_move", "R03_aligned_pieces",
])
def test_reading_the_students_own_move_back_is_not_coaching(rule):
    """2026-12-10: "Bg4. Moves the bishop to g4 and attacks the knight on e2",
    said while the student's bishop had just been attacked."""
    described = {**VERIFIED, "rule_name": rule,
                 "caption": "Bg4. Moves the bishop to g4."}
    slip = {"eval_before": 0.2, "eval_after": -1.1, "cp_loss": 130}
    assert _select(caption=described)["layer"] == "silent"
    assert _select(caption=described, eval_result=slip)["layer"] == "silent"
    assert _select()["layer"] == "advisory"


def _game(*moves, fen=chess.STARTING_FEN, student="black", **over):
    board, history = chess.Board(fen), []
    for san in moves:
        before, by_student = board.fen(), (
            (board.turn == chess.WHITE) == (student == "white"))
        move = board.push_san(san)
        history.append({"move": san, "uci": move.uci(), "fen_before": before,
                        "by": "player" if by_student else "coach"})
    return {"experience_version": "unified_v1", "game_mode": "coach",
            "status": "active", "user_color": student,
            "move_history": history, "current_fen": board.fen(), **over}


ATTACKED = "r2q1rk1/pp1n1ppp/2p1bn2/3p4/3P4/2N1P3/PP3PPP/R1BQ1RK1 w - - 0 12"
LINE = ("Qd3", "Re8", "Bd2", "Nb6", "Ne2", "Bg4", "f3")


def test_the_coach_says_what_its_move_threatens():
    game = _game(*LINE, fen=ATTACKED)
    assert unified.coach_threat_for_player(game) == {
        "fen": game["current_fen"],
        "text": "I'm attacking your bishop on g4 now.",
    }


@pytest.mark.parametrize("over", [
    {"evidence_mode": "checkpoint_unassisted"},
    {"game_mode": "play"},
    {"status": "completed"},
    {"experience_version": "legacy"},
    {"current_fen": chess.STARTING_FEN},
    {"move_history": []},
])
def test_the_coach_keeps_a_threat_to_itself(over):
    assert unified.coach_threat_for_player(
        _game(*LINE, fen=ATTACKED, **over)) is None


def test_a_quiet_move_threatens_nothing():
    game = _game("Qd3", fen=ATTACKED)
    assert unified.coach_threat_for_player(game) is None


def test_a_threat_of_checkmate_is_said_first():
    game = _game("e4", "e5", "Qh5", "Nc6", "Bc4")
    assert unified.coach_threat_for_player(game)["text"] == (
        "Careful: I'm threatening checkmate.")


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
                    "text": "Are you sure? After Bg5, your knight on e5 can be taken.",
                    "cp_loss": 320,
                    "move_quality": "blunder",
                    "outcome": "overridden",
                    "move_key": "0:f4g5",
                    "move_index": 0,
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
            "move_history": [{"by": "player", "move": "Bg5", "uci": "f4g5"}],
            "result": "loss",
        },
    )
    assert result["story"] == "The move that cost you most was Bg5."
    assert result["detail"].startswith("I asked you to look again there")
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
    assert result["story"] == "Good game. Let's look back at it together."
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


@pytest.mark.parametrize("fen,san,words", [
    # Taking the rook or the knight would let the student mate.
    ("1R1k4/r2P4/2P5/1K6/1B6/8/8/8 b - - 2 60", "Kc7", None),
    ("r4r1k/pp4p1/2p3np/P3b2Q/6R1/2P3P1/1P4BP/2B1q2K w - - 0 26", "Bf1", None),
    # The student has mate.
    ("8/1p2R3/1kp2p1p/p3nP2/3pNKPN/3q3P/PP6/7R w - - 4 29", "Nxf6",
     "I'm attacking your knight on e5 now. But look for your own chance first."),
    # The student can take a queen.
    ("r3r1k1/p4pp1/1p5p/1Q6/2b5/7P/PP3PP1/2q2RK1 w - - 0 21", "Rxc1",
     "I'm attacking your bishop on c4 now. But look for your own chance first."),
    # The rook was there to be taken before the check.
    ("r3rk2/1bp2p2/1p5Q/pP2p3/2B1P3/P1qP3P/2P3P1/R6K b - - 2 25", "Ke7",
     "I'm still attacking your rook on a1."),
])
def test_the_threat_does_not_point_the_student_the_wrong_way(fen, san, words):
    board = chess.Board(fen)
    move = board.parse_san(san)
    board.push(move)
    said = unified.coach_threat_for_player({
        "experience_version": "unified_v1", "game_mode": "coach",
        "move_history": [{"by": "coach", "fen_before": fen, "uci": move.uci()}],
        "current_fen": board.fen(),
    })
    assert (said and said["text"]) == words
