"""Normalize verified canonical lessons for one personalized workspace.

This is a derived view. Opening, trap, endgame, and tactical facts remain in
their existing canonical owners; this adapter stores no lesson copy.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import chess

logger = logging.getLogger(__name__)


ADAPTER_SCHEMA_VERSION = "personalized_lesson_adapter.v1"
TACTICAL_PATH = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "theory"
    / "tactical_patterns.json"
)
TACTICAL_SOURCE = "backend/data/theory/tactical_patterns.json"

# How long the soundness caveat may take before we go without it. Roughly
# twice the slowest call measured at depth 12 on an idle box, so it fires
# only under real contention. Correctness never waits on it.
ENGINE_SOUNDNESS_BUDGET_S = 2.5


class LessonUnavailable(ValueError):
    pass


def _reason_choices(
    kind: str,
    *,
    expected_id: str = "",
    seed: str = "",
    options: Optional[Sequence[Tuple[str, str]]] = None,
) -> list[Dict[str, str]]:
    """Return player-visible reasons while keeping the expected reason private.

    The order is shuffled deterministically from `seed` (the position identity).

    Without this the expected answer was always the FIRST option in all three
    kinds -- "continues_plan", "answers_threat", "keeps_piece_safe" are each
    listed first -- so a player who always clicked the top choice was always
    right and the reason question measured nothing.

    The shuffle is seeded by the position, not random, so the same position
    always renders the same order: a player cannot reroll it by reloading, and
    a stored answer still means what it meant when it was given.

    "I am not sure yet." stays last. It is an opt-out, not a candidate answer,
    and burying it mid-list invites mis-clicks.

    `options` lets a caller supply the pair directly. Concept lessons do,
    because the right pair depends on the category being trained and
    `lesson_question_spec` owns that -- keeping a second copy of the concept
    options here is how the one hardcoded pair ended up on all seven
    categories, including the ones it said nothing about.
    """
    choices = options if options is not None else {
        "opening": (
            ("continues_plan", "It brings the next piece into my plan."),
            ("wins_now", "It wins a piece or pawn immediately."),
        ),
        "trap": (
            ("answers_threat", "It answers the opponent's immediate threat."),
            ("starts_attack", "It starts my own attack first."),
        ),
        # No "concept" entry on purpose. Concept options depend on the
        # category being trained and `lesson_question_spec` owns them, so
        # they arrive through `options`. A copy here would be a second
        # answer to the same question, which is how one piece-safety pair
        # ended up printed on all seven categories.
    }[kind]
    # `options` arrives as ReasonOption records; the two built-in kinds above
    # are still (id, label) pairs. Accept both rather than making the caller
    # flatten, which is what hid this: a test that flattened first passed
    # while the real call raised.
    rendered = [
        {"id": choice.id, "label": choice.label}
        if hasattr(choice, "id")
        else {"id": choice[0], "label": choice[1]}
        for choice in choices
    ]
    if seed:
        rendered.sort(
            key=lambda choice: hashlib.sha256(
                f"{seed}:{choice['id']}".encode("utf-8")
            ).hexdigest()
        )
    rendered.append({"id": "not_sure", "label": "I am not sure yet."})
    return rendered


def _content_version(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def supports_personalized_lesson_identity(
    content_kind: str,
    content_id: str,
) -> bool:
    """Check canonical availability before a curriculum CTA enters the workspace."""
    kind = str(content_kind or "").strip().lower()
    lesson_id = str(content_id or "").strip()
    try:
        if kind == "opening":
            from services.opening_theory_json_service import (
                get_lesson_move_steps,
                get_opening_theory,
            )

            return bool(
                get_opening_theory(lesson_id)
                and get_lesson_move_steps(lesson_id)
            )
        if kind == "trap":
            from trick_library_service import get_trap_for_practice

            return bool(
                get_trap_for_practice(lesson_id, "avoidance")
                or get_trap_for_practice(lesson_id, "execution")
            )
        if kind == "trap_set":
            from trick_library_service import get_traps_by_opening

            return bool(get_traps_by_opening(lesson_id))
        if kind == "endgame":
            from services.endgame_theory_service import get_lesson

            parts = lesson_id.split("/", 1)
            return bool(len(parts) == 2 and get_lesson(parts[0], parts[1]))
        if kind == "concept":
            with TACTICAL_PATH.open("r", encoding="utf-8") as handle:
                patterns = json.load(handle)
            key = (
                "undefended_piece"
                if lesson_id in ("piece_safety", "piece_safety_simple_hang")
                else lesson_id
            )
            return isinstance(patterns.get(key), Mapping)
    except (KeyError, TypeError, ValueError):
        return False
    return False


def personalized_lesson_source_ref(
    content_kind: str,
    content_id: str,
) -> Optional[str]:
    """Return the canonical chess-content owner for a supported lesson."""
    kind = str(content_kind or "").strip().lower()
    lesson_id = str(content_id or "").strip()
    if not supports_personalized_lesson_identity(kind, lesson_id):
        return None
    if kind == "opening":
        return "backend/data/opening_curriculum.json"
    if kind in {"trap", "trap_set"}:
        return "backend/data/traps.json"
    if kind == "concept":
        return TACTICAL_SOURCE
    if kind == "endgame":
        from services.endgame_theory_service import get_lesson

        parts = lesson_id.split("/", 1)
        lesson = get_lesson(parts[0], parts[1]) if len(parts) == 2 else None
        return str((lesson or {}).get("canonical_source") or "") or None
    return None


def _lesson_skill_id(
    kind: str,
    content_id: str,
    params: Mapping[str, Any],
) -> str:
    """Resolve tracking identity through the canonical skill tree owner."""
    from services.engine2_skill_builder import resolve_skill_id

    return resolve_skill_id(
        kind,
        content_id,
        requested_skill_id=str(params.get("skill_id") or "") or None,
    )


def _stage(index: int, total: int) -> str:
    if total <= 1:
        return "guide"
    if index == total - 1:
        return "transfer"
    if index == 0:
        return "guide"
    return "recall"


#: Default OFF. The gate changes which position a learner is shown, and the
#: two previous regressions on this path both reached users before anyone
#: measured them. Turn on with PRACTICE_SAFETY_GATE=1 once the per-topic pool
#: counts have been checked.
_PRACTICE_SAFETY_GATE = os.getenv("PRACTICE_SAFETY_GATE", "").strip().lower() in {
    "1", "true", "yes", "on",
}


def _gate_defers(item: Mapping[str, Any]) -> bool:
    """True when this position's accepted answer leaves a pre-existing loss.

    Board arithmetic only (services/practice_position_gate). Never raises: a
    position we cannot evaluate is served exactly as it is today, because the
    gate exists to improve the choice, not to become a new way to fail.
    """
    try:
        from services.practice_position_gate import evaluate_position

        fen = str(item.get("fen") or "")
        answer = str(
            item.get("best_move_uci")
            or item.get("solution_uci")
            or (item.get("verified_admission") or {}).get("acceptable_moves_uci", [None])[0]
            or ""
        )
        if not fen or not answer:
            return False
        return not evaluate_position(fen, answer).keep
    except Exception:
        return False


def _blind_diagnostic_candidate(
    supplied: Mapping[str, Any],
    resolved: Mapping[str, Any],
) -> Optional[Dict[str, Any]]:
    """Shape one exact own-game puzzle for strict diagnostic pairing."""
    from services.destination_safety_detector import QUALITY_ID

    verdict = resolved.get("verified_admission") or {}
    if verdict.get("quality_id") != QUALITY_ID:
        return None
    detector_version = str(verdict.get("detector_version") or "")
    game_id = str(
        supplied.get("source_game_id")
        or resolved.get("source_game_id")
        or ""
    )
    fen = str(resolved.get("fen") or supplied.get("fen") or "")
    played_uci = str(verdict.get("played_move_uci") or "")
    if not detector_version or not game_id or not fen or not played_uci:
        return None
    try:
        board = chess.Board(fen)
        played = chess.Move.from_uci(played_uci)
        if played not in board.legal_moves:
            return None
        piece = board.piece_at(played.from_square)
        if piece is None or piece.piece_type not in (
            chess.KNIGHT,
            chess.BISHOP,
            chess.ROOK,
            chess.QUEEN,
        ):
            return None
    except (TypeError, ValueError):
        return None
    return {
        "puzzle_id": str(supplied.get("puzzle_id") or resolved.get("puzzle_id") or ""),
        "fen": fen,
        "normalized_fen": " ".join(board.fen().split()[:4]),
        "orientation": "white" if board.turn == chess.WHITE else "black",
        "source_game_id": game_id,
        "source_kind": "own_game",
        "quality_id": QUALITY_ID,
        "detector_version": detector_version,
        "moved_piece": chess.piece_name(piece.piece_type),
        "moved_origin": chess.square_name(played.from_square),
    }


def select_blind_diagnostic_pair(
    candidates: list[Mapping[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Choose a deterministic cross-game, cross-position, cross-piece pair."""
    for left_index, left in enumerate(candidates):
        for right in candidates[left_index + 1:]:
            if left.get("quality_id") != right.get("quality_id"):
                continue
            if left.get("detector_version") != right.get("detector_version"):
                continue
            if left.get("source_game_id") == right.get("source_game_id"):
                continue
            if left.get("normalized_fen") == right.get("normalized_fen"):
                continue
            if left.get("moved_piece") == right.get("moved_piece"):
                continue
            selected = [dict(left), dict(right)]
            identity = [{
                "puzzle_id": item.get("puzzle_id"),
                "game_id": item.get("source_game_id"),
                "fen": item.get("normalized_fen"),
                "piece": item.get("moved_piece"),
                "quality_id": item.get("quality_id"),
                "detector_version": item.get("detector_version"),
            } for item in selected]
            return {
                "items": selected,
                "fingerprint": _content_version({"pair": identity}),
            }
    return None


def _move_uci(board: chess.Board, san: str) -> str:
    return board.parse_san(str(san)).uci()


def _opening_descriptor(content_id: str, params: Mapping[str, Any]) -> Dict[str, Any]:
    from services.opening_theory_json_service import (
        get_lesson_move_steps,
        get_opening_theory,
        resolve_opening_key,
    )

    resolved = resolve_opening_key(content_id)
    opening = get_opening_theory(content_id)
    steps = get_lesson_move_steps(
        content_id,
        str(params.get("variation") or "") or None,
    )
    if not resolved or not opening or not steps:
        raise LessonUnavailable("Verified opening lesson not found")

    player_color = str(
        params.get("player_color") or opening.get("color") or "white"
    ).lower()
    if player_color not in ("white", "black"):
        player_color = "white"
    board = chess.Board()
    candidates = []
    for index, step in enumerate(steps):
        san = str(step.get("move") or "")
        if not san:
            continue
        before = board.fen()
        try:
            uci = _move_uci(board, san)
            board.push_uci(uci)
        except (ValueError, AssertionError):
            raise LessonUnavailable("Opening lesson contains an invalid move")
        if str(step.get("side") or "") != player_color:
            continue
        candidates.append({
            "item_id": f"{resolved}:{index}",
            "fen": before,
            "orientation": player_color,
            "prompt": "What move continues your plan here?",
            "reason_prompt": "Why does your move belong here?",
            "reason_choices": _reason_choices(
                "opening",
                expected_id="continues_plan",
                seed=f"{resolved}:{index}",
            ),
            "_expected_reason": "continues_plan",
            "_help_squares": [uci[:2]],
            "_expected_san": san,
            "_expected_uci": uci,
            "_on_correct": str(step.get("explanation") or ""),
            "_on_wrong": "Check which piece or pawn should leave its starting square next.",
            "source": "canonical_opening",
            "source_ref": f"{resolved}:{index}",
            "board_verified": True,
        })
    if not candidates:
        raise LessonUnavailable("Opening lesson has no moves for this color")
    for index, item in enumerate(candidates):
        item["stage"] = _stage(index, len(candidates))

    raw_version = {
        "opening": resolved,
        "variation": params.get("variation"),
        "steps": steps,
    }
    return {
        "schema_version": ADAPTER_SCHEMA_VERSION,
        "kind": "opening",
        "id": resolved,
        "skill_id": _lesson_skill_id("opening", resolved, params),
        "title": str(opening.get("name") or resolved.replace("_", " ").title()),
        "rule": str(
            (opening.get("golden_rules") or ["Develop with a clear plan."])[0]
        ),
        "intro": str(opening.get("summary") or ""),
        "canonical_source": "backend/data/opening_curriculum.json",
        "content_version": _content_version(raw_version),
        "items": candidates,
        "player_color": player_color,
        "mastery_capability": (
            "independent" if len(candidates) > 1 else "guided"
        ),
    }


def _trap_descriptor(content_id: str, params: Mapping[str, Any]) -> Dict[str, Any]:
    from trick_library_service import get_trap_for_practice

    mode = str(params.get("mode") or "avoidance")
    trap = get_trap_for_practice(content_id, mode)
    if not trap and mode != "execution":
        mode = "execution"
        trap = get_trap_for_practice(content_id, mode)
    if not trap:
        raise LessonUnavailable("Verified trap lesson not found")

    expected_indexes = {
        int(item["index"]) for item in trap.get("user_moves") or []
    }
    board = chess.Board()
    candidates = []
    for index, san in enumerate(trap.get("full_sequence") or []):
        before = board.fen()
        try:
            uci = _move_uci(board, str(san))
            board.push_uci(uci)
        except (ValueError, AssertionError):
            raise LessonUnavailable("Trap lesson contains an invalid move")
        if index not in expected_indexes:
            continue
        candidates.append({
            "item_id": f"{content_id}:{mode}:{index}",
            "fen": before,
            "orientation": trap.get("user_color") or "white",
            "prompt": (
                "What move answers the danger?"
                if mode == "avoidance"
                else "What move continues the line?"
            ),
            "reason_prompt": "What matters most before you move?",
            "reason_choices": _reason_choices(
                "trap",
                expected_id="answers_threat",
                seed=str(uci),
            ),
            "_expected_reason": "answers_threat",
            "_expected_san": str(san),
            "_expected_uci": uci,
            "_on_correct": str(
                trap.get("how_to_avoid")
                if mode == "avoidance"
                else trap.get("success_message")
                or trap.get("why_it_works")
                or ""
            ),
            "_on_wrong": str(
                trap.get("danger")
                or "Find the immediate threat before starting your own plan."
            ),
            "source": "canonical_trap",
            "source_ref": str(trap.get("content_id") or content_id),
            "board_verified": True,
            "_help_squares": list(trap.get("key_squares") or []),
        })
    if not candidates:
        raise LessonUnavailable("Trap lesson has no playable moves")
    for index, item in enumerate(candidates):
        item["stage"] = _stage(index, len(candidates))

    return {
        "schema_version": ADAPTER_SCHEMA_VERSION,
        "kind": "trap",
        "id": content_id,
        "skill_id": _lesson_skill_id("trap", content_id, params),
        "title": str(trap.get("name") or content_id.replace("_", " ").title()),
        "rule": str(trap.get("how_to_avoid") or trap.get("description") or ""),
        "intro": str(trap.get("danger") or trap.get("description") or ""),
        "canonical_source": "backend/data/traps.json",
        "content_version": _content_version(trap),
        "items": candidates,
        "player_color": str(trap.get("user_color") or "white"),
        "mastery_capability": (
            "independent" if len(candidates) > 1 else "guided"
        ),
    }


def _trap_set_descriptor(
    content_id: str,
    params: Mapping[str, Any],
) -> Dict[str, Any]:
    """Build one verified defensive decision per trap in an opening family."""
    from trick_library_service import get_traps_by_opening

    traps = get_traps_by_opening(content_id)
    if not traps:
        raise LessonUnavailable("Verified trap family not found")

    items = []
    included = []
    seen_positions = set()
    for trap in traps:
        trap_key = str(trap.get("key") or "")
        if not trap_key:
            continue
        try:
            descriptor = _trap_descriptor(
                trap_key,
                {**dict(params), "mode": "avoidance"},
            )
        except LessonUnavailable:
            continue
        # The first user decision is the moment the defender must recognise.
        # Later moves in the authored line explain the consequence, but they do
        # not become extra mastery credit for the same trap.
        item = dict(descriptor["items"][0])
        position_key = " ".join(str(item["fen"]).split()[:4])
        if position_key in seen_positions:
            continue
        seen_positions.add(position_key)
        item["prompt"] = f"What move avoids {descriptor['title']}?"
        item["source"] = "canonical_trap_family"
        items.append(item)
        included.append({
            "key": trap_key,
            "content_id": trap.get("content_id"),
            "content_version": descriptor["content_version"],
        })

    if not items:
        raise LessonUnavailable("Trap family has no verified defensive positions")
    for index, item in enumerate(items):
        item["stage"] = _stage(index, len(items))

    family_name = str(content_id or "").replace("-", " ").replace("_", " ").title()
    return {
        "schema_version": ADAPTER_SCHEMA_VERSION,
        "kind": "trap_set",
        "id": content_id,
        "skill_id": _lesson_skill_id("trap_set", content_id, params),
        "title": f"{family_name} trap defenses",
        "rule": "Find the opponent's immediate threat before starting your own plan.",
        "intro": (
            "These are different dangers from the same opening family. "
            "Recognise each threat, then choose the verified defensive move."
        ),
        "canonical_source": "backend/data/traps.json",
        "content_version": _content_version({
            "family": content_id,
            "traps": included,
        }),
        "items": items,
        "mastery_capability": (
            "independent" if len(items) > 1 else "guided"
        ),
    }


def _endgame_descriptor(content_id: str, params: Mapping[str, Any]) -> Dict[str, Any]:
    from services.endgame_theory_service import (
        get_lesson,
        get_verified_lesson_data,
    )

    parts = str(content_id or "").split("/", 1)
    if len(parts) != 2:
        raise LessonUnavailable("Endgame lesson id must include category and lesson")
    category_key, lesson_key = parts
    lesson = get_lesson(category_key, lesson_key)
    verified_lesson = get_verified_lesson_data(category_key, lesson_key)
    if not lesson or not verified_lesson:
        raise LessonUnavailable("Verified endgame lesson not found")
    verified_positions = verified_lesson.get("positions") or []
    items = []
    for position in lesson.get("positions") or []:
        index = int(position["index"])
        if index >= len(verified_positions):
            raise LessonUnavailable("Verified endgame position is missing")
        verified_position = verified_positions[index]
        items.append({
            "item_id": f"{content_id}:{index}",
            "fen": position["fen"],
            "orientation": position.get("side_to_move") or "white",
            "prompt": position.get("prompt") or "What move works here?",
            "position_idea": str(
                verified_position.get("teaching_focus") or ""
            ) or None,
            # Every endgame move is checked by the server. When the selected
            # move has an authored reason contract the server pauses for that
            # exact question; otherwise it returns the move grade immediately.
            "server_staged_reasoning": True,
            "stage": "transfer" if position.get("stage") == "independent_proof" else "guide",
            "source": "canonical_endgame",
            "source_ref": f"{content_id}:{index}",
            "board_verified": True,
            "_expected_uci": str(
                verified_position.get("correct_move_uci") or ""
            ),
            "_expected_san": str(
                verified_position.get("correct_move_san") or ""
            ),
            "_help_squares": list(
                verified_position.get("help_squares")
                or position.get("square_corners")
                or []
            ),
            "_endgame_position_index": index,
        })
    if not items:
        raise LessonUnavailable("Endgame lesson has no verified positions")
    return {
        "schema_version": ADAPTER_SCHEMA_VERSION,
        "kind": "endgame",
        "id": content_id,
        "skill_id": _lesson_skill_id("endgame", content_id, params),
        "title": lesson["name"],
        "rule": lesson["rule"],
        "intro": str(lesson.get("intro") or lesson.get("description") or ""),
        "canonical_source": lesson["canonical_source"],
        "content_version": _content_version(verified_lesson),
        "items": items,
        "category_key": category_key,
        "lesson_key": lesson_key,
        "mastery_capability": "independent",
    }


def _question_is_answerable(fen: str, spec) -> bool:
    """Whether at least one legal move would be graded correct.

    Calls the same grader the endpoint uses to mark the answer, rather than a
    second copy of its rules -- the one thing that keeps the question and the
    verdict from drifting apart. Board-only and engine-free, so this costs
    nothing measurable per served item.

    Unknown question families return True: refusing to serve content because
    this function has not learned to judge it would be worse than serving it.
    """
    from services.lesson_question_spec import ANY_SAFE

    if str(getattr(spec, "accepts", "") or "") != ANY_SAFE:
        return True
    from services.destination_safety_detector import (
        grade_destination_safety_candidate,
    )

    try:
        board = chess.Board(fen)
    except Exception:
        return True
    for move in board.legal_moves:
        try:
            if str(grade_destination_safety_candidate(
                    fen, move.uci()).get("status")) == "pass":
                return True
        except Exception:
            continue
    return False


async def _concept_descriptor(
    db,
    user_id: str,
    content_id: str,
    params: Mapping[str, Any],
) -> Dict[str, Any]:
    with TACTICAL_PATH.open("r", encoding="utf-8") as handle:
        patterns = json.load(handle)
    pattern_key = (
        "undefended_piece"
        if content_id in ("piece_safety", "piece_safety_simple_hang")
        else content_id
    )
    pattern = patterns.get(pattern_key)
    if not isinstance(pattern, Mapping):
        raise LessonUnavailable("Verified concept lesson not found")

    # The question we print and the rule we grade by come from one record, so
    # a card cannot ask one thing and be marked by another. See
    # docs/lesson_question_spec_scope.md.
    from services.lesson_question_spec import (
        canonical_category,
        spec_or_fallback,
    )

    category = canonical_category(pattern_key)
    spec = spec_or_fallback(category)

    # The same tag does not mean the same thing to a 900 and a 2100. Telling a
    # 2196 to check whether his piece can be taken reads as a product that has
    # not noticed who he is; the picker's own impact table already weights
    # piece_safety 1.00 for a beginner and 0.30 for an expert. Resolved here
    # because the descriptor is the only place that knows both the category
    # and the player.
    band = None
    try:
        from services.primary_weakness_picker import _classify_band
        from services.rating_resolver import get_coaching_rating

        band = _classify_band(await get_coaching_rating(db, user_id))
    except Exception:
        # Falling back is correct -- `question_for_band(None)` returns the
        # plain wording, which is right for everyone and merely unflattering
        # to an expert. But it must not be invisible: a rating lookup that
        # starts failing would quietly put every strong player back on the
        # beginner sentence and nothing would say so.
        logger.warning(
            "lesson question: could not resolve rating band for %s, "
            "serving the unbanded wording", user_id, exc_info=True,
        )
        band = None
    question = spec.question_for_band(band)

    blind_diagnostic = str(params.get("mode") or "") == "blind_diagnostic"
    if blind_diagnostic:
        from services.destination_safety_detector import FACT_VERSION
        from services.verified_puzzle_runtime import resolve_verified_puzzle

        cursor = db.move_observations.find(
            {
                "user_id": user_id,
                "schema_version": {"$gte": 18},
                "destination_safety_exact.version": FACT_VERSION,
                "destination_safety_exact.fires": True,
            },
            {
                "_id": 0,
                "game_id": 1,
                "move_number": 1,
                "fen_before": 1,
                "destination_safety_exact": 1,
                "derived_at": 1,
            },
        ).sort("derived_at", -1).limit(200)
        observations = await cursor.to_list(length=200)
        own = [{
            "puzzle_id": f"{row.get('game_id')}_m{row.get('move_number')}",
            "source_game_id": row.get("game_id"),
            "fen": row.get("fen_before"),
        } for row in observations if row.get("game_id") and row.get("move_number") is not None]
        candidates = []
        pair = None
        for supplied in own:
            resolved = await resolve_verified_puzzle(
                db,
                str(supplied.get("puzzle_id") or ""),
                user_id=user_id,
            )
            if not resolved:
                continue
            candidate = _blind_diagnostic_candidate(supplied, resolved)
            if candidate:
                candidates.append(candidate)
                pair = select_blind_diagnostic_pair(candidates)
                if pair:
                    break
        if not pair:
            raise LessonUnavailable(
                "Two independent verified positions are not available yet"
            )
        selected = pair["items"]
    else:
        from services.puzzle_extraction_service import get_pattern_training_puzzles

        requested = max(1, min(int(params.get("limit") or 5), 5))
        # Ask for more than the lesson will serve. Some candidates are dropped
        # below because no move can answer the printed question, and a supply
        # sized exactly to `requested` leaves nothing behind when that happens.
        #
        # The Home lesson asks for ONE position, and its single highest-ranked
        # candidate was an unanswerable one, so the whole lesson 409'd with
        # "No verified practice positions are available yet" -- a filter meant
        # to skip one bad position closed the lesson instead. Headroom of four
        # covers the measured 3.1% rejection rate many times over.
        # Always ask for the full basket, never `requested + headroom`.
        #
        # `get_pattern_training_puzzles` does NOT return what you ask for
        # proportionally: measured 2026-09-29 for the deploy gate's user,
        # asking for 5 returned ONE candidate while asking for 12 returned
        # twelve. So a modest headroom evaporated -- the answerability filter
        # dropped the single candidate and the lesson 409'd with "No verified
        # practice positions are available yet", which is the second time that
        # error has been the gate's failure.
        #
        # Fetching the cap and truncating after filtering costs nothing and
        # does not depend on how the supply interprets a small number.
        supply_size = 12
        supply = await get_pattern_training_puzzles(
            db,
            user_id,
            "piece_safety" if pattern_key == "undefended_piece" else pattern_key,
            supply_size,
            private=True,
        )
        own = [
            item for item in (supply.get("own_puzzles") or [])
            if not item.get("already_solved")
        ]
        pair = None
        selected = (own + list(supply.get("community_puzzles") or []))[:supply_size]
    items = []
    deferred: list = []
    seen_fens = set()
    for item in selected:
        if len(items) >= requested:
            # The surplus above is headroom for the answerability filter, not
            # a longer lesson. Serve what was asked for.
            break
        if not item.get("fen") or not item.get("puzzle_id"):
            continue
        normalized_fen = " ".join(str(item["fen"]).split()[:4])
        if normalized_fen in seen_fens:
            continue
        seen_fens.add(normalized_fen)
        board = chess.Board(item["fen"])
        if _PRACTICE_SAFETY_GATE and _gate_defers(item):
            # The answer this position accepts leaves a loss that was already
            # on the board, so the lesson it teaches is not the lesson the
            # position is about. Mohit, 2026-10-05, on exactly such a card:
            # "we are not talking about the knight on e7, it is attacked twice
            # and it is gone now, so how come we are keeping piece safety".
            #
            # DEFERRED, NOT DROPPED. "No verified practice positions are
            # available yet" has been the deploy gate's failure twice, both
            # times a filter removing the last candidate. This one is held
            # back and served only if nothing better exists, so it can improve
            # the order and can never close a lesson.
            deferred.append(item)
            continue
        if not _question_is_answerable(item["fen"], spec):
            # The printed question must be one the grader can say yes to.
            #
            # This lesson asks "play a move that leaves nothing of yours
            # hanging", and correctness is exactly
            # grade_destination_safety_candidate(...).status == "pass". That
            # grader returns `piece_not_eligible` for every pawn and king
            # move, so a position whose only legal replies are pawn or king
            # moves is unanswerable as printed -- most often when the side to
            # move is in check.
            #
            # Measured 2026-09-26: 92 of 3,000 positions in the served pool
            # (3.1%). A session holds its current item until it is answered
            # correctly, so landing on one is not a bad question, it is a dead
            # end -- the learner can never advance. The deploy gate found this
            # by getting pinned on
            # rn3k2/ppp4p/6p1/2P5/2Q3bq/2P1r2N/PP3PPP/RN2KB1R w KQ - 0 14,
            # where White is in check and every escape is a king move, a pawn
            # capture, or Be2 losing to Rxe2+.
            #
            # No real user was pinned when this shipped (0 of 3 active
            # sessions carrying a position), so nothing needs repairing; this
            # stops it before the lesson gets traffic.
            continue
        # A piece being ATTACKED is not the same as being in danger: a defended
        # pawn is attacked every game and is perfectly safe. Highlighting those
        # as help squares in a "keep every piece safe" lesson points the student
        # at pieces that are not the problem.
        #
        # mission_scoreboard.find_hanging_pieces is the owner of that judgement
        # (attackers > 0 and defenders == 0). Prefer what it finds; fall back to
        # the merely-attacked set only when nothing genuinely hangs, so the hint
        # is never empty.
        from services.mission_scoreboard import find_hanging_pieces

        hanging_squares = [
            str(h["square"])
            for h in find_hanging_pieces(item["fen"], board.turn == chess.WHITE)
            if h.get("square")
        ]
        merely_attacked = [
            chess.square_name(square)
            for square, piece in board.piece_map().items()
            if piece.color == board.turn
            and board.is_attacked_by(not board.turn, square)
        ]
        attacked_piece_squares = hanging_squares or merely_attacked
        item_number = len(items) + 1
        verified_admission = item.get("verified_admission") or {}
        item_quality_id = str(
            item.get("quality_id")
            or verified_admission.get("quality_id")
            or ""
        ) or None
        item_detector_version = str(
            item.get("detector_version")
            or verified_admission.get("detector_version")
            or ""
        ) or None
        reason_fields = (
            {}
            if blind_diagnostic
            else {
                "reason_prompt": spec.reason_prompt,
                "reason_choices": _reason_choices(
                    "concept",
                    expected_id=spec.expected_reason,
                    seed=str(item.get("puzzle_id") or item.get("fen") or ""),
                    options=spec.reason_options,
                ),
                "_expected_reason": spec.expected_reason,
            }
        )
        items.append({
            "item_id": (
                f"diagnostic-position-{item_number}"
                if blind_diagnostic
                else str(item.get("puzzle_id"))
            ),
            "fen": item["fen"],
            "orientation": (
                "black" if str(item["fen"]).split()[1] == "b" else "white"
            ),
            "prompt": question,
            # How many moves count. The card used to introduce the position
            # with a count of the unsafe moves, which reads as "the other 25
            # are fine" and was then followed by rejecting 24 of them.
            "task_line": spec.task_line,
            "accepts": spec.accepts,
            **reason_fields,
            "_help_squares": (
                [item.get("moved_origin")]
                if blind_diagnostic and item.get("moved_origin")
                else attacked_piece_squares
            ),
            "stage": "",
            "source": (
                "own_game"
                if blind_diagnostic
                else str(item.get("source") or "verified_practice")
            ),
            "source_ref": str(item.get("source_game_id") or item.get("puzzle_id")),
            "board_verified": True,
            "_puzzle_id": str(item["puzzle_id"]),
            "_puzzle_evaluator": True,
            # The same promoted fact owner can ask a position-relative
            # question in either the diagnostic or the normal lesson. The
            # rollout flag is enforced by teaching_engine, not by copying a
            # second set of questions into this adapter.
            "_diagnostic_quality_id": item_quality_id,
            "_detector_version": item_detector_version,
            # The grader reads this rather than inferring the family from
            # whether the stored row happens to carry a quality_id. Community
            # rows never do, which is why every one of them fell through to
            # single-best grading under a question that promised otherwise.
            "_question_category": category,
            "_accepts": spec.accepts,
            "_normalized_fen": item.get("normalized_fen") if blind_diagnostic else None,
            "_moved_piece": item.get("moved_piece") if blind_diagnostic else None,
        })
    if not items and deferred:
        # Everything the gate held back is still a real, board-verified
        # position. A weaker lesson beats no lesson.
        logger.info(
            "[practice_gate] serving %d deferred position(s): nothing else "
            "was available for this topic", len(deferred),
        )
        items = deferred[:requested]
    if not items:
        raise LessonUnavailable("No verified practice positions are available yet")
    for index, item in enumerate(items):
        item["stage"] = (
            "diagnose" if blind_diagnostic and index == 0
            else "transfer" if blind_diagnostic
            else _stage(index, len(items))
        )

    # Everything on the card that lesson_question_spec owns. Any edit to the
    # question, the task line, the reason prompt or either reason option moves
    # this, which moves content_version, which makes a stored session refresh.
    question_spec_fingerprint = {
        "question": str(getattr(spec, "question", "") or ""),
        "task_line": str(getattr(spec, "task_line", "") or ""),
        "reason_prompt": str(getattr(spec, "reason_prompt", "") or ""),
        "accepts": str(getattr(spec, "accepts", "") or ""),
        "reason_options": [
            [str(getattr(option, "id", "")), str(getattr(option, "label", ""))]
            for option in (getattr(spec, "reason_options", ()) or ())
        ],
        "band": str(band or ""),
    }

    return {
        "schema_version": ADAPTER_SCHEMA_VERSION,
        "kind": "concept",
        "id": content_id,
        "skill_id": _lesson_skill_id("concept", content_id, params),
        "title": str(pattern.get("name") or "Piece safety"),
        "rule": str(pattern.get("prevention") or pattern.get("rule") or ""),
        "intro": str(pattern.get("explanation") or ""),
        "canonical_source": TACTICAL_SOURCE,
        # Hashed from what the card actually says, NOT from a hand-maintained
        # file version. It used to prefer `patterns._meta.version`, a literal
        # ("2.0.0") in the pattern file -- so the version tracked one input
        # while the card is built from several. The question, task line and
        # reason options come from lesson_question_spec, a different module
        # entirely, and editing them moved nothing.
        #
        # The cost was measured on production 2026-09-25: 95 of 174
        # learning_sessions were still printing reason options that had been
        # replaced in code, the oldest created 2026-08-31. The replacement
        # exists because "nobody picks the second, so the question measured
        # nothing" -- and no player ever saw the better pair, because a stale
        # session compares equal to a fresh one and never refreshes.
        #
        # Deliberately NOT hashing `items`: those are positions taken from the
        # player's own games, so they change whenever they play, and a lesson
        # that regenerates mid-attempt would lose their progress for no
        # teaching reason. This hashes the words.
        "content_version": _content_version({
            "pattern": pattern,
            "question": question_spec_fingerprint,
        }),
        "items": items,
        "mastery_capability": (
            "independent" if len(items) > 1 else "guided"
        ),
        "delivery_mode": "blind_diagnostic" if blind_diagnostic else "lesson",
        "diagnostic_version": "home_replay_diagnostic.v2" if blind_diagnostic else None,
        "pair_fingerprint": pair.get("fingerprint") if pair else None,
    }


async def resolve_personalized_lesson(
    db,
    user_id: str,
    *,
    content_kind: str,
    content_id: str,
    params: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    kind = str(content_kind or "").strip().lower()
    lesson_id = str(content_id or "").strip()
    options = params or {}
    if kind == "opening":
        return _opening_descriptor(lesson_id, options)
    if kind == "trap":
        return _trap_descriptor(lesson_id, options)
    if kind == "trap_set":
        return _trap_set_descriptor(lesson_id, options)
    if kind == "endgame":
        return _endgame_descriptor(lesson_id, options)
    if kind == "concept":
        return await _concept_descriptor(db, user_id, lesson_id, options)
    raise LessonUnavailable(f"Unsupported lesson kind: {kind}")


def public_lesson_descriptor(descriptor: Mapping[str, Any]) -> Dict[str, Any]:
    items = []
    for raw in descriptor.get("items") or []:
        item = {
            key: value
            for key, value in raw.items()
            if not str(key).startswith("_")
        }
        items.append(item)
    return {
        key: value
        for key, value in descriptor.items()
        if key != "items" and not str(key).startswith("_")
    } | {"items": items}


def _parse_move(fen: str, supplied: str) -> Optional[chess.Move]:
    board = chess.Board(fen)
    text = str(supplied or "").strip()
    try:
        move = chess.Move.from_uci(text.lower())
        return move if move in board.legal_moves else None
    except ValueError:
        try:
            return board.parse_san(text)
        except (ValueError, AssertionError):
            return None



_PIECE_WORD = {
    chess.PAWN: "pawn",
    chess.KNIGHT: "knight",
    chess.BISHOP: "bishop",
    chess.ROOK: "rook",
    chess.QUEEN: "queen",
    chess.KING: "king",
}


def _cheapest_attacker_word(board: "chess.Board", move: "chess.Move") -> Optional[str]:
    """Name the piece that punishes this move, from the board itself.

    The detector proves the destination is unsafe but does not say what
    takes it, and "the piece can still be won on its new square" leaves the
    player hunting for something we already know. We play the move and read
    the cheapest enemy attacker of the landing square -- cheapest because
    that is the capture a player would actually face.
    """
    try:
        after = board.copy(stack=False)
        after.push(move)
        attackers = after.attackers(after.turn, move.to_square)
        if not attackers:
            return None
        best_square, best_value = None, None
        for square in attackers:
            piece = after.piece_at(square)
            if piece is None:
                continue
            value = {
                chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
                chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 4,
            }.get(piece.piece_type, 9)
            if best_value is None or value < best_value:
                best_square, best_value = square, value
        if best_square is None:
            return None
        piece = after.piece_at(best_square)
        return "%s on %s" % (
            _PIECE_WORD.get(piece.piece_type, "piece"),
            chess.square_name(best_square),
        )
    except Exception:
        return None



def _destination_safety_feedback(
    board: "chess.Board",
    move: "chess.Move",
    target_status: str,
    soundness_status: str,
    target: Optional[Mapping[str, Any]] = None,
) -> str:
    """Two plain sentences: what went wrong here, then the check to carry.

    Replaces four fixed strings that said the same thing on every board.
    Deliberately does NOT name the better move -- that is the answer, and
    whether the answer is revealed is decided upstream by the lesson stage.
    """
    try:
        played_san = board.san(move)
    except Exception:
        played_san = ""
    piece = board.piece_at(move.from_square)
    moved = _PIECE_WORD.get(piece.piece_type, "piece") if piece else "piece"
    landing = chess.square_name(move.to_square)
    target = target or {}

    if target_status == "fail":
        attacker = _cheapest_attacker_word(board, move)
        opening = (
            "Your %s lands on %s, where the %s can take it."
            % (moved, landing, attacker)
            if attacker
            else "Your %s is not safe on %s." % (moved, landing)
        )
        # The check itself is stated once, up front, as the lesson's idea.
        # Repeating it under every wrong move turned it into wallpaper.
        return opening

    if target_status == "pass" and soundness_status == "sound":
        captured = board.piece_at(move.to_square)
        if (
            captured is not None
            and int(target.get("played_material_gain_cp") or 0) > 0
            and int(target.get("exact_exchange_gain_cp") or 0) > 0
        ):
            captured_word = _PIECE_WORD.get(
                captured.piece_type, "piece"
            )
            return (
                f"{played_san} takes their {captured_word}. If they take your "
                f"{moved} back, both captures count — this is a trade, not a free loss."
            )
        # A correct answer used to get silence and the next position, which
        # is where understanding is least likely to stick. Name what they
        # did, so the habit is what gets remembered rather than the move.
        # "That is the check worth keeping" meant the habit of checking, but
        # in chess copy "check" means the king is attacked. Rendered on a
        # queen move to g4 that gives no check at all, a 1300 reads it as a
        # claim about the board and it is simply false.
        return (
            "Your %s is safe on %s — nothing your opponent has wins it there. "
            "Looking at the landing square first is the habit worth keeping."
            % (moved, landing)
        )

    if target_status == "pass":
        return (
            "Your %s is safe on %s, so the piece-safety part is right. "
            "This move gives something else away though, so it is not the one to play here."
            % (moved, landing)
        )

    if played_san:
        return (
            "I cannot measure %s fairly here, so I will not judge it."
            % played_san
        )
    return "I cannot measure this move fairly here, so I will not judge it."


async def grade_personalized_move(
    descriptor: Mapping[str, Any],
    item: Mapping[str, Any],
    supplied_move: str,
    *,
    db=None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    kind = descriptor["kind"]
    if kind == "endgame":
        from services.endgame_theory_service import check_move

        # check_move may run an engine search (Step 8A goal check): keep it
        # off the event loop.
        result = await asyncio.to_thread(
            check_move,
            descriptor["category_key"],
            descriptor["lesson_key"],
            int(item["_endgame_position_index"]),
            supplied_move,
        )
        return {
            "correct": bool(result.get("correct")),
            "target_result": (
                "pass" if result.get("correct") else "fail"
            ),
            "soundness": {
                "status": (
                    "sound" if result.get("correct") else "serious_problem"
                ),
                "reason": (
                    "verified_endgame_lesson_move"
                    if result.get("correct")
                    else "does_not_demonstrate_lesson_target"
                ),
            },
            "feedback": (
                result.get("on_correct")
                if result.get("correct")
                else result.get("on_wrong")
            ),
            "answer_san": result.get("correct_move_san") or result.get("lesson_move_san"),
            "answer_uci": result.get("correct_move_uci") or result.get("lesson_move_uci"),
            "other_good_move": bool(result.get("other_good_move")),
            "grader_version": "endgame_theory_service.v3",
        }
    # Two ways in. `_diagnostic_quality_id` is the original one: an own-game
    # position whose stored row carries the proof. `_accepts == any_safe` is
    # the second, and it is what makes the card honest -- the printed question
    # says several moves work, so several moves have to be accepted. Community
    # rows carry no quality_id, so before this they all fell through to
    # single-best grading beneath a question promising the opposite.
    from services.lesson_question_spec import ANY_SAFE

    accepts_any_safe = str(item.get("_accepts") or "") == ANY_SAFE
    if item.get("_diagnostic_quality_id") or accepts_any_safe:
        from coach_play.coach_blunder_guard import (
            ONE_MOVE_FLOOR_CP,
            material_hung_after,
        )
        from services.destination_safety_detector import (
            QUALITY_ID,
            grade_destination_safety_candidate,
        )

        # Destination safety is the only any_safe rule we can prove today. A
        # future any_safe category needs its own detector here, not this one.
        stored_quality = item.get("_diagnostic_quality_id")
        if stored_quality and stored_quality != QUALITY_ID:
            return {
                "correct": False,
                "target_result": "unmeasured",
                # See the note on the main return below: without this flag the
                # teaching engine banks a false wrong answer.
                "unmeasured": True,
                "soundness": {"status": "unmeasured", "reason": "unsupported_proof_family"},
                "feedback": "I cannot verify this position safely yet.",
                "answer_san": None,
                "answer_uci": None,
                "grader_version": "home_replay_diagnostic.unavailable",
            }
        target = grade_destination_safety_candidate(item["fen"], supplied_move)
        parsed = _parse_move(item["fen"], supplied_move)
        if parsed is None:
            return {
                "correct": False,
                "target_result": "unmeasured",
                "unmeasured": True,
                "soundness": {"status": "unmeasured", "reason": "illegal_move"},
                "feedback": "That move is not legal here.",
                "answer_san": None,
                "answer_uci": None,
                "grader_version": "home_replay_diagnostic.v2",
            }

        board = chess.Board(item["fen"])
        immediate_loss, _ = material_hung_after(board, parsed)
        from services.puzzle_move_evaluator import evaluate_puzzle_move

        # Correctness here does not come from the engine -- it comes from the
        # destination-safety verdict below, which is board-only and instant.
        # The engine is asked for one extra thing: whether a safe move still
        # loses ground for some unrelated reason, which becomes a caveat in
        # the feedback. So it is bounded, and a slow engine costs the caveat
        # rather than the answer.
        #
        # Measured on the five served positions (idle box): the per-call floor
        # is ~1.1s of fixed overhead, and depth barely moves it -- depth 12
        # ran a median 1191ms against depth 14's 1573ms and returned the same
        # verdict on all five. The budget is set at roughly twice the slowest
        # observed call so it only fires under real contention.
        try:
            engine_grade = await asyncio.wait_for(
                evaluate_puzzle_move(item["fen"], parsed.uci(), depth=12),
                timeout=ENGINE_SOUNDNESS_BUDGET_S,
            )
        except asyncio.TimeoutError:
            engine_grade = {}
        if not engine_grade or engine_grade.get("quality") == "invalid" or engine_grade.get("error"):
            soundness = {"status": "unmeasured", "reason": "engine_unavailable"}
        elif immediate_loss >= ONE_MOVE_FLOOR_CP:
            soundness = {"status": "serious_problem", "reason": "immediate_material_loss"}
        elif engine_grade.get("quality") in {"mistake", "blunder"}:
            soundness = {"status": "serious_problem", "reason": "move_loses_ground"}
        else:
            soundness = {"status": "sound", "reason": "verified_acceptable"}

        target_status = str(target.get("status") or "unmeasured")
        feedback = _destination_safety_feedback(
            board,
            parsed,
            target_status,
            str(soundness["status"]),
            target,
        )
        return {
            "correct": target_status == "pass",
            "target_result": target_status,
            "target_reason": target.get("reason"),
            # "unmeasured" is not "wrong", and the teaching engine reads this
            # top-level flag -- not target_result -- to decide whether an
            # attempt becomes learning evidence. This grader never set it, so
            # a move it declined to judge was banked against the player's
            # piece_safety record as a genuine wrong answer while the card
            # itself showed no verdict and said "I will not judge it".
            #
            # That is not rare. `grade_destination_safety_candidate` returns
            # `piece_not_eligible` for every pawn and king move, which is 37%
            # / 30% / 60% of the legal moves in an Italian middlegame, an open
            # Sicilian and a pawn endgame respectively -- castling included.
            # Each of those satisfies the printed question exactly.
            #
            # Prod has only two destination-safety attempts on record and
            # neither was ungraded, so nothing has to be repaired; this stops
            # it before the lesson gets traffic. Teaching the grader to judge
            # pawn moves is the real fix and is a content decision, not this
            # one.
            "unmeasured": target_status not in ("pass", "fail"),
            "soundness": soundness,
            "feedback": feedback,
            # The engine already found the better move; returning None here
            # meant the answer could never be shown even where the lesson
            # stage allows it. Whether it is revealed stays upstream.
            "answer_san": engine_grade.get("best_move_san"),
            "answer_uci": engine_grade.get("best_move_uci"),
            "grader_version": "home_replay_diagnostic.v3",
        }

    if item.get("_puzzle_evaluator"):
        if db is None or not item.get("_puzzle_id"):
            # This item cannot be graded at all -- it carries no puzzle to
            # grade against. It used to answer correct=False, so the player
            # was told "Not this one" for a position nothing had checked,
            # and no move could ever succeed. Saying someone is wrong when
            # we cannot know is the one thing this product refuses to do
            # everywhere else, so it is refused here too.
            return {
                "correct": False,
                "unmeasured": True,
                "feedback": (
                    "I cannot check this position, so I am not going to mark "
                    "your move either way. Let us move on to the next one."
                ),
                "answer_san": None,
                "answer_uci": None,
                "grader_version": "verified_puzzle_admission.unavailable",
            }
        from services.verified_puzzle_runtime import (
            grade_resolved_puzzle,
            resolve_verified_puzzle,
        )

        resolved = await resolve_verified_puzzle(
            db,
            str(item["_puzzle_id"]),
            user_id=user_id,
        )
        result = (
            grade_resolved_puzzle(resolved, supplied_move)
            if resolved
            else {"quality": "invalid", "feedback": "This position is still being checked."}
        )
        graded_correct = bool(result.get("correct"))
        explained = result.get("feedback")
        parsed_move = _parse_move(item["fen"], supplied_move)
        if parsed_move is not None:
            # Ask the detector whether the piece is actually unsafe. This
            # used to pass "fail" whenever the puzzle marked the move wrong,
            # which made the card announce a hanging piece for any wrong
            # answer -- including moves whose destination is provably safe.
            from services.destination_safety_detector import (
                grade_destination_safety_candidate,
            )

            safety = grade_destination_safety_candidate(
                item["fen"], parsed_move.uci()
            )
            safety_status = str(safety.get("status") or "unmeasured")
            if safety_status in {"pass", "fail"}:
                explained = _destination_safety_feedback(
                    chess.Board(item["fen"]),
                    parsed_move,
                    safety_status,
                    "sound" if graded_correct else "serious_problem",
                    safety,
                )
        return {
            "correct": graded_correct,
            "feedback": explained or result.get("feedback"),
            "answer_san": result.get("best_move_san"),
            "answer_uci": result.get("best_move_uci"),
            "grader_version": "verified_puzzle_admission.v3",
        }

    parsed = _parse_move(item["fen"], supplied_move)
    correct = bool(parsed and parsed.uci() == item.get("_expected_uci"))
    return {
        "correct": correct,
        "feedback": item.get("_on_correct") if correct else item.get("_on_wrong"),
        "answer_san": item.get("_expected_san"),
        "answer_uci": item.get("_expected_uci"),
        "grader_version": "canonical_line_match.v1",
    }
