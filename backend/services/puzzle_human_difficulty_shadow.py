"""Maia-2 puzzle findability metadata, isolated from puzzle truth and serving.

The rating grid is the measured Stage 3 grid.  This module never changes
admission, the accepted answer set, legacy difficulty, or ordering.  It only
records how often the pinned human-policy model expects the already-verified
answer to be found at each target rating.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import chess

from services.human_behavior_engine import HumanBehaviorProvider, MoveContext
from services.human_policy_runtime import derive_human_policy_evidence


PUZZLE_HUMAN_DIFFICULTY_SHADOW_FLAG = "PUZZLE_HUMAN_DIFFICULTY_SHADOW_ENABLED"
#: v2 adds per-point warnings and resolves_rating. Nothing reads the
#: version yet and the input fingerprint does not cover these fields, so
#: v1 rows stay readable; the bump is so a reader can tell whether a row
#: predates the resolution marking.
PUZZLE_HUMAN_DIFFICULTY_SCHEMA_VERSION = "puzzle_human_difficulty_shadow.v2"

#: MEASURED, 2026-12-04, local rapid checkpoint, three positions: 800 and
#: 1000 return byte-identical distributions (agreement within 1e-12 on
#: every move), because Maia-2 buckets everything under 1100 together.
#: 1000 vs 1200 differed by up to 0.213, so the upper half of the grid
#: does discriminate. Half of this grid is therefore a repeated
#: measurement, not a second data point.
#:
#: The grid is LEFT AS MEASURED rather than quietly re-cut: it is the
#: Stage 3 grid that stored rows were produced against, and choosing new
#: points is a measurement decision, not a refactor. What changed is that
#: every affected point now says so in its own warnings.
MEASURED_RATING_GRID = (800, 1000, 1200, 1400)
_TRUE = frozenset({"1", "true", "yes", "on"})


def puzzle_human_difficulty_shadow_enabled(
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    source = os.environ if env is None else env
    return str(source.get(PUZZLE_HUMAN_DIFFICULTY_SHADOW_FLAG, "false")).lower() in _TRUE


@dataclass(frozen=True)
class RatingFindability:
    rating: int
    answer_probability: Optional[float]
    answer_rank: Optional[int]
    provider: Optional[str]
    reason: str
    #: The warnings the row carried. This record used to drop them, which
    #: mattered more here than anywhere: this is the one consumer that
    #: sweeps a RATING GRID, so it is where a row's rating caveats decide
    #: whether the sweep means anything. A grid point marked
    #: rating_below_model_resolution is not a weaker reading of
    #: findability at that rating -- it is the same reading as every
    #: other sub-1100 point, repeated.
    warnings: Tuple[str, ...] = ()

    @property
    def resolves_rating(self) -> bool:
        """Does this point measure ITS rating, or a bucket it shares?"""
        return "rating_below_model_resolution" not in self.warnings

    def contract_dict(self) -> Dict[str, Any]:
        return {
            "rating": self.rating,
            "answer_probability": self.answer_probability,
            "answer_rank": self.answer_rank,
            "provider": self.provider,
            "reason": self.reason,
            "warnings": list(self.warnings),
            "resolves_rating": self.resolves_rating,
        }


@dataclass(frozen=True)
class PuzzleHumanDifficultyShadow:
    fen: str
    answer_uci: str
    ratings: Tuple[RatingFindability, ...]
    schema_version: str = PUZZLE_HUMAN_DIFFICULTY_SCHEMA_VERSION

    @property
    def input_fingerprint(self) -> str:
        raw = json.dumps(
            {
                "fen": " ".join(chess.Board(self.fen).fen().split()[:4]),
                "answer_uci": self.answer_uci,
                "rating_grid": [item.rating for item in self.ratings],
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def contract_dict(self) -> Dict[str, Any]:
        complete = all(item.answer_probability is not None for item in self.ratings)
        return {
            "schema_version": self.schema_version,
            "fen": " ".join(chess.Board(self.fen).fen().split()[:4]),
            "answer_uci": self.answer_uci,
            "rating_grid": [item.rating for item in self.ratings],
            # The grid points that measure their own rating rather than a
            # bucket they share with another point. A reader comparing
            # findability across ratings must use this, not rating_grid.
            "resolved_rating_grid": [
                item.rating for item in self.ratings if item.resolves_rating
            ],
            "ratings": [item.contract_dict() for item in self.ratings],
            "status": "complete" if complete else "partial",
            "input_fingerprint": self.input_fingerprint,
            "shadow_only": True,
            "changes_admission": False,
            "changes_answer": False,
            "changes_serving": False,
            "chess_authority": False,
        }


def build_puzzle_human_difficulty_shadow(
    *,
    fen: str,
    answer_uci: str,
    maia: Optional[HumanBehaviorProvider] = None,
    env: Optional[Mapping[str, str]] = None,
    rating_grid: Sequence[int] = MEASURED_RATING_GRID,
) -> Tuple[Optional[PuzzleHumanDifficultyShadow], str]:
    source = os.environ if env is None else env
    if not puzzle_human_difficulty_shadow_enabled(source):
        return None, "disabled"
    try:
        board = chess.Board(fen)
        answer = chess.Move.from_uci(str(answer_uci))
        if answer not in board.legal_moves:
            return None, "illegal_answer"
    except (ValueError, TypeError):
        return None, "invalid_position_or_answer"

    findings = []
    for rating in tuple(int(value) for value in rating_grid):
        evidence, reason = derive_human_policy_evidence(
            MoveContext(
                fen=board.fen(),
                player_elo=rating,
                opponent_elo=rating,
                time_control="puzzle",
                history_uci=(),
            ),
            maia=maia,
            env=source,
        )
        findings.append(
            RatingFindability(
                rating=rating,
                answer_probability=(evidence.probability_of(answer.uci()) if evidence else None),
                answer_rank=(evidence.rank_of(answer.uci()) if evidence else None),
                provider=(evidence.provider if evidence else None),
                reason=reason,
                warnings=tuple(evidence.warnings) if evidence else (),
            )
        )
    if not any(item.answer_probability is not None for item in findings):
        return None, "no_valid_model_evidence"
    return PuzzleHumanDifficultyShadow(
        fen=board.fen(),
        answer_uci=answer.uci(),
        ratings=tuple(findings),
    ), "shadow_recorded"
