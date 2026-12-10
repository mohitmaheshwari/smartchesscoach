"""
Pattern Decay Service
=====================

Implements recency-weighted scoring for mistake patterns.
Instead of raw counts, each occurrence decays based on how many games ago
it happened, and consecutive clean games provide recovery credit.

States:
  - ACTIVE:   score > 2, clean streak < 2  → "X times recently. Let's fix it."
  - DECLINING: score 1-2, clean streak >= 3 → "Was a problem (X), clean for Y games."
  - FADING:   score < 1                    → Don't prioritize this pattern.

Recovery credit sources:
  1. Consecutive clean games (historical — one clean game = 0.3 credit)
  2. Correct training-puzzle attempts for the pattern (new — 3 solves = 1 game
     of credit, i.e. 0.1 per solve, capped at 1.0 to prevent puzzle-farming
     from neutralizing a real pattern).

The puzzle-solve recovery closes the coaching loop: the product vision is
"your mistakes become your training, and the system knows when you've
stopped making them" — training success must count toward graduation.
"""

import logging
from typing import Dict, List, Optional, Tuple

from services.helped_games import NOT_HELPED

logger = logging.getLogger(__name__)

DECAY_RATE = 0.85  # Each game back multiplies by this
RECOVERY_CREDIT_PER_GAME = 0.3  # Each consecutive clean game subtracts this
RECOVERY_CREDIT_PER_PUZZLE = 0.1  # A solved training puzzle — smaller than a game
MAX_PUZZLE_RECOVERY = 1.0  # Cap: puzzle-farming can't fully erase a pattern


def compute_pattern_scores(
    enriched_games: List[Dict],
    max_games: int = 20,
    puzzle_recoveries: Optional[Dict[str, int]] = None,
) -> Dict[str, Dict]:
    """
    Given a list of enriched games (newest first), compute
    recency-weighted scores for each cognitive gap pattern.

    Args:
        enriched_games: list of games (newest first), each with `cognitive_gaps` list
        max_games: cap on games considered
        puzzle_recoveries: optional {pattern: correct_solve_count} — if provided,
            each solve contributes RECOVERY_CREDIT_PER_PUZZLE to that pattern's
            effective score reduction (capped at MAX_PUZZLE_RECOVERY).

    Returns: {
        "piece_safety": {
            "raw_count": 8,
            "weighted_score": 3.2,          # after ALL recovery (clean games + puzzles)
            "clean_streak": 0,
            "state": "active",
            "display_count": 3,
            "puzzle_recovery_applied": 0.5, # new: how much the puzzle path contributed
            "games_with_pattern": [game_id1, game_id2, ...],
        },
        ...
    }
    """
    if puzzle_recoveries is None:
        puzzle_recoveries = {}
    games = enriched_games[:max_games]

    # First pass: collect all patterns and their per-game presence
    all_patterns = set()
    for g in games:
        for gap in g.get("cognitive_gaps", []):
            all_patterns.add(gap)

    scores = {}
    for pattern in all_patterns:
        weighted = 0.0
        raw_count = 0
        clean_streak = 0
        clean_streak_set = False
        games_with = []

        for i, g in enumerate(games):
            has_pattern = pattern in g.get("cognitive_gaps", [])

            if has_pattern:
                weight = DECAY_RATE ** i
                weighted += weight
                raw_count += 1
                games_with.append(g.get("game_id", ""))
                if not clean_streak_set:
                    clean_streak_set = True  # streak broken
            else:
                if not clean_streak_set:
                    clean_streak += 1

        # Apply recovery credit from clean games
        game_recovery = clean_streak * RECOVERY_CREDIT_PER_GAME

        # Apply recovery credit from correct puzzle attempts (capped)
        solves_for_pattern = puzzle_recoveries.get(pattern, 0)
        puzzle_recovery = min(
            solves_for_pattern * RECOVERY_CREDIT_PER_PUZZLE,
            MAX_PUZZLE_RECOVERY,
        )

        effective_score = max(0, weighted - game_recovery - puzzle_recovery)

        # Determine state
        if effective_score < 1:
            state = "fading"
        elif clean_streak >= 3 and effective_score <= 2:
            state = "declining"
        else:
            state = "active"

        # Display count: round the effective score to a human-friendly integer
        display_count = max(1, round(effective_score)) if raw_count > 0 else 0

        # Recent count (last 15 games only)
        recent_raw = sum(
            1 for g in games[:15]
            if pattern in g.get("cognitive_gaps", [])
        )

        scores[pattern] = {
            "raw_count": raw_count,
            "recent_raw": recent_raw,
            "weighted_score": round(effective_score, 2),
            "clean_streak": clean_streak,
            "state": state,
            "display_count": display_count,
            "puzzle_solves": solves_for_pattern,
            "puzzle_recovery_applied": round(puzzle_recovery, 2),
            "games_with_pattern": games_with,
        }

    return scores


async def get_puzzle_recoveries(
    db,
    user_id: str,
    lookback_days: int = 30,
) -> Dict[str, int]:
    """Count correct puzzle attempts per pattern in the recent window.

    Used by compute_pattern_scores to give users credit for practicing their
    weaknesses. Only CORRECT attempts count; incorrect ones don't penalize.

    Returns: {pattern_name: num_correct_attempts}
    """
    from datetime import datetime, timezone, timedelta

    if db is None or not user_id:
        return {}

    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()

    recoveries: Dict[str, int] = {}
    try:
        cursor = db.puzzle_recovery_credits.find(
            {
                "user_id": user_id,
                "created_at": {"$gte": cutoff},
            },
            {"_id": 0, "weakness_type": 1},
        )
        async for a in cursor:
            pat = a.get("weakness_type")
            if pat and pat != "unknown":
                recoveries[pat] = recoveries.get(pat, 0) + 1
    except Exception as e:
        logger.debug(f"get_puzzle_recoveries failed for {user_id}: {e}")
    return recoveries


async def build_decay_games(db, user_id: str, max_games: int = 20) -> List[Dict]:
    """Newest-first analyzed games with their cognitive_gaps — the minimal
    shape compute_pattern_scores needs. Date order uses date_played
    normalized from the chess.com '2026.03.01' format."""
    games = await db.games.find(
        {"user_id": user_id, "is_analyzed": True, **NOT_HELPED},
        {"_id": 0, "game_id": 1, "date_played": 1},
    ).to_list(None)

    # This used to normalise date_played to YYYY-MM-DD and sort on that, which
    # collapses every game played on the same day into a tie. That is not an
    # edge case: 96% of one real user's 655 dated games share a day with
    # another, and their busiest day holds 18. Decay multiplies by DECAY_RATE
    # per GAME back, so a tie hands out those weights in whatever order Mongo
    # returned the rows -- and the resulting pattern scores choose the user's
    # focus. services/game_dates.py orders within a day and owns the two
    # date formats.
    from services.game_dates import sort_games_by_played_at

    ordered = sort_games_by_played_at(games, newest_first=True)[: max_games * 2]
    ids = [g["game_id"] for g in ordered]

    analyses = await db.game_analyses.find(
        {"game_id": {"$in": ids}},
        {"_id": 0, "game_id": 1, "stockfish_analysis.move_evaluations": 1},
    ).to_list(None)
    gaps_by_game = {}
    for a in analyses:
        moves = a.get("stockfish_analysis", {}).get("move_evaluations", [])
        gaps = {m.get("cognitive_gap") for m in moves
                if m.get("cognitive_gap") and not m.get("is_opponent_move")}
        gaps_by_game[a["game_id"]] = sorted(gaps)

    out = []
    for g in ordered:
        if g["game_id"] in gaps_by_game:
            out.append({"game_id": g["game_id"],
                        "cognitive_gaps": gaps_by_game[g["game_id"]]})
        if len(out) >= max_games:
            break
    return out


async def refresh_user_pattern_decay(db, user_id: str) -> Dict[str, Dict]:
    """Recompute decay scores WITH puzzle recoveries and PERSIST them to
    db.user_pattern_decay (2026-07-14). Previously the analysis worker computed
    scores with empty recoveries and threw the result away — training success
    never fed back into any stored state. Called by the worker after each
    analysis and by the puzzle-attempt route after each correct solve, so both
    playing and training move the persisted state immediately."""
    from datetime import datetime, timezone

    games = await build_decay_games(db, user_id)
    recoveries = await get_puzzle_recoveries(db, user_id)
    scores = compute_pattern_scores(games, puzzle_recoveries=recoveries)
    try:
        await db.user_pattern_decay.replace_one(
            {"user_id": user_id},
            {
                "user_id": user_id,
                "scores": scores,
                "puzzle_recoveries": recoveries,
                "games_considered": len(games),
                "computed_at": datetime.now(timezone.utc).isoformat(),
            },
            upsert=True,
        )
    except Exception as e:
        logger.warning(f"persist user_pattern_decay failed for {user_id}: {e}")
    return scores


def build_pick_message(
    pattern: str,
    score_data: Dict,
    game: Dict,
) -> str:
    """Build the coach's pick reason message based on pattern state."""
    readable = pattern.replace("_", " ")
    state = score_data["state"]
    display = score_data["display_count"]
    clean = score_data["clean_streak"]
    lesson = game.get("lesson", "")

    if state == "declining":
        msg = (
            f"This used to be a problem — {readable} showed up {score_data['recent_raw']} times recently, "
            f"but you've been clean for {clean} game{'s' if clean != 1 else ''}. "
            f"Let's lock it in with one more review."
        )
    elif state == "active":
        if lesson:
            msg = f'I keep seeing this pattern: "{lesson}" — {display} time{"s" if display != 1 else ""} recently. Let\'s fix it here.'
        else:
            msg = f"You've made this mistake ({readable}) {display} time{'s' if display != 1 else ''} recently. Let's fix it here."
    else:
        msg = f"A past pattern ({readable}) — worth a quick refresh."

    return msg


def pick_best_game(
    unreviewed: List[Dict],
    pattern_scores: Dict[str, Dict],
) -> Tuple[Dict, str, str, Dict]:
    """
    Pick the best unreviewed game to review based on pattern scores.

    Returns: (game, pick_reason, pattern_key, score_data) or (None, "", "", {})
    """
    best_game = None
    best_reason = ""
    best_pattern = ""
    best_score_data = {}
    best_effective = -1

    for g in unreviewed:
        # Skip clean wins
        if g.get("result") == "W" and g.get("blunders", 0) == 0:
            continue

        for gap in g.get("cognitive_gaps", []):
            sd = pattern_scores.get(gap)
            if not sd or sd["state"] == "fading":
                continue
            if sd["weighted_score"] > best_effective:
                best_effective = sd["weighted_score"]
                best_game = g
                best_pattern = gap
                best_score_data = sd

    if best_game and best_pattern:
        best_reason = build_pick_message(best_pattern, best_score_data, best_game)

    return best_game, best_reason, best_pattern, best_score_data
