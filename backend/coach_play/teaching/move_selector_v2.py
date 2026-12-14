"""
Teaching Move Selector v2 — Position-based, intent-driven.

Replaces the label-based v1 selector. The pipeline:
1. Generate safe candidate moves (Stockfish, soft eval filter)
2. Select ONE teaching intent (student profile + position feasibility)
3. Score each candidate against that intent (resulting position analysis)
4. Pick the highest-scoring candidate
5. Return structured result with full breakdown

Design rules:
- Score resulting POSITIONS, not move labels
- ONE intent per selection
- No top-3 restriction
- Structured breakdowns for every decision
"""

import chess
import chess.engine
import logging
from typing import Dict, List, Optional

from .types import (
    TeachingIntent, CandidateMove, MoveSelection, IntentScore,
)
from .candidate_generator import generate_candidates
from .intent_selector import select_intent
from .teaching_evaluator import score_all_candidates, MIN_FEASIBILITY_SCORE as MIN_FEASIBILITY
from .free_material import restrict_to_free_material

logger = logging.getLogger(__name__)


class TeachingMoveSelectorV2:
    """
    Position-based teaching move selector.

    Usage:
        selector = TeachingMoveSelectorV2()
        result = selector.select_move(
            board=board,
            coach_color=chess.WHITE,
            teaching_focus="tactics",
            student_weaknesses=["calculation"],
        )
    """

    def __init__(self, stockfish_path: str = None, user_rating: int = 1200):
        # Resolved from config rather than hardcoded, so a box that keeps the
        # binary somewhere other than /usr/games is not silently left with no
        # engine at all. config resolves to that same path on the server.
        if not stockfish_path:
            from config import STOCKFISH_PATH as _configured
            stockfish_path = _configured or "/usr/games/stockfish"
        self.stockfish_path = stockfish_path
        self.user_rating = user_rating
        self.engine = None

        # Coach plays ~300 Elo above the student. Strong enough to
        # win if student doesn't exploit opportunities, weak enough that
        # exploiting works. A 900 student gets a ~1200 coach, not a 2000.
        from coach_play.coach_opponent import rating_to_skill_level
        coach_rating = min(user_rating + 300, 2200)
        self.skill_level = rating_to_skill_level(coach_rating)

    def _get_engine(self) -> chess.engine.SimpleEngine:
        if self.engine is None:
            try:
                self.engine = chess.engine.SimpleEngine.popen_uci(self.stockfish_path)
                self.engine.configure({"Skill Level": self.skill_level})
                logger.info(f"[SELECTOR-V2] Engine started: Skill Level {self.skill_level} (user rating {self.user_rating})")
            except Exception as e:
                logger.error(f"Failed to start Stockfish: {e}")
                raise
        return self.engine

    def _close_engine(self):
        if self.engine:
            try:
                self.engine.quit()
            except Exception:
                pass
            self.engine = None

    def student_best_reply(self, board_after: chess.Board, depth: int = 10):
        """The student's own best reply to the coach's move, or None.

        ONE search, on the engine this selector already has open, so it
        costs a search and not a spawn -- a spawn is the expensive half
        (0.683s against 0.503s for three analyses, measured 2026-12-09).

        It exists because "the coach left a piece loose -- look for the
        capture" was being decided by a static exchange count. The tester
        was pointed at Bxh8 after 7...Nb4; taking scores -3.69 against
        -2.44 for Rd1, because ...Nxc2+ forks king and rook. A count of
        wood cannot see that. One search can.

        The search runs at full strength. The coach PLAYS at the student's
        skill level; what the student should do about it is not a question
        to ask a weakened engine.

        Returns the move, or None when there is nothing to search or the
        engine could not answer -- and None must never be read as "the
        capture is fine". It means nobody knows.
        """
        if board_after.is_game_over():
            return None
        try:
            engine = self._get_engine()
        except Exception:
            return None
        try:
            try:
                engine.configure({"Skill Level": 20})
            except Exception:
                pass
            info = engine.analyse(board_after, chess.engine.Limit(depth=depth))
            pv = info.get("pv")
            return pv[0] if pv else None
        except Exception as exc:
            logger.info(f"[SELECTOR-V2] student_best_reply unavailable: {exc}")
            return None
        finally:
            try:
                engine.configure({"Skill Level": self.skill_level})
            except Exception:
                pass

    def select_move(
        self,
        board: chess.Board,
        coach_color: chess.Color,
        teaching_focus: Optional[str] = None,
        student_weaknesses: Optional[List[str]] = None,
        last_game_violations: Optional[List[str]] = None,
        max_eval_drop: Optional[int] = None,
        gifts_allowed: bool = False,
    ) -> MoveSelection:
        """
        Select the best teaching move for this position.

        Args:
            board: Current position
            coach_color: The color the coach is playing
            teaching_focus: Session-level focus (e.g. "tactics", "prophylaxis")
            student_weaknesses: Weakness clusters from focus_engine
            last_game_violations: Previous game's fundamental violations (learning loop)
            max_eval_drop: Soft eval cap for candidate generation (auto-scaled by rating if None)
            gifts_allowed: Only a teaching mode that wants a piece left loose
                passes True. In an ordinary game this stays False and the coach
                never plays a move that hangs material.

    Returns:
            MoveSelection with selected move, intent, and full score breakdown
        """
        try:
            engine = self._get_engine()

            # Teaching mode: widen the search so the coach can play "good but
            # not perfect" moves that create tactical patterns for the student.
            # Perfect games don't have weaknesses — we need imperfect positions.
            if max_eval_drop is None:
                max_eval_drop = 75

            # Step 1: Generate candidates with teaching_mode=True
            # This searches 15 moves within 250cp instead of 6 within 75cp,
            # so moves that create pins/forks/skewers can be found even if
            # they're the 10th best engine move.
            candidates = generate_candidates(
                board, engine,
                max_candidates=6,
                max_eval_drop_cp=max_eval_drop,
                teaching_mode=True,
            )

            if not candidates:
                # No candidates — return first legal move
                fallback = list(board.legal_moves)[0]
                return MoveSelection(
                    selected_move=fallback,
                    selected_san=board.san(fallback),
                    intent=TeachingIntent.THREAT_AWARENESS,
                    intent_reason="no candidates available — fallback",
                    score_breakdown=IntentScore(
                        intent=TeachingIntent.THREAT_AWARENESS,
                        raw_score=0.0,
                        engine_quality=0.0,
                        final_score=0.0,
                        explanation="fallback move",
                    ),
                )

            # Step 2: Select intent with feasibility check
            intent, reason, scores, fallback_count = select_intent(
                board, candidates, coach_color,
                teaching_focus=teaching_focus,
                student_weaknesses=student_weaknesses,
                last_game_violations=last_game_violations,
                user_rating=self.user_rating,
                gifts_allowed=gifts_allowed,
            )

            # Step 3: Pick the best candidate for this intent
            # scores[i] corresponds to candidates[i]
            #
            # Free material is taken first. Only HANGING_PIECE_PUNISHMENT gives a
            # capture any intent credit, so under any other intent the coach used
            # to be free to leave a loose piece alone — see free_material.py.
            material_cp, allowed = restrict_to_free_material(
                board, candidates, coach_color
            )
            if material_cp is not None:
                logger.info(
                    f"[SELECTOR-V2] {material_cp}cp is there to be taken — "
                    f"choosing among {len(allowed)} of {len(candidates)} candidates"
                )

            best_idx = allowed[0]
            best_score = -1.0
            for i in allowed:
                if scores[i].final_score > best_score:
                    best_score = scores[i].final_score
                    best_idx = i

            selected = candidates[best_idx]
            selected_score = scores[best_idx]

            # Step 4: Detect what opportunity this move created for the student
            created_opportunity = None
            opportunity_details = {}
            if selected_score.raw_score >= MIN_FEASIBILITY:
                # The move scored well for the intent — it created a pattern
                board_after = board.copy()
                board_after.push(selected.move)
                created_opportunity = intent.value
                opportunity_details = {
                    "type": intent.value,
                    "explanation": selected_score.explanation,
                    "skill_explanation": _get_skill_hint(intent, selected_score),
                    "eval_rank": selected.eval_rank,
                }

            result = MoveSelection(
                selected_move=selected.move,
                selected_san=selected.san,
                intent=intent,
                intent_reason=reason,
                score_breakdown=selected_score,
                all_candidates=[
                    IntentScore(
                        intent=scores[i].intent,
                        raw_score=scores[i].raw_score,
                        sub_scores=scores[i].sub_scores,
                        engine_quality=scores[i].engine_quality,
                        final_score=scores[i].final_score,
                        explanation=f"{candidates[i].san}: {scores[i].explanation}",
                    )
                    for i in range(len(scores))
                ],
                eval_cp=selected.eval_cp,
                eval_rank=selected.eval_rank,
                feasibility_fallbacks=fallback_count,
                created_opportunity=created_opportunity,
                opportunity_details=opportunity_details,
            )

            # Structured log for behavior validation
            all_raw = [s.raw_score for s in scores]
            all_final = [s.final_score for s in scores]
            score_spread = max(all_raw) - min(all_raw) if all_raw else 0
            logger.info(
                f"[SELECTOR-V2] {selected.san} "
                f"| intent={intent.value} "
                f"| best_raw={selected_score.raw_score:.2f} "
                f"| spread={score_spread:.2f} "
                f"| engine_q={selected_score.engine_quality:.2f} "
                f"| final={selected_score.final_score:.2f} "
                f"| rank={selected.eval_rank}/{len(candidates)} "
                f"| fallbacks={fallback_count} "
                f"| pattern={'YES' if selected_score.raw_score >= MIN_FEASIBILITY else 'weak'}"
            )
            # Per-candidate breakdown for debugging
            for i, (c, s) in enumerate(zip(candidates, scores)):
                marker = " <<<" if i == best_idx else ""
                logger.debug(
                    f"  [{i}] {c.san:6s} raw={s.raw_score:.2f} "
                    f"eng={s.engine_quality:.2f} final={s.final_score:.2f} "
                    f"eval={c.eval_cp:+d} rank={c.eval_rank}{marker}"
                )

            return result

        except Exception as e:
            logger.error(f"[SELECTOR-V2] Error: {e}", exc_info=True)
            # Fallback to first legal move
            fallback = list(board.legal_moves)[0]
            return MoveSelection(
                selected_move=fallback,
                selected_san=board.san(fallback),
                intent=TeachingIntent.THREAT_AWARENESS,
                intent_reason=f"error fallback: {e}",
                score_breakdown=IntentScore(
                    intent=TeachingIntent.THREAT_AWARENESS,
                    raw_score=0.0,
                    engine_quality=0.0,
                    final_score=0.0,
                    explanation=f"error: {e}",
                ),
            )

    def to_dict(self, result: MoveSelection) -> Dict:
        """Convert MoveSelection to a dict for API responses / logging."""
        return {
            "selected_move": result.selected_san,
            "move_uci": result.selected_move.uci(),
            "intent": result.intent.value,
            "intent_reason": result.intent_reason,
            "eval_cp": result.eval_cp,
            "eval_rank": result.eval_rank,
            "feasibility_fallbacks": result.feasibility_fallbacks,
            "score_breakdown": {
                "raw_score": round(result.score_breakdown.raw_score, 3),
                "engine_quality": round(result.score_breakdown.engine_quality, 3),
                "final_score": round(result.score_breakdown.final_score, 3),
                "sub_scores": {
                    k: round(v, 3) for k, v in result.score_breakdown.sub_scores.items()
                },
                "explanation": result.score_breakdown.explanation,
            },
            "all_candidates": [
                {
                    "final_score": round(s.final_score, 3),
                    "raw_score": round(s.raw_score, 3),
                    "explanation": s.explanation,
                }
                for s in result.all_candidates
            ],
        }

    def __del__(self):
        self._close_engine()


def _get_skill_hint(intent: 'TeachingIntent', score: 'IntentScore') -> str:
    """Generate a student-facing hint based on the teaching intent."""
    hints = {
        TeachingIntent.HANGING_PIECE_PUNISHMENT: "Check every piece — is anything undefended?",
        TeachingIntent.FORK_OPPORTUNITY: "Can any of your pieces attack two things at once?",
        TeachingIntent.THREAT_AWARENESS: "What is the coach threatening with this move?",
        TeachingIntent.PIN_EXPLOITATION: "Look along ranks, files, and diagonals — are any pieces lined up?",
        TeachingIntent.SKEWER_OPPORTUNITY: "Two pieces are on the same line. Can you attack the more valuable one?",
        TeachingIntent.DISCOVERED_ATTACK: "One of your pieces might be hiding a surprise. What if it moved?",
        TeachingIntent.OVERLOADED_PIECE: "Is any of the coach's pieces defending too many things?",
    }
    return hints.get(intent, "Look carefully at the position — there's an opportunity here.")
