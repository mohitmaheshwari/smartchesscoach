"""Connect the 48 concept detectors to the completed-game lifecycle.

WHY THIS EXISTS
---------------
Every concept detector is driven by
`coach_memory.record_concept_applications_from_game`. On 2026-11-30 that
function was found to be called by a backfill script and by the tests, and by
no production code path at all -- its only mention in `routes/coach_play.py`
sits inside a comment. The consequences were measured, not inferred:
`coach_memory` held 0 of 140 documents with `skill_grades`, and
`user_concept_understanding` held 0 documents under any of these ids. Eleven
of the detectors were at CAPTION grade, meaning the quality gate would have
let them speak and they had never had anything to say.

WHY A SEPARATE STORE RATHER THAN coach_memory
---------------------------------------------
`record_concept_applications_from_game` writes through `record_skill_attempt`
into the mastery machinery, which has its own unresolved defect (no concept
has been mastered for anyone since 2026-09-17). Connecting an unverified
detector set directly into mastery would entangle two problems. This module
writes somewhere auditable instead:

  * one row per (user, game, move, skill) with the outcome,
  * idempotent on that key, so re-analysis overwrites rather than duplicates,
  * carrying the detector-set version, so a detector change is visible and
    re-derivable rather than silently mixed with older rows.

Nothing consumes these rows yet. `detector_quality.RUNTIME_UNVALIDATED` holds
every one of these ids away from every surface until someone has read what
they actually emit against their canonical FIRE and MUST NOT FIRE clauses.
That is the shadow mode: the evidence accumulates, the player sees nothing.

ABSTENTION IS DATA
------------------
The runner returns a row only when a detector fires `applied` or `wrong`.
Silence is the third outcome and it is the denominator: a detector asked 400
times that answers twice is a different object from one asked twice. So each
game also stores how many user moves every detector was asked about, which
makes an application RATE computable rather than a bare count.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

import chess

logger = logging.getLogger(__name__)

CONCEPT_EVIDENCE_VERSION = "concept_application_evidence.v1"
COLLECTION = "concept_observations"


def detector_set_fingerprint() -> str:
    """A stable id for the current detector set.

    Changing which detectors exist changes what a silence means, so rows
    derived under different sets must be distinguishable. The fingerprint is
    the sorted skill ids, hashed -- it moves when a detector is added or
    removed, and not when unrelated code changes.
    """
    from services.concept_detectors.registry import all_detectors

    names = ",".join(sorted(all_detectors()))
    return hashlib.sha256(names.encode("utf-8")).hexdigest()[:16]


def derive_concept_applications(
    *,
    user_id: str,
    game: Mapping[str, Any],
    analysis: Mapping[str, Any],
) -> Dict[str, Any]:
    """Run every concept detector over this game's user moves. No writes.

    Returns {"rows": [...], "asked": int, "fingerprint": str}. `asked` is the
    number of user moves every detector was offered, which is the denominator
    for an application rate.
    """
    from services.concept_detectors._runner import run_detectors_for_move
    from services.detector_quality import concept_quality_id

    game_id = str(game.get("game_id") or "")
    user_color = str(game.get("user_color") or "")
    if not user_id or not game_id or user_color not in {"white", "black"}:
        raise ValueError("concept evidence requires user, game and user color")

    uc = chess.WHITE if user_color == "white" else chess.BLACK
    evaluations = (analysis.get("stockfish_analysis") or {}).get(
        "move_evaluations") or []
    opening_name = (game.get("opening_name") or game.get("opening")
                    or analysis.get("opening_name"))

    fingerprint = detector_set_fingerprint()
    now = datetime.now(timezone.utc)
    rows: List[Dict[str, Any]] = []
    history_san: List[str] = []
    asked = 0

    for ev in evaluations:
        fen_before = ev.get("fen_before")
        san = ev.get("move") or ev.get("move_san")
        if not fen_before or not san:
            continue
        try:
            board = chess.Board(str(fen_before))
        except (ValueError, TypeError):
            continue
        if not board.is_valid():
            # Chess960 and other variants fail here. Abstaining is correct:
            # a detector written for standard chess may not judge them.
            continue
        if board.turn != uc:
            continue
        try:
            move = board.parse_san(str(san))
        except (ValueError, AssertionError):
            continue
        history_san.append(str(san))
        asked += 1

        try:
            outcomes = run_detectors_for_move(
                board, move, uc,
                # Shadow collection. The runner otherwise skips any detector
                # that fails is_authorized(id, MASTERY), and MASTERY requires
                # PLAN grade -- which NO concept detector holds (24 ids: 12
                # shadow, 11 caption, 1 disabled). So the recorder being
                # uncalled was masking a second, independent blocker: even
                # fully wired it would have recorded nothing. include_shadow
                # is the runner's own documented offline-replay path. Keeping
                # the output away from players is RUNTIME_UNVALIDATED's job,
                # not this gate's.
                include_shadow=True,
                move_number=ev.get("move_number"),
                opening_name=opening_name,
                move_history_san=list(history_san),
                best_move_san=ev.get("best_move_san") or ev.get("best_move"),
                best_move_uci=ev.get("best_move_uci"),
                # Without these two the missed branch cannot fire at all:
                # missed_gate.missed_is_allowed returns False on a cp_loss of
                # None, so every detector would be able to say only "you did
                # it right". concept_detectors/missed_gate.py documents the
                # same asymmetry measured on 2026-09-19 -- 1,644 fires, 1,639
                # applied, 5 wrong -- which is the failure this passes.
                cp_loss=ev.get("cp_loss"),
                mate_info=ev.get("mate_info"),
            )
        except Exception as err:                               # noqa: BLE001
            # One detector must never take a game's analysis down.
            logger.warning("[CONCEPT-EVIDENCE] %s move %s: %s",
                           game_id, ev.get("move_number"), err)
            continue

        for skill_id, outcome in outcomes or ():
            rows.append({
                "user_id": user_id,
                "game_id": game_id,
                "move_number": ev.get("move_number"),
                "skill_id": skill_id,
                "quality_id": concept_quality_id(skill_id),
                "outcome": outcome,
                "fen_before": str(fen_before),
                "move_san": str(san),
                "version": CONCEPT_EVIDENCE_VERSION,
                "detector_set": fingerprint,
                "derived_at": now,
            })

    return {"rows": rows, "asked": asked, "fingerprint": fingerprint}


def _summary(prepared: Mapping[str, Any], game_id: str) -> Dict[str, Any]:
    rows = prepared["rows"]
    applied = sum(1 for r in rows if r["outcome"] == "applied")
    wrong = sum(1 for r in rows if r["outcome"] == "wrong")
    skills = sorted({r["skill_id"] for r in rows})
    return {
        "version": CONCEPT_EVIDENCE_VERSION,
        "idempotency_key": "%s:%s:%s" % (
            CONCEPT_EVIDENCE_VERSION, game_id, prepared["fingerprint"]),
        "detector_set": prepared["fingerprint"],
        "moves_asked": prepared["asked"],
        "rows": len(rows),
        "applied": applied,
        "wrong": wrong,
        "skills_firing": skills,
        "completed_at": datetime.now(timezone.utc),
    }


def _write_sync(db: Any, prepared: Mapping[str, Any], user_id: str,
                game_id: str) -> None:
    for row in prepared["rows"]:
        db[COLLECTION].update_one(
            {"user_id": row["user_id"], "game_id": row["game_id"],
             "move_number": row["move_number"], "skill_id": row["skill_id"]},
            {"$set": row},
            upsert=True,
        )


def record_concept_evidence_sync(
    db: Any, *, user_id: str, game: Mapping[str, Any],
    analysis: Mapping[str, Any],
) -> Optional[Dict[str, Any]]:
    """Worker entrypoint. Safe to call repeatedly; upserts on a stable key."""
    prepared = derive_concept_applications(
        user_id=user_id, game=game, analysis=analysis)
    game_id = str(game.get("game_id") or "")
    _write_sync(db, prepared, user_id, game_id)
    summary = _summary(prepared, game_id)
    db.games.update_one(
        {"user_id": user_id, "game_id": game_id},
        {"$set": {"concept_evidence_completion": summary}},
    )
    return summary


async def record_concept_evidence(
    db: Any, *, user_id: str, game: Mapping[str, Any],
    analysis: Mapping[str, Any],
) -> Optional[Dict[str, Any]]:
    """Async entrypoint for Play With Coach. Same key, same idempotency."""
    prepared = derive_concept_applications(
        user_id=user_id, game=game, analysis=analysis)
    game_id = str(game.get("game_id") or "")
    for row in prepared["rows"]:
        await db[COLLECTION].update_one(
            {"user_id": row["user_id"], "game_id": row["game_id"],
             "move_number": row["move_number"], "skill_id": row["skill_id"]},
            {"$set": row},
            upsert=True,
        )
    summary = _summary(prepared, game_id)
    await db.games.update_one(
        {"user_id": user_id, "game_id": game_id},
        {"$set": {"concept_evidence_completion": summary}},
    )
    return summary
