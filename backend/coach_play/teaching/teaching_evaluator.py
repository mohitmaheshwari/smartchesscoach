"""
Teaching Evaluator — score candidate moves against a specific intent.

Each intent has its own scoring function that analyzes the RESULTING position
(after the candidate move is played). The score reflects how well the resulting
position serves the teaching intent.

Scoring formula:
    final = intent_score * 0.72 + engine_quality * 0.23 + variety * 0.05
"""

import chess
import random
import logging
from typing import List, Optional

from .types import (
    TeachingIntent, CandidateMove, PositionFeatures,
    IntentScore, PIECE_VALUES,
)
from .pattern_detectors import analyze_position

logger = logging.getLogger(__name__)

# Minimum intent score for feasibility — if no candidate scores above this,
# the intent is not feasible for this position.
MIN_FEASIBILITY_SCORE = 0.3


def score_candidate(
    board: chess.Board,
    candidate: CandidateMove,
    intent: TeachingIntent,
    coach_color: chess.Color,
    best_eval_cp: int,
    max_eval_drop: int = 150,
    user_rating: int = 1200,
    gifts_allowed: bool = False,
) -> IntentScore:
    """
    Score a single candidate move against a specific teaching intent.

    Args:
        board: Position BEFORE the candidate move
        candidate: The move to evaluate
        intent: What we're trying to teach
        coach_color: The color the coach is playing
        best_eval_cp: Best engine eval among all candidates (for normalization)
        max_eval_drop: Maximum eval drop for engine quality normalization
        user_rating: The student's rating, which sets the weight balance
        gifts_allowed: True only when a teaching mode has explicitly asked the
            coach to leave a piece loose. Default False: in an ordinary game the
            coach never hangs material.

    Returns:
        IntentScore with full breakdown
    """
    # 1. Simulate the position after the move
    board_after = board.copy()
    board_after.push(candidate.move)

    # 2. Analyze the resulting position
    features = analyze_position(board_after, coach_color)

    # 3. Score based on intent
    if intent == TeachingIntent.HANGING_PIECE_PUNISHMENT:
        raw_score, sub_scores, explanation = _score_hanging_piece(
            board, board_after, features, candidate, coach_color
        )
    elif intent == TeachingIntent.FORK_OPPORTUNITY:
        raw_score, sub_scores, explanation = _score_fork(
            board, board_after, features, candidate, coach_color
        )
    elif intent == TeachingIntent.THREAT_AWARENESS:
        raw_score, sub_scores, explanation = _score_threat_awareness(
            board, board_after, features, candidate, coach_color
        )
    elif intent == TeachingIntent.PIN_EXPLOITATION:
        raw_score, sub_scores, explanation = _score_pin(
            board, board_after, features, candidate, coach_color
        )
    elif intent == TeachingIntent.SKEWER_OPPORTUNITY:
        raw_score, sub_scores, explanation = _score_skewer(
            board, board_after, features, candidate, coach_color
        )
    elif intent == TeachingIntent.DISCOVERED_ATTACK:
        raw_score, sub_scores, explanation = _score_discovery(
            board, board_after, features, candidate, coach_color
        )
    elif intent == TeachingIntent.OVERLOADED_PIECE:
        raw_score, sub_scores, explanation = _score_overload(
            board, board_after, features, candidate, coach_color
        )
    else:
        raw_score, sub_scores, explanation = 0.0, {}, "Unknown intent"

    # 4. Engine quality: how close is this to the best move?
    eval_drop = best_eval_cp - candidate.eval_cp
    engine_quality = max(0.0, 1.0 - eval_drop / max_eval_drop) if max_eval_drop > 0 else 1.0

    # 5. Small variety factor
    variety = random.uniform(0.0, 1.0)

    # 6. Final score — weight balance scales with rating.
    # Lower-rated students need the coach to play GOOD chess (high engine weight).
    # Higher-rated students can handle more teaching flexibility.
    if user_rating < 1000:
        w_intent, w_engine, w_variety = 0.45, 0.50, 0.05  # Engine dominates
    elif user_rating < 1400:
        w_intent, w_engine, w_variety = 0.55, 0.40, 0.05  # Balanced
    elif user_rating < 1800:
        w_intent, w_engine, w_variety = 0.65, 0.30, 0.05  # Teaching leans in
    else:
        w_intent, w_engine, w_variety = 0.72, 0.23, 0.05  # Teaching dominates

    final = raw_score * w_intent + engine_quality * w_engine + variety * w_variety

    # 7. Soft penalty for low engine rank on non-capture "creation" moves.
    if candidate.eval_rank >= 5 and not board.is_capture(candidate.move):
        rank_penalty = 0.80 if candidate.eval_rank <= 6 else 0.65
        final *= rank_penalty

    # 8. A move that hangs a piece is not played unless a mode asked for it.
    #
    # This used to BOOST such a move by 1.5 whenever the chosen intent was
    # HANGING_PIECE_PUNISHMENT — and that intent is the first one tried for the
    # threat_awareness and coordination clusters (intent_selector.py:27-30,
    # 42-45), so the coach gave material away in ordinary games. Mohit,
    # 2026-12-14: "what level is it playing, it's playing dumb games".
    #
    # _score_hanging_piece below only ever scores the STUDENT's loose pieces, so
    # hanging one of the coach's own does nothing for the intent it was credited
    # to. Nothing in the codebase passes gifts_allowed=True today: a gift is now
    # something a teaching mode has to ask for explicitly, in writing.
    if candidate.hangs_piece:
        if gifts_allowed and intent == TeachingIntent.HANGING_PIECE_PUNISHMENT:
            final *= 1.5  # A mode asked for a piece to be left loose
        else:
            final *= 0.0  # Never hand over material the student did not earn

    return IntentScore(
        intent=intent,
        raw_score=raw_score,
        sub_scores=sub_scores,
        engine_quality=engine_quality,
        final_score=final,
        explanation=explanation,
    )


def score_all_candidates(
    board: chess.Board,
    candidates: List[CandidateMove],
    intent: TeachingIntent,
    coach_color: chess.Color,
    max_eval_drop: int = 150,
    user_rating: int = 1200,
    gifts_allowed: bool = False,
) -> List[IntentScore]:
    """
    Score all candidates against an intent. Returns scores in same order as candidates.
    """
    if not candidates:
        return []

    best_eval = candidates[0].eval_cp  # candidates are sorted best-first

    return [
        score_candidate(
            board, c, intent, coach_color, best_eval, max_eval_drop, user_rating,
            gifts_allowed=gifts_allowed,
        )
        for c in candidates
    ]


def is_intent_feasible(scores: List[IntentScore]) -> bool:
    """
    Check if any candidate scores above the feasibility threshold for this intent.
    """
    return any(s.raw_score >= MIN_FEASIBILITY_SCORE for s in scores)


# ─── INTENT-SPECIFIC SCORERS ────────────────────────────────────


def _score_hanging_piece(
    board_before: chess.Board,
    board_after: chess.Board,
    features: PositionFeatures,
    candidate: CandidateMove,
    coach_color: chess.Color,
) -> tuple:
    """
    Score: does this move leave the student's pieces hanging?

    The coach wants to create positions where the student has
    undefended or underdefended pieces that the coach threatens.

    After this coach move, the student needs to notice their hanging piece
    and defend it (or lose material).
    """
    sub_scores = {}
    student_color = not coach_color

    # 1. Does this move CAPTURE an already-hanging piece? (direct punishment)
    # This is the strongest signal: the student left something hanging,
    # and this move takes it. Score highly when the capture is free.
    capture_punishment = 0.0
    if board_before.is_capture(candidate.move):
        captured = board_before.piece_at(candidate.move.to_square)
        if captured and captured.color == student_color:
            cap_value = PIECE_VALUES.get(captured.piece_type, 0)
            # Was the target undefended before the capture?
            defenders = list(board_before.attackers(student_color, candidate.move.to_square))
            mover = board_before.piece_at(candidate.move.from_square)
            mover_value = PIECE_VALUES.get(mover.piece_type, 0) if mover else 0
            if len(defenders) == 0:
                # Free capture of undefended piece — maximum punishment
                capture_punishment = cap_value * 0.4  # knight=1.2, rook=2.0, queen=3.6
            elif cap_value > mover_value:
                # Winning exchange (e.g. bishop takes queen)
                capture_punishment = (cap_value - mover_value) * 0.3
    sub_scores["capture_punishment"] = min(capture_punishment, 3.0)

    # 2. Does the resulting position leave student pieces hanging? (Socratic)
    undefended_score = 0.0
    for hp in features.opponent_hanging:
        undefended_score += hp.piece_value * 0.3
    sub_scores["undefended"] = min(undefended_score, 2.0)

    underdefended_score = 0.0
    for hp in features.opponent_underdefended:
        underdefended_score += hp.piece_value * 0.15
    sub_scores["underdefended"] = min(underdefended_score, 1.0)

    # 3. Did THIS move create new hanging situations?
    before_hanging = _count_hanging(board_before, student_color)
    after_hanging = len(features.opponent_hanging) + len(features.opponent_underdefended)
    new_threats = max(0, after_hanging - before_hanging)
    sub_scores["new_threats_created"] = min(new_threats * 0.4, 1.0)

    raw_score = (
        sub_scores["capture_punishment"]
        + sub_scores["undefended"]
        + sub_scores["underdefended"]
        + sub_scores["new_threats_created"]
    )
    raw_score = min(raw_score, 4.0)  # Higher cap with more sub-scores

    # Build explanation
    parts = []
    if capture_punishment > 0:
        captured = board_before.piece_at(candidate.move.to_square)
        if captured:
            parts.append(f"captures undefended {chess.piece_name(captured.piece_type)}")
    if features.opponent_hanging:
        names = [chess.piece_name(h.piece_type) for h in features.opponent_hanging]
        parts.append(f"leaves opponent's {', '.join(names)} hanging")
    if features.opponent_underdefended:
        names = [chess.piece_name(h.piece_type) for h in features.opponent_underdefended]
        parts.append(f"makes opponent's {', '.join(names)} underdefended")
    explanation = "; ".join(parts) if parts else "no hanging pieces created"

    return raw_score, sub_scores, explanation


def _score_fork(
    board_before: chess.Board,
    board_after: chess.Board,
    features: PositionFeatures,
    candidate: CandidateMove,
    coach_color: chess.Color,
) -> tuple:
    """
    Score: does this move create a fork (or fork threat)?

    A fork is one piece attacking 2+ valuable targets. The student
    must recognize the double attack and save the more valuable piece.
    """
    sub_scores = {}

    # Direct forks in resulting position
    fork_score = 0.0
    best_fork = None
    for fork in features.fork_opportunities:
        # Higher value targets = more instructive fork
        value = fork.total_target_value * 0.15
        # Knight forks are the most instructive (hardest to see)
        if fork.forker_type == chess.KNIGHT:
            value *= 1.5
        fork_score = max(fork_score, value)
        if best_fork is None or value > best_fork[1]:
            best_fork = (fork, value)
    sub_scores["fork_value"] = min(fork_score, 2.5)

    # Did THIS move create the fork? (vs fork already existed)
    forks_before = _count_forks(board_before, coach_color)
    forks_after = len(features.fork_opportunities)
    new_forks = max(0, forks_after - forks_before)
    sub_scores["new_forks_created"] = min(new_forks * 0.5, 1.0)

    raw_score = sub_scores["fork_value"] + sub_scores["new_forks_created"]
    raw_score = min(raw_score, 3.0)

    # Explanation
    if best_fork:
        fork_info = best_fork[0]
        forker = chess.piece_name(fork_info.forker_type)
        targets = [chess.piece_name(t) for t in fork_info.target_types[:2]]
        explanation = f"coach's {forker} forks opponent's {' and '.join(targets)}"
    else:
        explanation = "no fork created"

    return raw_score, sub_scores, explanation


def _score_threat_awareness(
    board_before: chess.Board,
    board_after: chess.Board,
    features: PositionFeatures,
    candidate: CandidateMove,
    coach_color: chess.Color,
) -> tuple:
    """
    Score: does this move create threats the student must notice?

    Scores threat QUALITY not just quantity:
    - Safe checks (piece not lost) are most valuable
    - Attacks on undefended pieces > attacks on defended pieces
    - Material gain potential matters (threatening a queen > threatening a pawn)
    - New threats (created by THIS move) > pre-existing threats
    """
    sub_scores = {}

    # Checks available (most forcing — student MUST respond)
    sub_scores["checks"] = min(features.checks_available * 0.5, 1.0)

    # Attacks on undefended pieces (strong teaching signal — "you left this hanging")
    sub_scores["attacks_undefended"] = min(features.attacks_on_undefended * 0.5, 1.5)

    # Safe captures that win material (real threats, not just any capture)
    sub_scores["safe_captures"] = min(features.safe_captures * 0.3, 1.0)

    # Material gain potential (threatening a queen is more instructive than a pawn)
    # material_gain is in centipawns: 300 = minor piece, 500 = rook, 900 = queen
    gain_score = min(features.material_gain_possible / 500.0, 1.0)  # normalize to 0-1
    sub_scores["material_gain"] = gain_score

    # Attacks on high-value pieces (queen/rook under direct threat)
    sub_scores["high_value_attacks"] = min(features.high_value_attacks * 0.5, 1.0)

    # NEW threats created by this move (delta from before)
    before = _count_forcing(board_before, coach_color)
    new_safe = max(0, features.safe_captures - before.get("safe_captures", 0))
    new_checks = max(0, features.checks_available - before.get("checks", 0))
    new_undefended = max(0, features.attacks_on_undefended - before.get("attacks_on_undefended", 0))
    sub_scores["new_threats"] = min(
        new_checks * 0.4 + new_safe * 0.3 + new_undefended * 0.4,
        1.5,
    )

    raw_score = (
        sub_scores["checks"]
        + sub_scores["attacks_undefended"]
        + sub_scores["safe_captures"]
        + sub_scores["material_gain"]
        + sub_scores["high_value_attacks"]
        + sub_scores["new_threats"]
    )
    raw_score = min(raw_score, 4.0)  # Higher cap — more sub-scores now

    # Explanation — quality-focused
    parts = []
    if features.checks_available:
        parts.append(f"{features.checks_available} safe checks")
    if features.attacks_on_undefended:
        parts.append(f"{features.attacks_on_undefended} undefended pieces attacked")
    if features.high_value_attacks:
        parts.append(f"threatens {features.high_value_attacks} high-value pieces")
    if features.material_gain_possible > 0:
        parts.append(f"+{features.material_gain_possible}cp gain possible")
    if not parts and features.safe_captures:
        parts.append(f"{features.safe_captures} safe captures")
    explanation = "; ".join(parts) if parts else "no meaningful threats"

    return raw_score, sub_scores, explanation


# ─── HELPERS ────────────────────────────────────────────────────


def _count_hanging(board: chess.Board, victim_color: chess.Color) -> int:
    """Quick count of hanging + underdefended pieces for delta comparison."""
    count = 0
    attacker_color = not victim_color
    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if not piece or piece.color != victim_color or piece.piece_type in (chess.KING, chess.PAWN):
            continue
        attackers = list(board.attackers(attacker_color, sq))
        if not attackers:
            continue
        defenders = list(board.attackers(victim_color, sq))
        if len(defenders) == 0:
            count += 1
        elif len(attackers) > len(defenders):
            cheapest = min(
                (PIECE_VALUES.get(board.piece_at(a).piece_type, 0)
                 for a in attackers if board.piece_at(a)),
                default=99,
            )
            if cheapest < PIECE_VALUES.get(piece.piece_type, 0):
                count += 1
    return count


def _count_forks(board: chess.Board, forker_color: chess.Color) -> int:
    """Quick count of fork patterns for delta comparison."""
    count = 0
    opp = not forker_color
    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if not piece or piece.color != forker_color or piece.piece_type == chess.KING:
            continue
        attacks = board.attacks(sq)
        targets = 0
        for t_sq in attacks:
            t = board.piece_at(t_sq)
            if t and t.color == opp and t.piece_type != chess.PAWN:
                targets += 1
        if targets >= 2:
            count += 1
    return count


def _count_forcing(board: chess.Board, side: chess.Color) -> tuple:
    """Quick count of meaningful forcing moves for delta comparison.
    Uses the same filtered logic as pattern_detectors.count_forcing_moves."""
    from .pattern_detectors import count_forcing_moves
    return count_forcing_moves(board, side)


# ─── NEW INTENT SCORERS (using mistake_classifier data) ───────


def _score_pin(
    board_before: chess.Board,
    board_after: chess.Board,
    features: PositionFeatures,
    candidate: CandidateMove,
    coach_color: chess.Color,
) -> tuple:
    """
    Score: does this coach move create a position where the student
    can pin one of the coach's pieces?

    Absolute pins (to king) are most instructive — piece literally can't move.
    Higher-value pinned pieces score better.
    """
    sub_scores = {}

    # 1. Pin value in resulting position
    pin_val = 0.0
    for pin in features.pin_details:
        v = pin.get("pinned_value", 0) * 0.3
        if pin.get("pin_type") == "absolute":
            v *= 2.0
        if pin.get("pinned_value", 0) >= 5:
            v *= 1.3  # Rook/queen pinned
        pin_val = max(pin_val, v)
    sub_scores["pin_value"] = min(pin_val, 2.5)

    # 2. New pins created by THIS move (delta)
    try:
        from mistake_classifier import find_pins
        pins_before = len(find_pins(board_before, coach_color))
    except Exception:
        pins_before = 0
    new_pins = max(0, features.pin_count - pins_before)
    sub_scores["new_pins"] = min(new_pins * 0.6, 1.5)

    raw_score = min(sub_scores["pin_value"] + sub_scores["new_pins"], 3.5)

    if features.pin_details:
        best = max(features.pin_details, key=lambda p: p.get("pinned_value", 0) * (2 if p.get("pin_type") == "absolute" else 1))
        explanation = f"student can pin {best.get('pinned_piece', 'piece')} to {best.get('pinned_to', 'king')}"
    else:
        explanation = "no pin opportunity"

    return raw_score, sub_scores, explanation


def _score_skewer(
    board_before: chess.Board,
    board_after: chess.Board,
    features: PositionFeatures,
    candidate: CandidateMove,
    coach_color: chess.Color,
) -> tuple:
    """Score: does this coach move create a skewer opportunity for the student?"""
    sub_scores = {}
    student_color = not coach_color

    skewer_val = 0.0
    for s in features.skewer_details:
        v = s.get("gain", 0) * 0.25
        if s.get("is_royal_skewer"):
            v *= 1.5
        skewer_val = max(skewer_val, v)
    sub_scores["skewer_value"] = min(skewer_val, 2.5)

    try:
        from mistake_classifier import find_skewers
        skewers_before = len(find_skewers(board_before, student_color))
    except Exception:
        skewers_before = 0
    new_skewers = max(0, features.skewer_count - skewers_before)
    sub_scores["new_skewers"] = min(new_skewers * 0.6, 1.5)

    raw_score = min(sub_scores["skewer_value"] + sub_scores["new_skewers"], 3.0)

    if features.skewer_details:
        best = max(features.skewer_details, key=lambda s: s.get("gain", 0))
        front = best.get("front_piece", {}).get("piece", "piece")
        behind = best.get("behind_piece", {}).get("piece", "piece")
        explanation = f"student can skewer {front} and {behind}"
    else:
        explanation = "no skewer opportunity"

    return raw_score, sub_scores, explanation


def _score_discovery(
    board_before: chess.Board,
    board_after: chess.Board,
    features: PositionFeatures,
    candidate: CandidateMove,
    coach_color: chess.Color,
) -> tuple:
    """Score: does this coach move create a discovered attack/check for the student?"""
    sub_scores = {}
    student_color = not coach_color

    disc_val = 0.0
    for d in features.discovery_details:
        target = d.get("discovered_target", {})
        v = target.get("value", 0) * 0.2
        if d.get("is_discovered_check"):
            v = 2.0  # Discovered check is the ultimate teaching moment
        if d.get("is_double_attack"):
            v *= 1.3  # Blocker also threatens something
        disc_val = max(disc_val, v)
    sub_scores["discovery_value"] = min(disc_val, 2.5)

    try:
        from mistake_classifier import find_discovered_attacks
        disc_before = len(find_discovered_attacks(board_before, student_color))
    except Exception:
        disc_before = 0
    new_disc = max(0, features.discovery_count - disc_before)
    sub_scores["new_discoveries"] = min(new_disc * 0.7, 1.5)

    raw_score = min(sub_scores["discovery_value"] + sub_scores["new_discoveries"], 3.5)

    if features.discovery_details:
        best = max(features.discovery_details, key=lambda d: (d.get("is_discovered_check", False), d.get("total_threat_value", 0)))
        mover = best.get("moving_piece", {}).get("piece", "piece")
        target = best.get("discovered_target", {}).get("piece", "piece")
        if best.get("is_discovered_check"):
            explanation = f"student can make a discovered check by moving {mover}"
        else:
            explanation = f"student can reveal attack on {target} by moving {mover}"
    else:
        explanation = "no discovered attack opportunity"

    return raw_score, sub_scores, explanation


def _score_overload(
    board_before: chess.Board,
    board_after: chess.Board,
    features: PositionFeatures,
    candidate: CandidateMove,
    coach_color: chess.Color,
) -> tuple:
    """Score: does this coach move create an overloaded piece the student can exploit?"""
    sub_scores = {}

    ol_val = 0.0
    for o in features.overload_details:
        v = o.get("total_defended_value", 0) * 0.15
        if o.get("is_critical"):
            v *= 1.5  # Has pieces with no other defender
        if o.get("num_defended", 0) >= 3:
            v *= 1.3
        ol_val = max(ol_val, v)
    sub_scores["overload_value"] = min(ol_val, 2.5)

    try:
        from mistake_classifier import find_overloaded_defenders
        ol_before = len(find_overloaded_defenders(board_before, coach_color))
    except Exception:
        ol_before = 0
    new_ol = max(0, features.overloaded_count - ol_before)
    sub_scores["new_overloads"] = min(new_ol * 0.5, 1.0)

    raw_score = min(sub_scores["overload_value"] + sub_scores["new_overloads"], 3.0)

    if features.overload_details:
        best = max(features.overload_details, key=lambda o: o.get("total_defended_value", 0))
        defender = best.get("defender_piece", "piece")
        defended = [d.get("piece", "piece") for d in best.get("defending", [])[:2]]
        explanation = f"{defender} overloaded — defending {', '.join(defended)}"
    else:
        explanation = "no overloaded piece"

    return raw_score, sub_scores, explanation
