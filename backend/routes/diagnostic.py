"""
Diagnostic onboarding routes — 20-puzzle warm-up that doubles as a real
diagnosis when the user has no analyzed games OR while their imported
games are still being analyzed.

Spec: memory/project_diagnostic_onboarding_20_puzzles.md

Endpoints (all under /api/diagnostic, prefixed by api_router in server.py):
    GET  /diagnostic/status        - in_progress | complete | not_started
    POST /diagnostic/start         - select 20 puzzles, return puzzle #1
    POST /diagnostic/attempt       - record an attempt, return next puzzle
                                     or final diagnosis
    GET  /diagnostic/result        - full diagnosis (only when complete)
    POST /diagnostic/skip          - abandon the diagnostic without scoring
                                     (user opted out; we'll re-offer later)
"""

import logging
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

import chess
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from routes.auth import User, get_current_user
from services.diagnostic_service import (
    select_diagnostic_puzzles,
    score_diagnostic,
    feed_diagnosis,
    read_session,
    diagnosis_view,
    diagnostic_supersedes_after,
    # V2 (curated diagnostic_pool + consequence grading)
    CONCEPT_PRIORITY,
    CONCEPT_LABEL,
    question_for,
    TIER_RATING,
    VERDICT_SYMBOL,
    DiagnosticGrader,
    DIAGNOSTIC_GRADE_VERSION,
    UnverifiedDiagnosticMove,
    next_tier,
    concept_done,
    floor_reached,
    FLOOR_MISS_CONCEPTS,
    concept_level,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/diagnostic", tags=["Diagnostic"])

db = None


def set_db(database):
    global db
    db = database


# ─────────────────────────────────────────────────────────────────────
# Request models
# ─────────────────────────────────────────────────────────────────────


class AttemptRequest(BaseModel):
    puzzle_id: str
    user_move_san: str  # e.g. "Nxd3", "O-O", "e8=Q"
    # Seconds from the position appearing to the move, measured by the page.
    # Saved with the answer so it can be read later with what was shown.
    elapsed_s: Optional[float] = Field(default=None, ge=0, le=86400)


# ─────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────


def _why_right(fen: Optional[str], uci: Optional[str]) -> Optional[str]:
    """services.diagnostic_service.proved_reason, or None without a position."""
    if not fen or not uci:
        return None
    from services.diagnostic_service import proved_reason
    return proved_reason(fen, uci)


def _side_to_move(fen: Any) -> Optional[str]:
    """Whose move it is, read off the position itself."""
    try:
        return "white" if chess.Board(str(fen)).turn == chess.WHITE else "black"
    except Exception:
        return None


def _strip_puzzle_solution(puzzle: Dict[str, Any]) -> Dict[str, Any]:
    """Don't send best_move_san to the client until after the attempt
    is submitted. Returns a copy with the answer removed.

    side_to_move is stated explicitly, exactly as _v2_puzzle_payload does.
    community_puzzles has no such field, so this payload used to omit it --
    and the card renders `side_to_move === "white" ? "White" : "Black"`, which
    prints "Black to move" for anything missing. Every position served on this
    path claimed Black regardless of the truth, and 2,139 of 4,000 legacy
    puzzles (53.5%) are White to move. The rest were right by accident.
    """
    return {
        "puzzle_id": puzzle.get("puzzle_id"),
        "fen": puzzle.get("fen"),
        "side_to_move": _side_to_move(puzzle.get("fen")),
        "user_color": puzzle.get("user_color"),
        "issue_type": puzzle.get("issue_type"),
        "difficulty": puzzle.get("difficulty"),
        "opening_name": puzzle.get("opening_name"),
        "move_number": puzzle.get("move_number"),
    }


def _check_move(fen: str, user_move_san: str, best_move_san: str) -> bool:
    """Move-equivalence check. We accept any move that parses to the
    same UCI as the puzzle's best_move_san. Variations in disambiguation
    (Nbd2 vs N1d2) shouldn't fail the user."""
    try:
        board = chess.Board(fen)
        user_uci = board.parse_san(user_move_san).uci()
        best_uci = board.parse_san(best_move_san).uci()
        return user_uci == best_uci
    except Exception:
        return False


async def _user_analyzed_game_count(user_id: str) -> int:
    """How many analyzed games does this user have? Used to decide
    whether the diagnostic should still be offered or whether
    real-game data already supersedes it."""
    return await db.game_analyses.count_documents({"user_id": user_id})


# ─────────────────────────────────────────────────────────────────────
# V2 helpers — curated diagnostic_pool, staircase tiers, consequence
# grading. V2 activates when the offline-curated pool exists
# (scripts/build_diagnostic_pool.py); otherwise the legacy 20-puzzle
# community_puzzles flow below still runs.
# ─────────────────────────────────────────────────────────────────────

V2_POOL_MIN = 20  # pool docs required before we trust the v2 flow

_grader = DiagnosticGrader()

_TIER_FALLBACK = {
    "low": ["low", "mid", "high"],
    "mid": ["mid", "high", "low"],
    "high": ["high", "mid", "low"],
}


async def _v2_pool_ready() -> bool:
    try:
        return await db.diagnostic_pool.count_documents({
            "pool_version": 2,
            "grade_version": DIAGNOSTIC_GRADE_VERSION,
            "grade_fingerprint": {"$exists": True},
            "step_grades.0": {"$exists": True},
        }) >= V2_POOL_MIN
    except Exception:
        return False


async def _v2_pick_puzzle(concept: str, tier: str, used_ids: List[str]) -> Optional[Dict[str, Any]]:
    """Pick an unused pool puzzle for (concept, tier). Prefers the exact
    tier (primary before reserve), then falls back to adjacent tiers."""
    # $sample, not find_one. find_one returns natural order, so when the pool
    # only had one primary per (concept, tier) every user met the same puzzle
    # -- and deepening the pool would have changed nothing without this,
    # because doc #1 would still always win.
    for t in _TIER_FALLBACK.get(tier, ["mid", "high", "low"]):
        for reserve in (False, True):
            match = {
                "concept": concept,
                "tier": t,
                "reserve": reserve,
                "puzzle_id": {"$nin": used_ids or []},
            }
            try:
                picked = await db.diagnostic_pool.aggregate([
                    {"$match": match},
                    {"$sample": {"size": 1}},
                    {"$project": {"_id": 0}},
                ]).to_list(1)
            except Exception:  # noqa: BLE001
                picked = None
            if picked:
                return picked[0]
            # $sample can be unavailable on some deployments; never let the
            # diagnostic go empty because of the sampler.
            doc = await db.diagnostic_pool.find_one(match, {"_id": 0})
            if doc:
                return doc
    return None


def _v2_n_user_moves(pool_doc: Dict[str, Any]) -> int:
    return (len(pool_doc.get("moves") or []) + 1) // 2


def _v2_is_multi_move(pool_doc: Dict[str, Any]) -> bool:
    return pool_doc.get("concept") == "calculation" and _v2_n_user_moves(pool_doc) > 1


def _v2_puzzle_payload(pool_doc: Dict[str, Any], *, fen: Optional[str] = None,
                       step: int = 0) -> Dict[str, Any]:
    """Client-safe puzzle view — no solution, no multipv, no rating."""
    fen = fen or pool_doc["fen"]
    try:
        side = "white" if chess.Board(fen).turn == chess.WHITE else "black"
    except Exception:
        side = "white"
    multi = _v2_is_multi_move(pool_doc)
    return {
        "puzzle_id": pool_doc["puzzle_id"],
        "concept": pool_doc["concept"],
        "concept_label": CONCEPT_LABEL.get(pool_doc["concept"], pool_doc["concept"]),
        "question": question_for(pool_doc["concept"], pool_doc.get("themes")),
        "fen": fen,
        "side_to_move": side,
        "multi_move": multi,
        "total_steps": _v2_n_user_moves(pool_doc) if multi else 1,
        "step": step + 1,
    }


def _v2_overall_verdict(step_verdicts: List[str]) -> str:
    """Aggregate a multi-move walk: any MISSING → MISSING, else any
    PARTIAL → PARTIAL, else UNDERSTOOD."""
    if "MISSING" in step_verdicts:
        return "MISSING"
    if "PARTIAL" in step_verdicts:
        return "PARTIAL"
    return "UNDERSTOOD"


# Which tier a player opens on, by rating band. The staircase corrects itself
# after the first answer either way, but opening in the wrong place spends the
# player's patience proving something they already told us: measured on the
# legacy flow, new players got 12% of the FIRST position right and 62% were
# gone by the fifth.
_BAND_TO_TIER = {
    "beginner_low": "low",      # under 1000
    "beginner_high": "mid",     # 1000-1399
    "intermediate": "high",     # 1400-1799
    "advanced": "high",         # 1800+
}


async def _v2_opening_tier(user_id: str) -> str:
    """Open near what the player told us about themselves.

    Onboarding asks a player with no account to place themselves, and stores
    it as `assessed_rating` -- but v2 selection is tiered where the legacy
    flow was difficulty-bucketed, so `_difficulty_order_for` (which reads that
    answer) is never consulted on this path. Without this the answer is
    collected and ignored, and every player starts at mid regardless.

    Falls back to "mid", the historical behaviour, whenever there is no signal
    -- so this can only help.
    """
    try:
        from services.rating_resolver import get_coaching_rating, get_rating_band

        rating = await get_coaching_rating(db, user_id)
        return _BAND_TO_TIER.get(get_rating_band(int(rating)), "mid")
    except Exception:
        return "mid"


async def _v2_start_session(user_id: str) -> Dict[str, Any]:
    """Create a fresh v2 session on the first concept, at the player's tier."""
    concept = CONCEPT_PRIORITY[0]
    tier = await _v2_opening_tier(user_id)
    first = await _v2_pick_puzzle(concept, tier, [])
    if not first:
        return {"status": "no_pool"}

    now = datetime.now(timezone.utc).isoformat()
    await db.diagnostic_sessions.insert_one({
        "user_id": user_id,
        "version": 2,
        "status": "in_progress",
        "started_at": now,
        "completed_at": None,
        "concept_order": list(CONCEPT_PRIORITY),
        # Where this player opens, so every later concept starts in the same
        # place rather than snapping back to mid.
        "opening_tier": tier,
        "concept_index": 0,
        "concept_progress": {},
        "attempts": [],
        "used_puzzle_ids": [first["puzzle_id"]],
        "current": {
            "puzzle_id": first["puzzle_id"],
            "concept": concept,
            "tier": first["tier"],
            "move_idx": 0,
            "fen_current": first["fen"],
            "step_verdicts": [],
        },
    })
    return {
        "status": "in_progress",
        "version": 2,
        "current_index": 1,
        "concepts_total": len(CONCEPT_PRIORITY),
        # Which idea of concepts_total this position belongs to (1-based),
        # for the page's progress through the ideas.
        "concept_number": 1,
        "puzzle": _v2_puzzle_payload(first),
    }


# ─────────────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────────────


@router.get("/status")
async def get_status(user: User = Depends(get_current_user)):
    """Return the user's diagnostic state.

    Status values:
      not_started       - never opened the diagnostic
      in_progress       - has an open session with attempts < 20
      complete          - finished one diagnostic
      superseded        - has 10+ analyzed games; diagnostic skipped
      skipped           - explicitly opted out (re-offer eligible)
    """
    analyzed = await _user_analyzed_game_count(user.user_id)
    if diagnostic_supersedes_after(analyzed):
        return {
            "status": "superseded",
            "analyzed_game_count": analyzed,
            "message": "Real game data is now driving your diagnosis.",
        }

    session = await db.diagnostic_sessions.find_one(
        {"user_id": user.user_id},
        {"_id": 0},
        sort=[("started_at", -1)],
    )
    # A run closed with nothing answered is a run not started: offer it again.
    if not session or (session.get("status") == "complete"
                       and not session.get("attempts")):
        return {"status": "not_started", "analyzed_game_count": analyzed}

    out = {
        "status": session.get("status", "in_progress"),
        "analyzed_game_count": analyzed,
        "attempts_so_far": len(session.get("attempts", [])),
        "total_puzzles": len(session.get("puzzle_ids", [])),
        "started_at": session.get("started_at"),
        "completed_at": session.get("completed_at"),
    }
    if session.get("version") == 2:
        progress = session.get("concept_progress", {})
        out["version"] = 2
        out["total_puzzles"] = None  # adaptive length (20-30)
        out["concepts_total"] = len(session.get("concept_order", CONCEPT_PRIORITY))
        out["concepts_completed"] = sum(
            1 for p in progress.values() if p.get("done")
        )
    return out


@router.post("/start")
async def start_diagnostic(
    force: bool = Query(default=False),
    user: User = Depends(get_current_user),
):
    """Start (or resume) a diagnostic session.

    If the user already has an in_progress session, return the next
    unanswered puzzle from that session instead of creating a new one.

    `force` exists because Mohit could not test the diagnostic on his own
    account: it is superseded at >=10 analyzed games by design, so /start
    returned "superseded" and the person who has to judge the feature could
    never see it. force skips that check and abandons any session in flight,
    so a retake always starts clean.

    Gated to the same owner emails as /admin, reusing that list rather than
    forking a second copy of it, and it only ever touches the caller's own
    session. For anyone else it is silently ignored rather than refused --
    a stray ?force=1 in a URL should do nothing, not error.
    """
    if force:
        from routes.admin import _is_admin_email

        if (user.role in ("super_admin", "admin")
                and _is_admin_email(getattr(user, "email", None))):
            # Score before abandoning. The first version of this just flipped
            # the status, which threw away every answer in the session --
            # Mohit retook the diagnostic and a 20-puzzle run produced no
            # diagnosis at all. That is the exact defect /exit?checkpoint=true
            # was written to fix ("34 of 40 production sessions sat stranded
            # in_progress holding 104 answered puzzles"), reintroduced by a
            # convenience flag.
            stale = await db.diagnostic_sessions.find_one(
                {"user_id": user.user_id, "status": "in_progress"},
                {"_id": 0},
            )
            if stale and (stale.get("attempts") or []):
                try:
                    await feed_diagnosis(db, user.user_id, stale, finished=True)
                except Exception:  # noqa: BLE001
                    logger.exception(
                        "force-retake: scoring the previous session failed")
            await db.diagnostic_sessions.update_many(
                {"user_id": user.user_id, "status": "in_progress"},
                {"$set": {"status": "abandoned"}},
            )
        else:
            force = False

    # Already-complete or superseded users get nothing new from /start
    analyzed = await _user_analyzed_game_count(user.user_id)
    if not force and diagnostic_supersedes_after(analyzed):
        return {"status": "superseded", "message": "Real game data has taken over."}

    existing = await db.diagnostic_sessions.find_one(
        {"user_id": user.user_id, "status": "in_progress"},
        {"_id": 0},
    )

    # V2 resume: hand back the current puzzle mid-session.
    if existing and existing.get("version") == 2:
        cur = existing.get("current") or {}
        pool_doc = await db.diagnostic_pool.find_one(
            {"puzzle_id": cur.get("puzzle_id")}, {"_id": 0}
        )
        if pool_doc:
            return {
                "status": "in_progress",
                "version": 2,
                "current_index": len(existing.get("attempts", [])) + 1,
                "concepts_total": len(existing.get("concept_order", CONCEPT_PRIORITY)),
                "concept_number": int(existing.get("concept_index", 0)) + 1,
                "puzzle": _v2_puzzle_payload(
                    pool_doc,
                    fen=cur.get("fen_current"),
                    step=cur.get("move_idx", 0),
                ),
            }
        # Pool doc vanished (pool rebuilt mid-session) — abandon and restart.
        await db.diagnostic_sessions.update_one(
            {"user_id": user.user_id, "status": "in_progress"},
            {"$set": {"status": "abandoned"}},
        )
        existing = None

    # V2 fresh start whenever the curated pool is ready.
    if not existing and await _v2_pool_ready():
        started = await _v2_start_session(user.user_id)
        if started.get("status") == "in_progress":
            return started
        # pool unusable after all — fall through to legacy below

    if existing:
        attempts_so_far = len(existing.get("attempts", []))
        puzzle_ids = existing.get("puzzle_ids", [])
        if attempts_so_far < len(puzzle_ids):
            next_id = puzzle_ids[attempts_so_far]
            puzzle = await db.community_puzzles.find_one(
                {"_id": _to_objid(next_id)},
                {"_id": 0, "fen": 1, "user_color": 1, "issue_type": 1,
                 "difficulty": 1, "opening_name": 1, "move_number": 1},
            )
            if puzzle:
                puzzle["puzzle_id"] = next_id
                return {
                    "status": "in_progress",
                    "current_index": attempts_so_far + 1,
                    "total": len(puzzle_ids),
                    "puzzle": _strip_puzzle_solution(puzzle),
                }

    # No existing in-progress session, or it's broken — start fresh.
    picks = await select_diagnostic_puzzles(db, user.user_id)
    if not picks:
        # Pool too thin to give a meaningful diagnostic. Be honest, don't
        # ship a 5-puzzle quiz pretending to be a diagnosis.
        return {
            "status": "no_pool",
            "message": "We don't have enough puzzles in your range yet. We'll start your "
                       "diagnosis from your real games as they finish analyzing.",
        }

    now = datetime.now(timezone.utc).isoformat()
    puzzle_ids = [p["puzzle_id"] for p in picks]

    # Persist the question set up front so the user can leave and resume
    # without us picking different puzzles each visit.
    await db.diagnostic_sessions.insert_one({
        "user_id": user.user_id,
        "status": "in_progress",
        "started_at": now,
        "completed_at": None,
        "puzzle_ids": puzzle_ids,
        "attempts": [],
    })

    return {
        "status": "in_progress",
        "current_index": 1,
        "total": len(picks),
        "puzzle": _strip_puzzle_solution(picks[0]),
    }


async def _remember(user_id: str, session: Dict[str, Any], attempt_doc: Dict[str, Any],
                    puzzle: Dict[str, Any]) -> None:
    """Coach memory keeps what this answer proves (introduced, done alone, ...)
    on the idea's topic. Never raises: see coaching_relationship."""
    from services.coaching_relationship import diagnostic_answered

    await diagnostic_answered(db, user_id, session, attempt_doc, puzzle.get("themes"))


async def _v2_record_attempt(user_id: str, session: Dict[str, Any], req: AttemptRequest) -> Dict[str, Any]:
    """V2 attempt: consequence-grade the move, walk multi-move lines,
    apply the consistency gate + tier staircase, and either serve the
    next puzzle or close the session with a diagnosis."""
    cur = session.get("current") or {}
    if req.puzzle_id != cur.get("puzzle_id"):
        raise HTTPException(
            status_code=400,
            detail=f"Puzzle mismatch. Expected {cur.get('puzzle_id')}, got {req.puzzle_id}.",
        )
    puzzle = await db.diagnostic_pool.find_one(
        {"puzzle_id": req.puzzle_id}, {"_id": 0}
    )
    if not puzzle:
        raise HTTPException(status_code=404, detail="Puzzle not found in pool.")

    concept: str = cur.get("concept") or puzzle["concept"]
    tier: str = cur.get("tier") or puzzle["tier"]
    move_idx: int = cur.get("move_idx", 0)
    fen_current: str = cur.get("fen_current") or puzzle["fen"]
    step_verdicts: List[str] = list(cur.get("step_verdicts") or [])
    moves: List[str] = puzzle.get("moves") or []
    n_user_moves = _v2_n_user_moves(puzzle)
    is_multi = _v2_is_multi_move(puzzle)
    solution_uci = moves[move_idx * 2] if move_idx * 2 < len(moves) else moves[0]

    try:
        graded = _grader._grade_move_consequence(
            req.user_move_san,
            puzzle,
            fen_current,
            solution_uci,
        )
    except UnverifiedDiagnosticMove:
        # A legal move nobody has checked yet is our gap, not his mistake:
        # store it ungraded and ask him something else.
        board = chess.Board(fen_current)
        played = DiagnosticGrader.parse_user_move(board, req.user_move_san)
        graded = {
            "verdict": "UNGRADED", "is_exact": False, "cp_loss": None,
            "user_move_san": board.san(played), "solution_san": None,
            "explanation": "Let's try another position.",
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    step_verdicts.append(graded["verdict"])

    # ── multi-move walk (calculation): continue the line only while the
    # user is EXACTLY on the solution — an equivalent-but-different move
    # still counts, but the stored line no longer applies, so we stop.
    more_steps = (move_idx + 1) < n_user_moves
    if is_multi and more_steps and graded["verdict"] == "UNDERSTOOD" and graded["is_exact"]:
        board = chess.Board(fen_current)
        board.push(chess.Move.from_uci(moves[move_idx * 2]))  # user's (solution) move
        opp_reply_san = None
        opp_idx = move_idx * 2 + 1
        if opp_idx < len(moves):
            opp_mv = chess.Move.from_uci(moves[opp_idx])
            opp_reply_san = board.san(opp_mv)
            board.push(opp_mv)
        new_fen = board.fen()
        await db.diagnostic_sessions.update_one(
            {"user_id": user_id, "status": "in_progress"},
            {"$set": {
                "current.move_idx": move_idx + 1,
                "current.fen_current": new_fen,
                "current.step_verdicts": step_verdicts,
            }},
        )
        return {
            "status": "in_progress",
            "puzzle_number": len(session.get("attempts", [])) + 1,
            "concept": concept,
            "verdict": None,  # puzzle not finished yet
            "step_verdict": graded["verdict"],
            "explanation": graded["explanation"],
            "cp_loss": graded["cp_loss"],
            "multi_move": {
                "step": move_idx + 2,
                "total_steps": n_user_moves,
                "opponent_reply_san": opp_reply_san,
                "fen": new_fen,
            },
            "adaptive_triggered": False,
            "puzzle": _v2_puzzle_payload(puzzle, fen=new_fen, step=move_idx + 1),
        }

    # ── puzzle finished: aggregate, record, staircase, gate ──────────
    ungraded = graded["verdict"] == "UNGRADED"
    verdict = "UNGRADED" if ungraded else _v2_overall_verdict(step_verdicts)
    attempt_doc = {
        "puzzle_id": puzzle["puzzle_id"],
        "concept": concept,
        "tier": tier,
        "puzzle_rating": puzzle.get("puzzle_rating"),
        "user_move_san": graded["user_move_san"],
        "solution_san": graded["solution_san"],
        # What was on the board when they answered, and how long they took:
        # the first, unaided answer to exactly this position.
        "fen_shown": fen_current,
        "elapsed_s": req.elapsed_s,
        "verdict": verdict,
        "step_verdicts": step_verdicts if is_multi else None,
        "cp_loss": graded["cp_loss"],
        "explanation": graded["explanation"],
        "attempted_at": datetime.now(timezone.utc).isoformat(),
    }

    progress = session.get("concept_progress", {})
    opening_tier = session.get("opening_tier") or "mid"
    prog = progress.get(concept) or {
        "verdicts": [], "tiers": [], "tier_current": opening_tier, "done": False,
    }
    if not ungraded:
        prog["verdicts"] = list(prog.get("verdicts", [])) + [verdict]
        prog["tiers"] = list(prog.get("tiers", [])) + [tier]
        prog["tier_current"] = next_tier(tier, verdict)
    done, adaptive = concept_done(prog["verdicts"])
    prog["done"] = done
    if done:
        prog["level"] = concept_level(prog["verdicts"])
    progress[concept] = prog

    concept_index = session.get("concept_index", 0)
    concept_order = session.get("concept_order", list(CONCEPT_PRIORITY))
    used_ids = list(session.get("used_puzzle_ids", []))

    # Pick what comes next: adaptive/staircase puzzle in this concept, or the
    # next concept's opener at the tier this player started on.
    next_puzzle = None
    next_concept = concept
    next_tier_name = prog["tier_current"]
    if not done:
        next_puzzle = await _v2_pick_puzzle(concept, next_tier_name, used_ids)
        if not next_puzzle:
            # Pool exhausted for this concept — close it with what we have.
            prog["done"] = True
            prog["level"] = concept_level(prog["verdicts"])
            done, adaptive = True, False
    # ── the floor rule ───────────────────────────────────────────────
    # Missing the lowest tier in FLOOR_MISS_CONCEPTS different concepts with
    # no low-tier pass anywhere means this player is below the pool's floor.
    # Walking the remaining concepts asks another dozen questions whose
    # answers are already known, which is the demoralising half of a
    # diagnostic and the least informative.
    #
    # Applied only at a concept boundary, so nobody is cut off mid-idea, and
    # it leaves next_puzzle as None so the existing session-complete branch
    # scores and returns exactly as it would normally -- a floor stop is a
    # finished diagnostic with a real read, not an abort.
    floor_stop, floor_concepts = (False, [])
    if done:
        floor_stop, floor_concepts = floor_reached(progress)

    if done and not next_puzzle and not floor_stop:
        while concept_index + 1 < len(concept_order) and not next_puzzle:
            concept_index += 1
            next_concept = concept_order[concept_index]
            next_tier_name = opening_tier
            next_puzzle = await _v2_pick_puzzle(
                next_concept, opening_tier, used_ids
            )

    base_update = {
        "concept_progress": progress,
        "concept_index": concept_index,
        # Raw fact, not an interpretation (2026-08-05 residency review):
        # a bare timestamp of the last recorded attempt. Dormancy itself
        # is derived from this at reporting time with whatever cutoff is
        # current -- never stored as a status, so changing the cutoff
        # later costs nothing and loses no information.
        "last_activity_at": datetime.now(timezone.utc).isoformat(),
    }
    if floor_stop:
        # Instrumentation, so FLOOR_MISS_CONCEPTS can be corrected from real
        # runs rather than defended from first principles.
        base_update["floor_stop"] = {
            "concepts": floor_concepts,
            "after_answers": len(session.get("attempts", [])) + 1,
            "threshold": FLOOR_MISS_CONCEPTS,
        }

    # ── session complete ─────────────────────────────────────────────
    if not next_puzzle:
        await db.diagnostic_sessions.update_one(
            {"user_id": user_id, "status": "in_progress"},
            {"$push": {"attempts": attempt_doc}, "$set": base_update},
        )
        await _remember(user_id, session, attempt_doc, puzzle)
        final_session = await db.diagnostic_sessions.find_one(
            {"user_id": user_id, "status": "in_progress"}, {"_id": 0}
        )
        diagnosis = await feed_diagnosis(db, user_id, final_session, finished=True)
        await db.diagnostic_sessions.update_one(
            {"user_id": user_id, "status": "in_progress"},
            {"$set": {
                "status": "complete",
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "diagnosis": diagnosis,
            }},
        )
        return {
            "status": "complete",
            "puzzle_number": len(session.get("attempts", [])) + 1,
            "concept": concept,
            "verdict": verdict,
            "explanation": graded["explanation"],
            "cp_loss": graded["cp_loss"],
            "best_move_san": graded["solution_san"],
        # For the arrow: the same move, from the stored solution line.
        "best_move_uci": solution_uci if graded["solution_san"] else None,
        # The one line under the right move: only what a check proved.
        "why_right": _why_right(fen_current, solution_uci) if graded["solution_san"] else None,
            "concept_progress": {
                concept: prog_symbols(prog),
                "tier_after": TIER_RATING.get(prog["tier_current"], 1200),
            },
            "adaptive_triggered": False,
            "diagnosis": diagnosis,
            "floor_stop": bool(floor_stop),
        }

    # ── more puzzles: persist and serve the next one ─────────────────
    used_ids.append(next_puzzle["puzzle_id"])
    base_update.update({
        "used_puzzle_ids": used_ids,
        "current": {
            "puzzle_id": next_puzzle["puzzle_id"],
            "concept": next_concept,
            "tier": next_puzzle["tier"],
            "move_idx": 0,
            "fen_current": next_puzzle["fen"],
            "step_verdicts": [],
        },
    })
    await db.diagnostic_sessions.update_one(
        {"user_id": user_id, "status": "in_progress"},
        {"$push": {"attempts": attempt_doc}, "$set": base_update},
    )
    await _remember(user_id, session, attempt_doc, puzzle)
    return {
        "status": "in_progress",
        "puzzle_number": len(session.get("attempts", [])) + 1,
        "concept": concept,
        "verdict": verdict,
        "explanation": graded["explanation"],
        "cp_loss": graded["cp_loss"],
        "best_move_san": graded["solution_san"],
        # For the arrow: the same move, from the stored solution line.
        "best_move_uci": solution_uci if graded["solution_san"] else None,
        # The one line under the right move: only what a check proved.
        "why_right": _why_right(fen_current, solution_uci) if graded["solution_san"] else None,
        "concept_progress": {
            concept: prog_symbols(prog),
            "tier_after": TIER_RATING.get(prog["tier_current"], 1200),
        },
        "adaptive_triggered": adaptive,
        "current_index": len(session.get("attempts", [])) + 2,
        "concepts_total": len(concept_order),
        "concept_number": concept_index + 1,
        "puzzle": _v2_puzzle_payload(next_puzzle),
    }


def prog_symbols(prog: Dict[str, Any]) -> List[str]:
    return [VERDICT_SYMBOL.get(v, "?") for v in prog.get("verdicts", [])]


@router.post("/attempt")
async def record_attempt(
    req: AttemptRequest,
    user: User = Depends(get_current_user),
):
    """Record a puzzle attempt. If this was the last puzzle, score the
    full session and return the diagnosis.
    """
    session = await db.diagnostic_sessions.find_one(
        {"user_id": user.user_id, "status": "in_progress"},
        {"_id": 0},
    )
    if not session:
        raise HTTPException(status_code=404, detail="No active diagnostic session.")

    if session.get("version") == 2:
        return await _v2_record_attempt(user.user_id, session, req)

    puzzle_ids: List[str] = session.get("puzzle_ids", [])
    attempts_so_far: int = len(session.get("attempts", []))

    if attempts_so_far >= len(puzzle_ids):
        raise HTTPException(status_code=400, detail="Diagnostic already complete.")

    expected_id = puzzle_ids[attempts_so_far]
    if req.puzzle_id != expected_id:
        # Soft-correct: the user must be on the expected puzzle. Reject
        # out-of-order attempts rather than silently scoring them.
        raise HTTPException(
            status_code=400,
            detail=f"Puzzle order mismatch. Expected {expected_id}, got {req.puzzle_id}.",
        )

    from services.verified_puzzle_runtime import (
        grade_resolved_puzzle,
        resolve_verified_puzzle,
    )

    puzzle = await resolve_verified_puzzle(
        db,
        req.puzzle_id,
        user_id=user.user_id,
    )
    # A position or move we can no longer grade is our gap, not his answer:
    # store it ungraded and move on. It used to be an error page.
    graded: Dict[str, Any] = {}
    try:
        if not puzzle:
            raise LookupError
        board = chess.Board(puzzle["fen"])
        played = DiagnosticGrader.parse_user_move(board, req.user_move_san)
        if played is None:
            raise ValueError("illegal move")
        graded = grade_resolved_puzzle(puzzle, played.uci())
    except LookupError:
        puzzle = puzzle or {}
    except ValueError:
        raise HTTPException(status_code=400, detail="That move is not legal here.")
    is_correct = (bool(graded["correct"])
                  if graded.get("quality") not in (None, "invalid") else None)
    attempt_doc = {
        "puzzle_id": req.puzzle_id,
        "issue_type": puzzle.get("issue_type"),
        "difficulty": puzzle.get("difficulty"),
        "user_move_san": req.user_move_san,
        "best_move_san": graded.get("best_move_san"),
        "is_correct": is_correct,
        "fen_shown": puzzle.get("fen"),
        "elapsed_s": req.elapsed_s,
        "attempted_at": datetime.now(timezone.utc).isoformat(),
    }

    await db.diagnostic_sessions.update_one(
        {"user_id": user.user_id, "status": "in_progress"},
        {"$push": {"attempts": attempt_doc}, "$set": {"last_activity_at": attempt_doc["attempted_at"]}},
    )

    # Done?
    if attempts_so_far + 1 >= len(puzzle_ids):
        # Reload to get the full attempts list including the one we just
        # pushed, then score and persist the diagnosis.
        session = await db.diagnostic_sessions.find_one(
            {"user_id": user.user_id, "status": "in_progress"},
            {"_id": 0},
        )
        # Score AND feed the result into the same weakness pipeline game
        # analysis uses, so the cold-start user's training/home personalize.
        diagnosis = await feed_diagnosis(db, user.user_id, session, finished=True)
        await db.diagnostic_sessions.update_one(
            {"user_id": user.user_id, "status": "in_progress"},
            {"$set": {
                "status": "complete",
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "diagnosis": diagnosis,
            }},
        )
        return {
            "status": "complete",
            "is_correct": is_correct,
            "best_move_san": graded.get("best_move_san"),
            "best_move_uci": puzzle.get("best_move_uci") if graded.get("best_move_san") else None,
            "why_right": _why_right(puzzle.get("fen"), puzzle.get("best_move_uci")),
            "diagnosis": diagnosis,
        }

    # More to go: return the next puzzle (without its answer).
    next_id = puzzle_ids[attempts_so_far + 1]
    next_puzzle = await db.community_puzzles.find_one(
        {"_id": _to_objid(next_id)},
        {"_id": 0, "fen": 1, "user_color": 1, "issue_type": 1,
         "difficulty": 1, "opening_name": 1, "move_number": 1},
    )
    if next_puzzle:
        next_puzzle["puzzle_id"] = next_id
    return {
        "status": "in_progress",
        "is_correct": is_correct,
        "best_move_san": graded.get("best_move_san"),
        "best_move_uci": puzzle.get("best_move_uci") if graded.get("best_move_san") else None,
        "why_right": _why_right(puzzle.get("fen"), puzzle.get("best_move_uci")),
        "current_index": attempts_so_far + 2,
        "total": len(puzzle_ids),
        "puzzle": _strip_puzzle_solution(next_puzzle) if next_puzzle else None,
    }


@router.post("/exit")
async def exit_diagnostic(
    user: User = Depends(get_current_user),
    checkpoint: bool = Query(default=False),
):
    """User left the diagnostic early. Score whatever they solved and STILL
    build their profile from it (partial run nudges the profile, per scope).

    `checkpoint=true` scores the partial run but leaves the session open, for
    the case where the player simply navigated away rather than pressing
    "finish". They get a starting profile from the positions they did answer
    AND can still pick the run up where they left it -- scoring is idempotent
    ("safe to call repeatedly; a longer run just refines the focus"), so
    finishing later only sharpens it.

    Without this, answering some positions and leaving was worth nothing: 34 of
    40 production sessions sat stranded in_progress holding 104 answered
    puzzles, one of them 19 answers deep.
    """
    session = await db.diagnostic_sessions.find_one(
        {"user_id": user.user_id, "status": "in_progress"}, {"_id": 0},
    )
    if not session:
        raise HTTPException(status_code=404, detail="No diagnostic in progress.")
    if not session.get("attempts"):
        # Nothing answered is not a finished diagnostic. Closing it here meant
        # the student was never offered it again.
        return {"status": "in_progress", "diagnosis": None}
    diagnosis = await feed_diagnosis(
        db, user.user_id, session, finished=not checkpoint)
    if checkpoint:
        await db.diagnostic_sessions.update_one(
            {"user_id": user.user_id, "status": "in_progress"},
            {"$set": {
                "diagnosis": diagnosis,
                "checkpointed_at": datetime.now(timezone.utc).isoformat(),
            }},
        )
        return {
            "status": "in_progress",
            "diagnosis": diagnosis,
            "checkpoint": True,
        }
    await db.diagnostic_sessions.update_one(
        {"user_id": user.user_id, "status": "in_progress"},
        {"$set": {
            "status": "complete",
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "diagnosis": diagnosis,
            "exited_early": True,
        }},
    )
    return {
        "status": "complete",
        "diagnosis": diagnosis,
        "exited_early": True,
    }


@router.get("/result")
async def get_result(user: User = Depends(get_current_user)):
    """Fetch the completed diagnosis. 404 if not complete."""
    session = await db.diagnostic_sessions.find_one(
        {"user_id": user.user_id, "status": "complete"},
        {"_id": 0},
        sort=[("completed_at", -1)],
    )
    if not session:
        raise HTTPException(status_code=404, detail="No completed diagnostic.")
    total = (
        len(session.get("attempts", []))
        if session.get("version") == 2
        else len(session.get("puzzle_ids", []))
    )
    return {
        # From the answers, not the stored diagnosis: one stored under the old
        # rules may name a weakness the answers do not support.
        "diagnosis": (read_session(session) if session.get("attempts")
                      else diagnosis_view(session.get("diagnosis"))),
        "completed_at": session.get("completed_at"),
        "total_puzzles": total,
        "version": session.get("version", 1),
    }


@router.post("/skip")
async def skip_diagnostic(user: User = Depends(get_current_user)):
    """User opted out. Mark any in-progress session as skipped so we
    don't reuse the puzzle list; we'll re-offer later if they want."""
    res = await db.diagnostic_sessions.update_one(
        {"user_id": user.user_id, "status": "in_progress"},
        {"$set": {
            "status": "skipped",
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"skipped": res.modified_count > 0}


# ─────────────────────────────────────────────────────────────────────
# Internal: tolerate either ObjectId or string puzzle_id storage
# ─────────────────────────────────────────────────────────────────────


def _to_objid(maybe_id: str):
    """community_puzzles uses ObjectId for _id. Selector returns the
    stringified form; convert back for the find_one query."""
    from bson import ObjectId
    try:
        return ObjectId(maybe_id)
    except Exception:
        # Some older puzzle docs may have string _id values. Fall back.
        return maybe_id


# ═════════════════════════════════════════════════════════════════════
# PROBE PATH -- the AS provider's delivery surface
#
# Added here rather than as a second diagnostic, because this router
# already holds the auth, the no-leakage discipline and the attempt
# storage, and the pack's §2 says not to duplicate working
# infrastructure. What the probe path adds over /start and /attempt:
#
#   * items keyed to CATALOGUE ROWS, not to a concept label
#   * task types beyond "find the move"
#   * confidence captured in the SAME request as the answer, which is
#     the only way it can be before feedback by construction
#   * control items, whose correct answer is "nothing here"
#   * one to three taps, because the measured median on the 20-item run
#     is one answer per session
#
# Endpoints (under /api/diagnostic):
#   GET  /diagnostic/probe/next          one item, answer stripped
#   POST /diagnostic/probe/answer        grade, store, then reveal
#   GET  /diagnostic/probe/observations  what the answers support so far
# ═════════════════════════════════════════════════════════════════════

PROBE_ATTEMPTS = "diagnostic_probe_attempts"


class ProbeAnswerRequest(BaseModel):
    item_id: str
    # A move (SAN or UCI) for move tasks, or "yes"/"no" for a
    # discrimination task. Omitted when answering none / unsure / skip.
    answer: Optional[str] = None
    answered_none: bool = False
    unsure: bool = False
    skipped: bool = False
    hint_shown: bool = False
    elapsed_s: Optional[float] = None
    # Stated probability of being right, 0..1. It arrives WITH the answer
    # and the server is what records that it came before feedback -- a
    # client-supplied "before_feedback" flag would be the client vouching
    # for itself.
    confidence: Optional[float] = None
    # "first_lesson" when the position was served by the new student's first
    # lesson. Stored with the attempt; it also asks for the explanation back.
    context: Optional[str] = None


def _probe_bank():
    from services.detector_probe import load_item_bank
    return load_item_bank()


def _row_title(row_id: Optional[str]) -> str:
    """The title the day card promised, for the row he arrived through.

    Read from `daily_plan.DEVELOP_KINDS`, never copied, so the page he
    lands on cannot drift from the row that sent him. Mohit, 20 Dec: he
    could not tell what the /probe page was for. Empty when he opened
    /probe bare -- then no row promised him anything to repeat.
    """
    if not row_id:
        return ""
    from services.daily_plan import DEVELOP_KINDS, DEVELOP_PROBE_ROW
    if row_id == DEVELOP_PROBE_ROW:
        return str(DEVELOP_KINDS.get("probe", {}).get("title") or "")
    return ""


async def _answered_item_ids(user_id: str) -> set:
    ids = await db[PROBE_ATTEMPTS].distinct("item_id", {"user_id": user_id})
    return set(ids or [])


def _enough_checkmates(attempts: List[Dict[str, Any]], bank: Dict[str, Any]) -> bool:
    """True when two of his last four "What will they play?" questions were
    checkmates, so the next must not be: any five in a row hold at most two.

    Taking turns alone did not keep that. It balances the whole history, so
    three real ones in the first lesson were paid back as MMM, and from 27
    real against 20 checkmates "it's checkmate" would become a good guess
    (coordinator, 20 Dec). Better nothing left to ask than mates only.
    """
    replies = [bank[a["item_id"]] for a in sorted(attempts, key=lambda a: str(a.get("created_at") or ""))
               if a.get("item_id") in bank and bank[a["item_id"]].task == "opponent_reply"]
    return sum(i.answer_is_none for i in replies[-4:]) >= 2


def _in_reach(item, top: int) -> bool:
    """Not far above his level. An item nobody rated is not held back."""
    return item.rating is None or item.rating <= top


async def _probe_attempts_for(user_id: str) -> List[Dict[str, Any]]:
    cur = db[PROBE_ATTEMPTS].find({"user_id": user_id}, {"_id": 0})
    return await cur.to_list(length=2000)


def _as_probe_attempt(doc: Dict[str, Any]):
    from services.detector_probe import ProbeAttempt
    return ProbeAttempt(
        item_id=doc["item_id"],
        user_id=doc["user_id"],
        answer=doc.get("answer"),
        answers=tuple(doc.get("answers") or ()),
        done=bool(doc.get("done")),
        answered_none=bool(doc.get("answered_none")),
        skipped=bool(doc.get("skipped")),
        unsure=bool(doc.get("unsure")),
        elapsed_s=doc.get("elapsed_s"),
        hint_shown=bool(doc.get("hint_shown")),
        retry_index=int(doc.get("retry_index") or 0),
        confidence=doc.get("confidence"),
        confidence_before_feedback=bool(doc.get("confidence_before_feedback")),
    )


async def _first_lesson_rating(user_id: str) -> Optional[int]:
    """What we already know about this student's level, or None.

    Their own games first, then what they told us. A failure here costs a
    less well matched position, so it never costs the lesson.
    """
    try:
        if await db.games.find_one({"user_id": user_id}, {"_id": 1}):
            from services.rating_resolver import resolve_coaching_rating
            found = await resolve_coaching_rating(db, user_id)
            if found.get("source") == "recent_game_median":
                return int(found["rating"])
        from routes.settings import SELF_ASSESSED_LEVELS
        doc = await db.users.find_one(
            {"user_id": user_id}, {"_id": 0, "self_assessed_level": 1}) or {}
        return SELF_ASSESSED_LEVELS.get(doc.get("self_assessed_level"))
    except Exception as exc:
        logger.warning("[first lesson] no rating for %s: %s", user_id, exc)
        return None


async def _first_lesson_lead(user_id: str) -> Optional[str]:
    """The kind of position their stated motivation starts with, or None."""
    from services.onboarding_moments import LEAD_FOR_MOTIVATION
    try:
        doc = await db.users.find_one(
            {"user_id": user_id}, {"_id": 0, "player_motivation": 1}) or {}
        return LEAD_FOR_MOTIVATION.get(doc.get("player_motivation"))
    except Exception as exc:
        logger.warning("[first lesson] no motivation for %s: %s", user_id, exc)
        return None


@router.get("/probe/next")
async def next_probe_item(
    # Plain `None`, not Query(None). FastAPI infers a query parameter
    # for a scalar either way, but Query(None) leaves a Query OBJECT as
    # the Python default, so `row_id is None` is False whenever this is
    # called as an ordinary function -- which silently filtered every
    # item out and served nothing. The tests caught it; nothing in the
    # HTTP path would have.
    row_id: Optional[str] = None,
    # "first_lesson": only positions we can explain, matched to the student.
    context: Optional[str] = None,
    user: User = Depends(get_current_user),
):
    """Serve one unanswered item, with the answer removed.

    Real items and controls are interleaved by the bank's own order and
    nothing in the payload distinguishes them -- see public_item, which
    builds the response by naming what goes out rather than by deleting
    what must not.
    """
    from services.detector_probe import public_item

    bank = _probe_bank()
    if not bank:
        raise HTTPException(status_code=503,
                            detail="no probe item bank is installed")
    done = await _answered_item_ids(user.user_id)
    # Never serve a second item built from a position he has already
    # been shown. Measured on the bank on 2026-12-02: all 40 real
    # opponent_reply items come from the same 40 Lichess puzzles as the
    # 40 board_move items, and all 40 of those prompts state the
    # board_move item's answer in SAN ("You played Rgxf4..."). Serving
    # both measures the second one against someone who has been told,
    # and the arrow added the same day would have drawn it on the board.
    # 100 of the bank's 140 positions are used by one item only, so the
    # exclusion costs a one-answer session nothing.
    seen_positions = {bank[k].position_key() for k in done if k in bank}
    remaining = [i for k, i in sorted(bank.items()) if k not in done
                 and not i.retired
                 and i.position_key() not in seen_positions
                 and (row_id is None or row_id in i.row_ids)]
    # Opened from the day card: his level decides. Until 20 Dec the order was
    # the item id, so a 700 could be given a 2000. The level is the day card's
    # own, and the top is the one every puzzle he gets already has
    # (rating_window). Easier ones stay; a bare /probe is unchanged.
    level: Optional[int] = None
    if row_id is not None:
        from services.daily_plan import student_level
        from services.topic_practice_themes import rating_window
        level = await student_level(db, user.user_id)
        top = rating_window(level)[1]
        remaining = [i for i in remaining if _in_reach(i, top)]
    attempts = await _probe_attempts_for(user.user_id)
    if _enough_checkmates(attempts, bank):
        remaining = [i for i in remaining
                     if not (i.task == "opponent_reply" and i.answer_is_none)]
    if not remaining:
        return {"item": None,
                "remaining": 0,
                "message": "nothing left to ask"}

    from services.onboarding_moments import CONTEXT, choose_moment, load_moments
    if context == CONTEXT:
        moments = load_moments()
        item_id = choose_moment(
            [i.item_id for i in remaining],
            attempts,
            await _first_lesson_rating(user.user_id), moments,
            lead=await _first_lesson_lead(user.user_id))
        if item_id is None:
            return {"item": None, "remaining": 0, "message": "nothing left to ask"}
        return {"item": {**public_item(bank[item_id]),
                         "moment": moments[item_id]["moment"],
                         # What a "notice" question is about, said above the
                         # Yes/No; it names the idea, never the answer.
                         "note": moments[item_id].get("note") or ""},
                "remaining": len([i for i in remaining if i.item_id in moments])}

    # Serve the item belonging to the row we know LEAST about.
    #
    # Plain sorted order put every CG-08-01 control first, so a session
    # that gets one answer -- the measured median on this product -- only
    # ever probed one row, and the other rows stayed at zero forever
    # while the bank looked full. Ordering by evidence held makes the
    # first three taps of a session land on three different rows, which
    # is the only way a one-answer session is worth anything.
    counts: Dict[str, int] = {}
    kind_counts: Dict[tuple, int] = {}
    for doc in attempts:
        item = bank.get(doc.get("item_id"))
        kind = "control" if (item is not None and item.is_control()) else "real"
        for r in (doc.get("row_ids") or []):
            counts[r] = counts.get(r, 0) + 1
            kind_counts[(r, kind)] = kind_counts.get((r, kind), 0) + 1

    def _priority(item) -> tuple:
        rows = item.row_ids or ("",)
        # The row this item would most help.
        row = min(rows, key=lambda r: counts.get(r, 0))
        kind = "control" if item.is_control() else "real"
        # ...and then the KIND of item that row has least of.
        #
        # Without this second term the item_id tiebreak served every real
        # item before any control -- "p1506-" sorts before "p1506c-" --
        # so a session shorter than the whole bank never answered a
        # control, and a row whose observation REQUIRES one abstained
        # forever while looking well supplied. Found by
        # scripts/probe_actor.py on 2026-12-02: the actor who answered
        # all 60 items correctly still got no CG-15-06 verdict.
        # With a row: the one nearest his level, inside that kind.
        far = 0 if level is None else abs(item.rating - level) if item.rating is not None else 10_000
        return (counts.get(row, 0), kind_counts.get((row, kind), 0),
                far, item.item_id)

    remaining.sort(key=_priority)
    chosen = remaining[0]
    return {"item": public_item(chosen),
            "remaining": len(remaining),
            "row_title": _row_title(row_id),
            "serving_row": min(chosen.row_ids or ("",),
                               key=lambda r: counts.get(r, 0))}


@router.post("/probe/answer")
async def answer_probe_item(
    request: ProbeAnswerRequest,
    user: User = Depends(get_current_user),
):
    """Grade one answer, store it, and only then reveal the truth.

    A second answer to the same item is stored as a retry rather than
    replacing the first. The first unaided answer is the measurement;
    letting a later one overwrite it would quietly turn every probe into
    "can he get there eventually", which is a different question.
    """
    from services.detector_probe import grade_attempt

    bank = _probe_bank()
    item = bank.get(request.item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="unknown item")

    prior = await db[PROBE_ATTEMPTS].count_documents(
        {"user_id": user.user_id, "item_id": request.item_id})

    doc: Dict[str, Any] = {
        "user_id": user.user_id,
        "item_id": item.item_id,
        "row_ids": list(item.row_ids),
        "task": item.task,
        "answer": request.answer,
        "answered_none": bool(request.answered_none),
        "unsure": bool(request.unsure),
        "skipped": bool(request.skipped),
        "hint_shown": bool(request.hint_shown),
        "retry_index": prior,
        "elapsed_s": request.elapsed_s,
        "confidence": request.confidence,
        # Set by the SERVER, and only because the number arrived in the
        # same request as the answer. There is no endpoint that accepts a
        # confidence on its own, so there is no way to add one after
        # seeing the verdict.
        "confidence_before_feedback": request.confidence is not None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "item_bank_truth_source": item.truth_source,
    }
    if request.context:
        doc["context"] = request.context

    try:
        outcome = grade_attempt(item, _as_probe_attempt(doc))
    except ValueError as exc:
        # A malformed item should never have been served. Record the
        # answer anyway: losing a real person's answer to our own bug is
        # worse than storing an ungraded one.
        doc["verdict"] = "ungradable"
        doc["grade_error"] = str(exc)
        await db[PROBE_ATTEMPTS].insert_one(dict(doc))
        logger.error("[probe] item %s could not be graded: %s",
                     item.item_id, exc)
        raise HTTPException(status_code=500,
                            detail="this item could not be graded; your "
                                   "answer was saved")

    doc["verdict"] = outcome.verdict
    doc["counts_toward_numerator"] = outcome.counts_toward_numerator
    # How good the reply he named is, and why: read from a table scored
    # offline, never from an engine here. Empty for every other task.
    judged: Dict[str, Any] = {}
    if item.task == "opponent_reply":
        from services.probe_judgement import judge_reply
        judged = judge_reply(item.item_id, item.fen, request.answer,
                             bool(request.answered_none))
        if outcome.verdict in ("correct", "incorrect") and judged["judgement"]:
            doc["judgement"] = judged["judgement"]
    await db[PROBE_ATTEMPTS].insert_one(dict(doc))
    # The answer reaches the coach's memory (Milestone 1 Step 3, part M). Never raises.
    from services.answer_memory import probe_answered

    await probe_answered(db, user.user_id, doc)

    answered = await _answered_item_ids(user.user_id)
    remaining = len([k for k, i in bank.items()
                     if k not in answered and not i.retired])
    out = {
        "verdict": outcome.verdict,
        "counted": outcome.counts_toward_numerator,
        "why_not_counted": outcome.reason,
        # Safe now, and not one moment earlier.
        "accepted_answers": list(item.accept),
        "truth_source": item.truth_source,
        "was_a_control": item.is_control(),
        # The truth was "nothing here": the page says so, since there is no
        # accepted move to show.
        "answer_was_none": bool(item.answer_is_none),
        "remaining": remaining,
        **judged,
    }
    from services.onboarding_moments import CONTEXT, load_moments
    if request.context == CONTEXT and item.item_id in load_moments():
        moment = load_moments()[item.item_id]
        out["explanation"] = moment["why"]
        out["answer_move"] = moment["move"]
    return out


@router.get("/probe/observations")
async def probe_observations(user: User = Depends(get_current_user)):
    """What his answers support so far, abstentions included.

    Abstentions are returned, not filtered out. A row that is simply
    missing from this list reads as a row he passed, and the whole point
    of the AS provider is that an unanswered probe and a passed probe are
    different facts.
    """
    # Importing the catalogue is what REGISTERS the rows. Without it the
    # registry is empty, run_player_detectors has nothing to run, and
    # this endpoint returns no findings AND no abstentions -- which reads
    # exactly like a person with nothing wrong. Found by a test asserting
    # the abstention list is non-empty.
    import services.detector_catalogue  # noqa: F401
    from services.detector_bus import PlayerContext, run_player_detectors

    bank = _probe_bank()
    docs = await _probe_attempts_for(user.user_id)
    attempts = [_as_probe_attempt(d) for d in docs if d.get("item_id") in bank]

    ctx = PlayerContext(user_id=user.user_id,
                        probes={"items": bank, "attempts": attempts})
    rows = ["CG-15-06", "CG-15-08", "CG-24-02"]
    out = run_player_detectors(ctx, only=rows)
    return {
        "answers_recorded": len(docs),
        "supported": out["fired"],
        "abstained": out["skipped"],
        "errors": out["errors"],
        "evidence_mode": "EXERCISE",
        "may_claim_real_behaviour": False,
        "note": ("what he can do when asked. Never what he does when "
                 "nobody asks -- that is the game-mode rows, measured "
                 "separately and never merged with this."),
    }
