"""
Diagnostic onboarding service — 20-puzzle warm-up that produces a real
diagnosis when the user has no analyzed games OR while their imported
games are still in the Stockfish queue.

Spec: memory/project_diagnostic_onboarding_20_puzzles.md
  - 20 puzzles, stratified across community_puzzles issue_types
  - No time pressure, no gamification
  - Output: rating estimate range + per-category strengths/growth-areas
  - After 10+ real-game analyses land, real-game data supersedes this.

Public API:
    select_diagnostic_puzzles(db, user_id) -> List[Dict]
    score_diagnostic(attempts) -> Dict
    coerce_diagnosis_voice(diagnosis) -> Dict   (voice hygiene pass)
"""

from __future__ import annotations

import logging
import random
import hashlib
import json
from typing import Any, Dict, List, Optional

from services.verified_puzzle_admission import (
    AdmissionStatus,
    stored_verdict_is_structurally_current,
)

logger = logging.getLogger(__name__)

# Issue types worth probing. Roughly ordered from "everyone has this gap"
# to "more advanced." The selector tries to cover all 7; if an issue type
# has zero approved puzzles we silently skip it.
DIAGNOSTIC_ISSUE_TYPES: List[str] = [
    "piece_safety",
    "tactical_oversight",
    "missed_tactic",
    "calculation_depth",
    "king_safety",
    "piece_activity",
    "opening_knowledge",
]

# Friendly labels for diagnosis output. Keep concrete, no jargon.
ISSUE_TYPE_LABEL: Dict[str, str] = {
    "piece_safety": "Spotting hanging pieces",
    "tactical_oversight": "Seeing tactics",
    "missed_tactic": "Forks, pins, and skewers",
    "calculation_depth": "Calculating a few moves ahead",
    "king_safety": "Keeping your king safe",
    "piece_activity": "Activating pieces",
    "opening_knowledge": "Opening principles",
}

TARGET_PUZZLES = 20
MIN_PER_CATEGORY = 1   # If a category exists at all, include at least one
MAX_PER_CATEGORY = 4   # Avoid drowning one category


async def _fetch_approved_pool(
    db, user_id: str
) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    """Return {issue_type: {difficulty: [puzzle_doc, ...]}} for approved
    community puzzles the user hasn't already attempted. Two-level
    nesting so the selector can pull across difficulty buckets within
    a category — that's how the diagnostic probes depth, not just
    pattern recognition.
    """
    # Exclude puzzles the user has previously attempted (e.g. from
    # /training/pattern flows) — keep the diagnostic fresh.
    attempted_ids: set = set()
    async for a in db.puzzle_attempts.find(
        {"user_id": user_id}, {"_id": 0, "puzzle_id": 1}
    ):
        pid = a.get("puzzle_id")
        if pid:
            attempted_ids.add(pid)

    by_issue: Dict[str, Dict[str, List[Dict[str, Any]]]] = {
        it: {"beginner": [], "intermediate": [], "advanced": []}
        for it in DIAGNOSTIC_ISSUE_TYPES
    }

    cursor = db.community_puzzles.find(
        {"approved": True, "issue_type": {"$in": DIAGNOSTIC_ISSUE_TYPES}},
        {
            "_id": 1,
            "fen": 1,
            "best_move_san": 1,
            "best_move_uci": 1,
            "issue_type": 1,
            "difficulty": 1,
            "user_color": 1,
            "opening_name": 1,
            "move_number": 1,
            "cp_loss": 1,
            "verified_admission": 1,
        },
    )
    async for p in cursor:
        pid = str(p.get("_id"))
        if pid in attempted_ids:
            continue
        if (
            not p.get("fen")
            or not p.get("best_move_san")
            or not stored_verdict_is_structurally_current(p)
            or (p.get("verified_admission") or {}).get("status")
            == AdmissionStatus.QUARANTINE.value
        ):
            continue
        p["puzzle_id"] = pid
        p.pop("_id", None)
        it = p.get("issue_type")
        diff = p.get("difficulty")
        if it in by_issue and diff in by_issue[it]:
            by_issue[it][diff].append(p)

    # Within each category+difficulty bucket, larger cp_loss = louder
    # mistake = easier to spot. Order by descending cp_loss so the
    # selector picks the clearer instances first.
    for cat in by_issue.values():
        for diff_list in cat.values():
            diff_list.sort(key=lambda d: -(d.get("cp_loss") or 0))
    return by_issue


# Which difficulty a player should meet FIRST, by band. The buckets are the
# same three; only the order changes, and the order is what the player
# experiences, because phase 1 takes one of each in this sequence.
#
# Selection used a fixed ("beginner", "intermediate", "advanced") for
# everybody and never consulted a rating at all. Measured on production, new
# players got 12% of the FIRST position right and 19% overall, and 62% were
# gone by the fifth. You cannot diagnose someone who has stopped answering.
# With three buckets and four possible answers, two beginner-ish answers
# honestly start the same way. What must not happen -- and did in the first
# draft -- is three of the four collapsing to the historical order, which
# would make asking the question theatre.
_DIFFICULTY_ORDER_BY_BAND = {
    "beginner_low":  ("beginner", "intermediate", "advanced"),
    "beginner_high": ("intermediate", "beginner", "advanced"),
    "intermediate":  ("intermediate", "advanced", "beginner"),
    "advanced":      ("advanced", "intermediate", "beginner"),
}


async def _difficulty_order_for(db, user_id: str) -> tuple:
    """Start a player near their own level, then spread out from there.

    Reads the canonical rating (rating_resolver), which picks up the
    self-assessed level onboarding now collects when there is no account to
    read. With no signal at all this returns the historical order, so a user
    we know nothing about is no worse off than before.
    """
    try:
        from services.rating_resolver import get_coaching_rating, get_rating_band

        rating = await get_coaching_rating(db, user_id)
        band = get_rating_band(int(rating))
    except Exception:
        return ("beginner", "intermediate", "advanced")
    order = _DIFFICULTY_ORDER_BY_BAND.get(band)
    if not order:
        return ("beginner", "intermediate", "advanced")
    # De-duplicate while keeping first-seen order: the weighting above is
    # expressed by REPEATING a bucket, but the loops below want each bucket
    # once. The repeats decide which comes first.
    seen = []
    for difficulty in order:
        if difficulty not in seen:
            seen.append(difficulty)
    return tuple(seen)


async def select_diagnostic_puzzles(db, user_id: str) -> List[Dict[str, Any]]:
    """Pick up to 20 stratified puzzles for the diagnostic. Each category
    contributes a SPREAD across difficulty buckets — that's what makes
    it a depth probe rather than a pattern-recognition pop-quiz.

    Stable order (caller persists the list and walks it). Returns []
    if the pool is too thin for even a useful diagnostic.
    """
    pool = await _fetch_approved_pool(db, user_id)

    # Drop categories that have nothing at any difficulty.
    non_empty = {
        it: cat for it, cat in pool.items()
        if any(cat[d] for d in ("beginner", "intermediate", "advanced"))
    }
    if not non_empty:
        return []

    diff_order = await _difficulty_order_for(db, user_id)
    n_cats = len(non_empty)
    base_per_cat = max(MIN_PER_CATEGORY, TARGET_PUZZLES // n_cats)
    base_per_cat = min(base_per_cat, MAX_PER_CATEGORY)

    # Phase 1: for each category, take one of each difficulty until we
    # hit base_per_cat. This is the depth-probe step. If a difficulty
    # bucket is empty, fall through to whichever has stock.
    picked: List[Dict[str, Any]] = []
    leftovers: Dict[str, Dict[str, List[Dict[str, Any]]]] = {
        it: {d: list(lst) for d, lst in cat.items()} for it, cat in non_empty.items()
    }

    for it, cat in non_empty.items():
        taken = 0
        # First pass: try one of each difficulty (depth probe)
        for d in diff_order:
            if taken >= base_per_cat:
                break
            if leftovers[it][d]:
                picked.append(leftovers[it][d].pop(0))
                taken += 1
        # Second pass: top up from any difficulty if base_per_cat > 3
        while taken < base_per_cat:
            took = False
            for d in diff_order:
                if leftovers[it][d]:
                    picked.append(leftovers[it][d].pop(0))
                    taken += 1
                    took = True
                    break
            if not took:
                break

    # Phase 2: round-robin top-up to TARGET_PUZZLES across categories.
    cat_cycle = [it for it in non_empty.keys()
                 if any(leftovers[it][d] for d in diff_order)]
    while len(picked) < TARGET_PUZZLES and cat_cycle:
        it = cat_cycle[0]
        took = False
        for d in diff_order:
            if leftovers[it][d]:
                picked.append(leftovers[it][d].pop(0))
                took = True
                break
        if any(leftovers[it][d] for d in diff_order):
            cat_cycle.append(cat_cycle.pop(0))
        else:
            cat_cycle.pop(0)
        if not took:
            continue

    # Phase 3: interleave so the user doesn't see 3 consecutive same-
    # category puzzles. Round-robin across categories.
    by_cat: Dict[str, List[Dict[str, Any]]] = {}
    for p in picked:
        by_cat.setdefault(p["issue_type"], []).append(p)
    ordered: List[Dict[str, Any]] = []
    cats = list(by_cat.keys())
    while any(by_cat[c] for c in cats):
        for c in cats:
            if by_cat[c]:
                ordered.append(by_cat[c].pop(0))

    return ordered[:TARGET_PUZZLES]


def _rating_estimate(correct_total: int, total: int, weighted_score: float) -> Dict[str, int]:
    """Map raw correct count + difficulty-weighted score to a rating range.

    Weighted score: each correct puzzle contributes 1.0 (beginner) /
    1.3 (intermediate) / 1.6 (advanced). Max score with 20 puzzles
    depends on the difficulty mix; we normalize against the actual
    available max from the attempt set.
    """
    if total <= 0:
        return {"low": 600, "high": 900}

    # Bin by accuracy + weighted score
    pct = correct_total / total
    if pct < 0.20:
        return {"low": 600, "high": 800}
    if pct < 0.35:
        return {"low": 700, "high": 950}
    if pct < 0.50:
        return {"low": 850, "high": 1100}
    if pct < 0.65:
        return {"low": 1000, "high": 1250}
    if pct < 0.80:
        return {"low": 1200, "high": 1450}
    if pct < 0.90:
        return {"low": 1400, "high": 1650}
    return {"low": 1600, "high": 1900}


def _category_label(correct: int, total: int) -> str:
    """Map per-category correct/total to a strength label. No "X%"
    gamification per [[no-gamification]] — descriptive, not percentage."""
    if total == 0:
        return "Not tested"
    pct = correct / total
    if pct >= 0.80:
        return "Strong"
    if pct >= 0.50:
        return "Mixed"
    return "Needs work"


def diagnosis_view(diagnosis: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """One shape for the result screen, whichever scorer produced the result.

    The two scorers emit different field names for the same ideas:

        score_diagnostic    (v1)  per_category / summary_line / growth_areas
        score_diagnostic_v2 (v2)  per_concept  / summary      / headline_gap

    The result card reads the v2 names only. Every player is currently served
    the v1 flow -- the v2 pool gate (`pool_version: 2` + frozen grades) matches
    0 of the 60 pool documents -- so after answering twenty positions the card
    found `per_concept` undefined, rendered no rows, hid the "where we'll
    start" panel and showed an empty lede under the headline "Here's what I
    understand about your chess."

    Normalising here rather than in the card keeps it true for the stored
    diagnoses too, which /diagnostic/result serves back long after scoring.
    """
    if not isinstance(diagnosis, dict):
        return {}
    if diagnosis.get("per_concept"):
        return diagnosis  # already the shape the card reads

    per_category = diagnosis.get("per_category") or {}
    if not per_category:
        return diagnosis

    # "Strong" / "Needs work" / anything else -> the card's three levels.
    level_for = {"Strong": "solid", "Needs work": "missing"}
    per_concept: Dict[str, Any] = {}
    headline_gap = diagnosis.get("headline_gap")
    for key, cat in per_category.items():
        if not isinstance(cat, dict):
            continue
        level = level_for.get(str(cat.get("label") or ""), "developing")
        per_concept[key] = {
            "level": level,
            "display_name": cat.get("display_name"),
            "correct": cat.get("correct"),
            "total": cat.get("total"),
        }
        # The card routes to /training/pattern/<headline_gap>, so this has to
        # be the issue_type KEY -- growth_areas holds display names.
        if headline_gap is None and level == "missing":
            headline_gap = key

    view = dict(diagnosis)
    view["per_concept"] = per_concept
    view["headline_gap"] = headline_gap
    view["summary"] = diagnosis.get("summary") or diagnosis.get("summary_line") or ""
    return view


def score_diagnostic(attempts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Score a completed diagnostic. attempts is the list stored on the
    session; each entry has at minimum: issue_type, difficulty, is_correct.
    Returns the diagnosis dict that goes onto the session + dashboard.
    """
    if not attempts:
        return {
            "rating_estimate": {"low": 600, "high": 900},
            "per_category": {},
            "strengths": [],
            "growth_areas": [],
            "summary_line": "Not enough data yet. Play a few games and we'll build a real picture.",
            "total_correct": 0,
            "total_attempted": 0,
        }

    diff_weight = {"beginner": 1.0, "intermediate": 1.3, "advanced": 1.6}
    correct_total = sum(1 for a in attempts if a.get("is_correct"))
    weighted = sum(
        diff_weight.get(a.get("difficulty", "intermediate"), 1.0)
        for a in attempts if a.get("is_correct")
    )

    # Per-category tally
    per_cat: Dict[str, Dict[str, Any]] = {}
    for a in attempts:
        it = a.get("issue_type")
        if not it:
            continue
        cat = per_cat.setdefault(it, {"correct": 0, "total": 0})
        cat["total"] += 1
        if a.get("is_correct"):
            cat["correct"] += 1

    for it, cat in per_cat.items():
        cat["label"] = _category_label(cat["correct"], cat["total"])
        cat["display_name"] = ISSUE_TYPE_LABEL.get(it, it)

    strengths = [
        per_cat[it]["display_name"]
        for it in per_cat
        if per_cat[it]["label"] == "Strong"
    ]
    growth_areas = [
        per_cat[it]["display_name"]
        for it in per_cat
        if per_cat[it]["label"] == "Needs work"
    ]

    rating_band = _rating_estimate(correct_total, len(attempts), weighted)

    # Voice-pass summary: concrete, no gamification, no "score!"
    # Four shapes depending on whether the user showed clear strengths
    # and/or clear growth areas.
    if strengths and growth_areas:
        summary = (
            f"Strong signal in {strengths[0].lower()}. "
            f"The clearest place to grow: {growth_areas[0].lower()}."
        )
    elif strengths and not growth_areas:
        summary = (
            f"Strong signal in {strengths[0].lower()}. "
            f"A few real games will sharpen the rest of the picture."
        )
    elif growth_areas and not strengths:
        summary = (
            f"Mixed results across the board. "
            f"The clearest place to grow: {growth_areas[0].lower()}."
        )
    else:
        summary = "Mixed across the board. A few real games will sharpen this picture."

    return {
        "rating_estimate": rating_band,
        "per_category": per_cat,
        "strengths": strengths,
        "growth_areas": growth_areas,
        "summary_line": summary,
        "total_correct": correct_total,
        "total_attempted": len(attempts),
    }


# ── What a finished diagnostic tells the rest of the coaching ───────────────
# services/diagnostic_reader.py decides what the answers showed. This only
# passes that on, to the two places game analysis already writes to:
# player_profiles.top_weaknesses and coach_memory.learning.current_focus.

# idea -> (category, subcategory) for top_weaknesses, and the focus key.
# No category = the taxonomy has no honest name for it, so none is written:
# missing a tactic in an endgame is not "king activity neglect".
_IDEA_FEED: Dict[str, tuple] = {
    "threat_response": (("tactical", "one_move_blunders"), "ignore_threat"),
    "piece_safety": (("tactical", "one_move_blunders"), "hanging_piece"),
    "mate_patterns": (None, "forced_mate"),
    "fork": (("tactical", "fork_misses"), "missed_fork"),
    "pin": (("tactical", "pin_blindness"), "missed_pin"),
    "skewer": (("tactical", "skewer_blindness"), "missed_skewer"),
    "discovered_attack": (("tactical", "discovered_attack_misses"), "missed_discovery"),
    "tactics": (None, "missed_tactic"),
    "calculation": (None, "calculation_depth"),
    "king_safety": (("king_safety", "exposing_own_king"), "king_safety"),
    "piece_activity": (("strategic", "poor_piece_activity"), "piece_activity"),
    "opening": (None, "opening_knowledge"),
    "endgame": (None, "endgame_technique"),
    "winning_technique": (None, "failed_conversion"),
}


def read_session(session: Dict[str, Any]) -> Dict[str, Any]:
    """The result card for one session, worked out from its saved answers.

    Worked out on read as well as on finish, so a run scored under the old
    rules (one miss = a weakness, "worst" area on a perfect run) shows the
    student the corrected result without rewriting the record.
    """
    from services.diagnostic_reader import read_diagnostic

    if session.get("version") == 2:
        scored = score_diagnostic_v2({**session, "attempts": [
            a for a in session.get("attempts") or [] if a.get("verdict") != "UNGRADED"]})
    else:
        scored = score_diagnostic([a for a in session.get("attempts") or []
                                   if a.get("is_correct") is not None])
    reading = read_diagnostic([session])
    asked = [i for i in reading["ideas"] if i["showed"] not in ("not_asked", "skipped")]
    strong = [i["name"] for i in asked if i["showed"] == "alone" and i["sure"]]
    weak = [i["name"] for i in asked if i["weakness"]]
    step = reading["next"]
    summary = _student_summary(asked, strong, step)
    return {
        **scored,
        "per_concept": {i["key"]: {"level": _card_level(i), "display_name": i["name"]}
                        for i in asked},
        "headline_gap": step["idea"] if step and step["kind"] == "lesson" else None,
        "next": step,
        "strengths": strong,
        "growth_areas": weak,
        "summary": summary,
        "summary_line": summary,
        "total_attempted": reading["answered"],
        **({} if reading["answered"] else {"rating_estimate": None}),
    }


def _card_level(idea: Dict[str, Any]) -> str:
    if idea["weakness"]:
        return "missing"
    if idea["showed"] == "alone" and idea["sure"]:
        return "solid"
    return "question" if idea["showed"] == "missed" else "developing"


def _student_summary(asked: List[Dict[str, Any]], strong: List[str],
                     step: Optional[Dict[str, Any]]) -> str:
    """Read by the student: simple words, no numbers, never a "worst" idea."""
    if not asked:
        return ""
    kind = step["kind"] if step else None
    if kind == "lesson":
        first = f"{strong[0]} went well. " if strong else ""
        return f"{first}Next, we'll work on {step['name'].lower()}."
    if kind == "ask_again":
        return "Thank you. I'd like to ask about one idea again."
    if all(not i["counts"][o] for i in asked for o in ("missed", "nearly", "with_help")):
        return "You found everything I asked." + (" Let's try harder ones." if step else "")
    return "Thank you. Now I'd like to see you play."


async def feed_diagnosis(db, user_id: str, session: Dict[str, Any], *,
                         finished: bool) -> Dict[str, Any]:
    """Score a run and pass on the one weakness it settled, if it settled one.

    `finished=False` (the student walked away mid-run) may set the focus but
    never counts a weakness: that counter only goes up, so counting on every
    visit turned one miss into a habit. Once he has enough analysed games the
    games lead, and nothing is passed on at all.
    """
    diagnosis = read_session(session)
    gap = diagnosis["headline_gap"]
    if not gap:
        return diagnosis
    games = await db.game_analyses.count_documents({"user_id": user_id}, limit=10)
    if diagnostic_supersedes_after(games):
        return diagnosis

    weakness, focus = _IDEA_FEED[gap]
    if weakness and finished:
        from player_profile_service import update_weakness_tracking, get_or_create_profile

        # A new student has no player_profiles doc, and update_weakness_tracking
        # no-ops without one.
        u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1})
        await get_or_create_profile(db, user_id, (u or {}).get("name") or "Player")
        try:
            await update_weakness_tracking(
                db, user_id, [{"category": weakness[0], "subcategory": weakness[1]}])
        except Exception as e:  # never let a wiring hiccup break the diagnostic
            logger.warning(f"diagnostic->weakness write failed for {user_id}: {e}")

    await db.coach_memory.update_one(
        {"user_id": user_id},
        {"$set": {"learning.current_focus": focus, "learning.focus_source": "diagnostic"}},
        upsert=True,
    )
    return diagnosis


def diagnostic_supersedes_after(num_analyzed_games: int) -> bool:
    """When enough real games are analyzed, the diagnostic stops being
    the primary signal. Spec: 10 games."""
    return num_analyzed_games >= 10


# ═════════════════════════════════════════════════════════════════════
# Diagnostic V2 — consequence-graded, staircase-tiered, concept-gated.
#
# Puzzles come from the curated `diagnostic_pool` collection
# (built offline by scripts/build_diagnostic_pool.py: 10 concepts x
# 3 rating tiers, each engine-verified single-idea with precomputed
# multipv baselines). Grading is by CONSEQUENCE, not exact-match:
# the user's move is evaluated and classified UNDERSTOOD / PARTIAL /
# MISSING against the precomputed solution eval.
# ═════════════════════════════════════════════════════════════════════

import chess as _chess

# Priority order = fundamentals first. Doubles as the headline-gap
# tie-break: the earliest concept in this list with the worst level wins.
CONCEPT_PRIORITY: List[str] = [
    "threat_response",
    "piece_safety",
    "mate_patterns",
    "fork",
    "pin",
    "skewer",
    # Mohit asked for this one by name: "we also have the detector which is
    # also shipped for discovered attack, add some from that". The Lichess
    # source carries 182/500+/500+ gated puzzles at low/mid/high, so it is
    # the only genuinely missing concept -- backRankMate already sits inside
    # mate_patterns and mateIn2 inside calculation.
    "discovered_attack",
    "calculation",
    "opening",
    "endgame",
    "winning_technique",
]

# Mohit, looking at the live diagnostic: "it asks me this, i thought it would
# ask me something like find this, or find that exact thing, at least to know
# what i really know."
#
# Every puzzle printed the same line -- "What would you play here?" -- even
# though the payload already carried the concept. The pool docs know they are
# a fork or a back-rank mate; the screen just never said so.
#
# The questions themselves are NOT rewritten here. They are the ones already
# authored in services/onboarding_puzzle_builder.py, pulled by family, so the
# two surfaces cannot drift into two different ways of asking the same thing.
#
# Worth being explicit about the trade, because it is a real one: naming the
# motif tells the player what kind of move to look for, so this measures
# whether they can EXECUTE a pattern rather than whether they SPOT it
# unprompted. For a 600-1500 player that is the more useful reading -- "what
# would you play" mostly separates strong from weak and says little about
# where to coach them -- but it is a choice, and it can be reversed by
# dropping the question from the payload.
_CONCEPT_QUESTION_FAMILY: Dict[str, str] = {
    "fork": "find_the_fork",
    "pin": "find_the_pin",
    "skewer": "find_the_skewer",
}

# Where the theme on the individual puzzle says more than its concept does.
_THEME_QUESTION_FAMILY: Dict[str, str] = {
    "mateIn1": "mate_in_one",
    "backRankMate": "back_rank_mate",
    "mateIn2": "mate_in_two",
    "mateIn3": "mate_in_three",
    "hangingPiece": "take_the_free_piece",
}

# Concepts with no authored family. Deliberately claim only what the theme
# guarantees -- "you are winning, convert it" would be a lie on a puzzle that
# only holds a draw.
_CONCEPT_QUESTION_FALLBACK: Dict[str, str] = {
    "discovered_attack": (
        "One move here opens an attack from a piece that does not move "
        "itself. Find it."),
    "threat_response": (
        "They are threatening something. Find the move that deals with it."),
    "piece_safety": "One of these pieces is in danger. Find the best move.",
    "mate_patterns": "There is a mate here. Find the move that starts it.",
    "calculation": "One line here wins by force. Find the first move.",
    # Not "opening principles": these are tactics that happen early, so the
    # question claims only that much. A principles test is not what a
    # deflection on move 9 can support.
    "opening": "Still the opening. Find the strongest move.",
    "endgame": "An endgame. Find the strongest move.",
    "winning_technique": (
        "You are better here. Find the move that makes it count."),
}


def question_for(concept: str, themes: Optional[List[str]] = None) -> str:
    """The line printed above the board, per puzzle."""
    family = None
    for theme in (themes or []):
        if theme in _THEME_QUESTION_FAMILY:
            family = _THEME_QUESTION_FAMILY[theme]
            break
    if family is None:
        family = _CONCEPT_QUESTION_FAMILY.get(concept)
    if family:
        try:
            from services.onboarding_puzzle_builder import _FAMILIES

            spec = _FAMILIES.get(family) or {}
            authored = spec.get("question")
            if authored:
                return str(authored)
        except Exception:  # noqa: BLE001
            pass
    return _CONCEPT_QUESTION_FALLBACK.get(
        concept, "What would you play here?")


CONCEPT_LABEL: Dict[str, str] = {
    "threat_response": "Answering threats",
    "piece_safety": "Keeping pieces safe",
    "mate_patterns": "Spotting checkmates",
    "fork": "Forks",
    "discovered_attack": "Discovered attacks",
    "pin": "Pins",
    "skewer": "Skewers",
    "calculation": "Calculating a few moves ahead",
    "opening": "Opening play",
    "endgame": "Endgame technique",
    "winning_technique": "Converting a winning position",
}

TIER_RATING: Dict[str, int] = {"low": 800, "mid": 1200, "high": 1600}
_TIER_UP = {"low": "mid", "mid": "high", "high": "high"}
_TIER_DOWN = {"low": "low", "mid": "low", "high": "mid"}

VERDICT_SYMBOL = {"UNDERSTOOD": "✓", "PARTIAL": "≈", "MISSING": "✗"}

# Mate-score convention shared with stockfish_service / the pool script.
_MATE_CP_BASE = 10000

_PIECE_NAME = {
    _chess.PAWN: "pawn", _chess.KNIGHT: "knight", _chess.BISHOP: "bishop",
    _chess.ROOK: "rook", _chess.QUEEN: "queen", _chess.KING: "king",
}


def _grading_thresholds(puzzle_rating: int) -> tuple:
    """(partial_threshold, missing_threshold) in cp — same bands as
    rating_resolver.MOVE_CLASSIFY_THRESHOLDS (inaccuracy/mistake edges)."""
    r = puzzle_rating or 1200
    if r < 1000:
        return 100, 300
    if r < 1400:
        return 75, 200
    if r < 1800:
        return 50, 150
    return 30, 100


def _eval_sign(cp: float) -> int:
    """Coarse winning/equal/losing bucket, solver POV."""
    if cp > 50:
        return 1
    if cp < -50:
        return -1
    return 0


DIAGNOSTIC_GRADE_VERSION = "diagnostic_frozen_grades.v1"


def classify_diagnostic_eval(
    solution_eval: int,
    eval_after: int,
    puzzle_rating: Optional[int],
) -> tuple[str, int]:
    """Classify an offline engine comparison; safe to share with the builder."""
    cp_loss = int(solution_eval) - int(eval_after)
    partial_th, missing_th = _grading_thresholds(puzzle_rating)
    sign_unchanged = _eval_sign(eval_after) >= _eval_sign(solution_eval)
    if eval_after >= solution_eval - 50 or (
        sign_unchanged and cp_loss < partial_th
    ):
        verdict = "UNDERSTOOD"
    elif sign_unchanged and cp_loss < missing_th:
        verdict = "PARTIAL"
    else:
        verdict = "MISSING"
    return verdict, max(0, cp_loss)


def diagnostic_grade_fingerprint(puzzle: Dict[str, Any]) -> str:
    """Bind frozen grades to the exact position, line, rating, and move map."""
    payload = {
        "grade_version": puzzle.get("grade_version"),
        "puzzle_id": puzzle.get("puzzle_id"),
        "fen": puzzle.get("fen"),
        "moves": puzzle.get("moves") or [],
        "puzzle_rating": puzzle.get("puzzle_rating"),
        "step_grades": puzzle.get("step_grades") or [],
    }
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def frozen_diagnostic_grades_are_current(puzzle: Dict[str, Any]) -> bool:
    return bool(
        puzzle.get("grade_version") == DIAGNOSTIC_GRADE_VERSION
        and puzzle.get("grade_fingerprint")
        and puzzle.get("grade_fingerprint") == diagnostic_grade_fingerprint(puzzle)
        and puzzle.get("step_grades")
    )


class UnverifiedDiagnosticMove(ValueError):
    """The pool has no content-bound offline truth for this legal move."""


class DiagnosticGrader:
    """Grade solely from content-bound evaluations produced offline."""

    # ── move parsing ────────────────────────────────────────────────

    @staticmethod
    def parse_user_move(board: "_chess.Board", user_move: str) -> Optional["_chess.Move"]:
        """Accept SAN ('Nxd5', 'O-O') or UCI ('e2e4'). None if illegal."""
        try:
            return board.parse_san(user_move)
        except Exception:
            pass
        try:
            mv = _chess.Move.from_uci(user_move)
            if mv in board.legal_moves:
                return mv
        except Exception:
            pass
        return None

    # ── core grading ────────────────────────────────────────────────

    def _grade_move_consequence(
        self,
        user_move: str,
        puzzle: Dict[str, Any],
        fen: Optional[str] = None,
        solution_uci: Optional[str] = None,
        solution_eval_override: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Grade one move. `fen`/`solution_uci` default to the puzzle's
        starting position + first solution move; the multi-move walk
        passes the current mid-line position instead.

        Returns {"verdict", "cp_loss", "eval_after", "explanation",
                 "is_exact", "user_move_san", "solution_san"}.
        """
        fen = fen or puzzle["fen"]
        board = _chess.Board(fen)
        solver = board.turn
        solution_uci = solution_uci or puzzle["moves"][puzzle.get("user_move_idx", 0)]
        sol_move = _chess.Move.from_uci(solution_uci)
        solution_san = board.san(sol_move)

        user_mv = self.parse_user_move(board, user_move)
        if user_mv is None:
            raise ValueError(f"Illegal or unparseable move: {user_move}")
        user_san = board.san(user_mv)

        if not frozen_diagnostic_grades_are_current(puzzle):
            raise UnverifiedDiagnosticMove(
                "This diagnostic position needs an offline verification refresh."
            )
        wanted_fen = " ".join(board.fen().split()[:4])
        step = next(
            (
                item
                for item in (puzzle.get("step_grades") or [])
                if " ".join(str(item.get("fen") or "").split()[:4]) == wanted_fen
                and item.get("solution_uci") == solution_uci
            ),
            None,
        )
        frozen = (step or {}).get("grade_by_uci", {}).get(user_mv.uci())
        if not frozen:
            raise UnverifiedDiagnosticMove(
                "This legal move is missing from the offline verification map."
            )
        is_exact = user_mv.uci() == solution_uci
        verdict = "UNDERSTOOD" if is_exact else str(frozen.get("verdict"))
        cp_loss = 0 if is_exact else int(frozen.get("cp_loss") or 0)
        eval_after = int(frozen.get("eval_after_cp") or 0)

        return {
            "verdict": verdict,
            "cp_loss": cp_loss,
            "eval_after": eval_after,
            "is_exact": is_exact,
            "source": "offline_frozen",
            "user_move_san": user_san,
            "solution_san": solution_san,
            "explanation": self._generate_verdict_explanation(
                puzzle, user_san, solution_san, verdict,
                is_exact=is_exact, eval_after=eval_after, fen=fen,
                solution_uci=solution_uci,
            ),
        }

    # ── explanation copy (deterministic, no jargon beyond fork/pin/skewer) ──

    @staticmethod
    def _solution_facts(fen: str, solution_uci: str) -> Dict[str, Any]:
        """Board facts about the solution move, for the outcome clause."""
        facts = {"captures": None, "gives_check": False, "is_mate": False}
        try:
            board = _chess.Board(fen)
            mv = _chess.Move.from_uci(solution_uci)
            target = board.piece_at(mv.to_square)
            if board.is_en_passant(mv):
                facts["captures"] = "pawn"
            elif target:
                facts["captures"] = _PIECE_NAME.get(target.piece_type)
            board.push(mv)
            facts["is_mate"] = board.is_checkmate()
            facts["gives_check"] = board.is_check()
        except Exception:
            pass
        return facts

    @staticmethod
    def _outcome_clause(facts: Dict[str, Any]) -> str:
        if facts.get("is_mate"):
            return "is checkmate"
        cap = facts.get("captures")
        if cap and facts.get("gives_check"):
            return f"wins the {cap} with check"
        if cap:
            return f"wins the {cap}"
        if facts.get("gives_check"):
            return "keeps the pressure on with check"
        return "was the strongest idea here"

    _UNDERSTOOD_TAIL = {
        "fork": "that's exactly the fork.",
        "discovered_attack": "the attack came from the piece that stayed.",
        "pin": "the pin made it work.",
        "skewer": "that's the skewer.",
        "mate_patterns": "you saw the mate.",
        "piece_safety": "nothing left hanging.",
        "threat_response": "threat handled.",
        "calculation": "you saw the line through.",
        "opening": "you found it early.",
        "endgame": "clean technique.",
        "winning_technique": "that keeps the win in hand.",
    }

    def _generate_verdict_explanation(
        self, puzzle: Dict[str, Any], user_san: str, solution_san: str,
        verdict: str, *, is_exact: bool, eval_after: int, fen: str,
        solution_uci: str,
    ) -> str:
        concept = puzzle.get("concept", "")
        facts = self._solution_facts(fen, solution_uci)
        outcome = self._outcome_clause(facts)

        if verdict == "UNDERSTOOD":
            if is_exact:
                tail = self._UNDERSTOOD_TAIL.get(concept, "well spotted.")
                return f"{solution_san} {outcome} — {tail}"
            return (
                f"{user_san} works too — it keeps you on top. "
                f"Our line was {solution_san}."
            )

        if verdict == "PARTIAL":
            return (
                f"{user_san} doesn't give anything big away, but "
                f"{solution_san} {outcome} — worth a second look."
            )

        # MISSING
        if concept == "threat_response" and _eval_sign(eval_after) < 0:
            consequence = "the threat is still hanging over you"
        elif _eval_sign(eval_after) < 0:
            consequence = "your opponent takes over"
        elif _eval_sign(eval_after) == 0:
            consequence = "the advantage is gone"
        else:
            consequence = "most of your edge slips away"
        if facts.get("is_mate"):
            idea = f"The idea was {solution_san} — checkmate on the spot."
        elif outcome == "was the strongest idea here":
            idea = f"The idea was {solution_san}."
        else:
            idea = f"The idea was {solution_san} — it {outcome}."
        return f"{idea} After {user_san}, {consequence}."


# ── consistency gating + difficulty staircase ────────────────────────


# How many DIFFERENT concepts a player must miss at the lowest tier, with no
# low-tier pass anywhere, before the diagnostic stops asking.
#
# THIS NUMBER IS NOT DATA-DERIVED. It is a starting value. The honest reason:
# there are 15 v2 sessions on record from 11 users, median length 2 answers,
# and only 5 of them contain even two low-tier misses. That is enough to see
# the shape of the drop-off and nowhere near enough to fit a threshold to.
# Every floor stop is recorded on the session (`floor_stop`) so the number can
# be corrected from real runs instead of argued about.
FLOOR_MISS_CONCEPTS = 3


def floor_reached(concept_progress: Optional[Dict[str, Any]]) -> tuple:
    """(stop, concepts_missed_at_the_floor).

    The pool bottoms out at 800. A player missing the lowest tier in three
    different concepts, having never passed one, is below that floor -- and
    every further low-tier puzzle confirms something already known while the
    discouragement keeps accruing. Information per puzzle has gone to roughly
    zero; the cost has not.

    A single low-tier pass anywhere cancels it. Someone who solves a low fork
    and then misses three low mates is not below the floor, they have a gap,
    and a gap is the thing the diagnostic exists to find.
    """
    missed: List[str] = []
    for name, prog in (concept_progress or {}).items():
        verdicts = (prog or {}).get("verdicts") or []
        tiers = (prog or {}).get("tiers") or []
        for verdict, tier in zip(verdicts, tiers):
            if tier != "low":
                continue
            if verdict == "UNDERSTOOD":
                return False, []
            if verdict == "MISSING" and name not in missed:
                missed.append(name)
    return len(missed) >= FLOOR_MISS_CONCEPTS, missed


def next_tier(tier: str, verdict: str) -> str:
    """UNDERSTOOD → up a tier, MISSING → down, PARTIAL → repeat."""
    if verdict == "UNDERSTOOD":
        return _TIER_UP.get(tier, "high")
    if verdict == "MISSING":
        return _TIER_DOWN.get(tier, "low")
    return tier


def concept_done(verdicts: List[str]) -> tuple:
    """(done, adaptive_triggered_now).

    [U,U] or [M,M] → done after 2. Anything else at 2 → adaptive third
    puzzle. After 3 (or more) → done regardless."""
    n = len(verdicts)
    if n >= 3:
        return True, False
    if n == 2:
        if verdicts[0] == verdicts[1] and verdicts[0] in ("UNDERSTOOD", "MISSING"):
            return True, False
        return False, True
    return False, False


def concept_level(verdicts: List[str]) -> str:
    """solid / developing / missing from the verdict list."""
    if not verdicts:
        return "untested"
    score = sum(
        1.0 if v == "UNDERSTOOD" else 0.5 if v == "PARTIAL" else 0.0
        for v in verdicts
    ) / len(verdicts)
    if score >= 0.75:
        return "solid"
    if score >= 0.35:
        return "developing"
    return "missing"


def _round25(x: float) -> int:
    return int(round(x / 25.0) * 25)


def estimate_rating_v2(attempts: List[Dict[str, Any]]) -> Dict[str, int]:
    """Staircase midpoint of (highest tier passed, lowest tier failed)."""
    passed = [a.get("puzzle_rating") or TIER_RATING.get(a.get("tier"), 1200)
              for a in attempts if a.get("verdict") == "UNDERSTOOD"]
    failed = [a.get("puzzle_rating") or TIER_RATING.get(a.get("tier"), 1200)
              for a in attempts if a.get("verdict") == "MISSING"]
    if passed and failed:
        mid = (max(passed) + min(failed)) / 2.0
    elif passed:
        mid = max(passed) + 150
    elif failed:
        mid = min(failed) - 200
    else:
        partial = [a.get("puzzle_rating") or 1000 for a in attempts]
        mid = sum(partial) / len(partial) if partial else 1000
    mid = max(700, min(1800, mid))
    return {"low": _round25(mid - 100), "high": _round25(mid + 100)}


def score_diagnostic_v2(session: Dict[str, Any]) -> Dict[str, Any]:
    """Build the final diagnosis from a v2 session document."""
    attempts = session.get("attempts", [])
    progress = session.get("concept_progress", {})

    per_concept: Dict[str, Any] = {}
    for concept in CONCEPT_PRIORITY:
        prog = progress.get(concept)
        if not prog or not prog.get("verdicts"):
            continue
        verdicts = prog["verdicts"]
        tiers = prog.get("tiers", [])
        tier_passed = None
        for v, t in zip(verdicts, tiers):
            if v == "UNDERSTOOD":
                r = TIER_RATING.get(t, t if isinstance(t, int) else 1200)
                tier_passed = max(tier_passed or 0, r) or r
        per_concept[concept] = {
            "level": concept_level(verdicts),
            "verdicts": [VERDICT_SYMBOL.get(v, "?") for v in verdicts],
            "tier_passed": tier_passed,
            "display_name": CONCEPT_LABEL.get(concept, concept),
        }

    headline_gap = None
    for want in ("missing", "developing"):
        for concept in CONCEPT_PRIORITY:
            if per_concept.get(concept, {}).get("level") == want:
                headline_gap = concept
                break
        if headline_gap:
            break

    n_missing = sum(1 for a in attempts if a.get("verdict") == "MISSING")
    blunder_rate = round(n_missing / len(attempts), 2) if attempts else 0.0

    solid = [per_concept[c]["display_name"] for c in per_concept
             if per_concept[c]["level"] == "solid"]
    if headline_gap and solid:
        summary = (
            f"You handled {solid[0].lower()} well. The clearest place to "
            f"grow: {CONCEPT_LABEL[headline_gap].lower()} — that's where "
            f"we'll start."
        )
    elif headline_gap:
        summary = (
            f"The clearest place to grow: "
            f"{CONCEPT_LABEL[headline_gap].lower()} — that's where we'll start."
        )
    elif solid:
        summary = (
            f"Strong across the board, especially {solid[0].lower()}. "
            f"A few real games will sharpen the picture."
        )
    else:
        summary = "Mixed across the board. A few real games will sharpen this picture."

    return {
        "version": 2,
        "rating_estimate": estimate_rating_v2(attempts),
        "per_concept": per_concept,
        "headline_gap": headline_gap,
        "summary": summary,
        "blunder_rate": blunder_rate,
        "total_attempted": len(attempts),
    }


# ── the one line under the right move (the diagnostic page, after a miss) ──

# The smallest proved material gain the reason line will name (a minor piece).
MIN_PROVED_GAIN_CP = 300


def proved_reason(fen: str, solution_uci: Optional[str]) -> Optional[str]:
    """Why the right move works, in one line, only when a check proves it.

    Checkmate is read off the board. A capture is said to win something only
    when caption_facts.legal_exchange_gain proves the exchange on that square
    comes out ahead AND nothing else is lost at once elsewhere
    (_capture_is_refuted_elsewhere) -- the same checks the game review uses.
    Anything else returns None, and the page shows the move with no reason.
    Never written by an LLM.
    """
    from services.caption_facts import (
        PIECE_VALUE_CP, _capture_is_refuted_elsewhere, legal_exchange_gain)
    try:
        board = _chess.Board(fen)
        move = _chess.Move.from_uci(str(solution_uci or ""))
        if move not in board.legal_moves:
            return None
        san = board.san(move)
        after = board.copy(stack=False)
        after.push(move)
        if after.is_checkmate():
            return f"{san} is checkmate."
        if not board.is_capture(move):
            return None
        captured = (_chess.PAWN if board.is_en_passant(move)
                    else board.piece_type_at(move.to_square))
        worth = PIECE_VALUE_CP.get(captured, 0)
        gain = legal_exchange_gain(board, move.to_square, board.turn, first_move=move)
        # Under a minor piece the capture is rarely why the move is right:
        # graded on the first-lesson bank, every pawn grab (Rgxf4, Bxh2+,
        # Qxf2+) sat on a +3..+4.6 engine score that came from what follows.
        # True but not the reason is still not the reason, so say nothing.
        if gain < MIN_PROVED_GAIN_CP:
            return None
        if _capture_is_refuted_elsewhere(board, move, gain, not board.turn):
            return None
        if gain >= worth:
            return f"{san} wins the {_PIECE_NAME.get(captured, 'piece')}."
        return f"{san} comes out ahead in the trade."
    except Exception:  # a reason we cannot prove is a reason we do not give
        return None
