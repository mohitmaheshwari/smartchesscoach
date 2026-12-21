"""
Caption Facts — the canonical chess-semantics layer for ChessGuru.

Per design doc `docs/caption_pipeline_design.md` and memory rule
`feedback_renderer_never_computes_chess_meaning.md`:

    THIS MODULE COMPUTES CHESS MEANING. The renderer does not.

Every fact returned by `extract_facts()` is:
    - atomic (a single deterministic value, never interpreted prose)
    - geometric (derivable from FEN + engine data; no opinions)
    - machine-composable (renderers select and format; never re-derive)

──────────────────────────────────────────────────────────────────────
Four implementation laws (locked 2026-05-11):
──────────────────────────────────────────────────────────────────────

LAW 1 — NO SMART STRINGS AS FACTS.
    Bad:   {"best_reason": "wins a pawn"}
    Good:  {"best_move_wins_material": True,
            "best_move_material_delta_cp": 100,
            "best_move_targets": [(sq, piece_type), ...]}
    Phrasing belongs to the renderer. Facts stay atomic.

LAW 2 — NO FUTURE CONVENIENCE FACTS.
    Forbidden: is_nice_move, is_aggressive, is_positional, is_sharp,
    is_natural, and anything that smuggles in human emotional judgment
    as a fact. This module answers: what changed, what attacks what,
    what is defended, what the PV proves, what geometry exists.
    It does NOT answer: whether a human emotionally approves.

LAW 3 — TACTIC DETECTORS EMIT EVIDENCE, NOT LABELS.
    Bad:   {"tactic": "fork"}
    Good:  {"tactic": "fork", "forker_square": "f3",
            "targets": [(sq, piece_type), ...]}
    The renderer must be able to write the caption from the evidence
    alone, without re-running any chess logic of its own.

LAW 4 — THIS MODULE IS REPLAYABLE IN ISOLATION.
    A CLI entry point and a pure-function API let any extracted fact
    be reproduced from a (FEN, move, engine_data) triple. Every Parth
    disagreement and every hallucination claim traces back here.
    Treat this file like a chess-science layer, not an app helper.

──────────────────────────────────────────────────────────────────────
First commit covers:
    - Engine truth (pass-through from stored move_evaluations)
    - Basic position facts (check, capture, castling, forced recapture)
    - Attack/defense lists (raw — NOT SEE yet; that's commit #2)
    - Phase, opening name (uses existing detect_opening_from_moves)
    - Target square, captured piece, moving piece type

Not yet implemented (subsequent commits):
    - SEE (Static Exchange Evaluation) — commit #2
    - Threats created / pieces now undefended — commit #2
    - Tactic detection with evidence — commit #3
    - PV material walk — commit #3
    - Primary-reason extractor — commit #4
    - Concept-library facts (passed pawn, doubled, etc) — Phase 3

Usage (Python):
    from services.caption_facts import extract_facts
    facts = extract_facts(
        fen_before="r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 2 3",
        played_san="Nc3",
        best_move_san="O-O",
        eval_before_cp=20, eval_after_cp=15,
        cp_loss=5,
        pv_after_played=["Nc3", "Bc5", "O-O"],
        pv_after_best=["O-O", "Bc5", "c3"],
        move_history_san=["e4", "e5", "Nf3", "Nc6", "Bc4"],
        full_move_number=3,
    )

Usage (CLI):
    python -m backend.services.caption_facts \\
        --fen "..." --move Nc3 --best O-O \\
        --eval-before 20 --eval-after 15 --cp-loss 5
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import logging
import sys
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

import chess

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from services.stored_line_verifier import StoredLineEvent, StoredLineReplay

from services.exact_endgame_service import ExactEndgameCause

from services.caption_config import (
    MAX_CP_LOSS_FOR_TACTIC_CELEBRATION,
    MIN_THREAT_SEE_CP,
)


# ────────────────────────────────────────────────────────────────────
# Public constants
# ────────────────────────────────────────────────────────────────────

PIECE_TYPE_NAMES: Dict[int, str] = {
    chess.PAWN: "pawn",
    chess.KNIGHT: "knight",
    chess.BISHOP: "bishop",
    chess.ROOK: "rook",
    chess.QUEEN: "queen",
    chess.KING: "king",
}

PIECE_VALUE_CP: Dict[int, int] = {
    chess.PAWN: 100,
    chess.KNIGHT: 300,
    chess.BISHOP: 300,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 0,  # king has no exchange value (SEE caps before king capture)
}

LEGAL_MATERIAL_LOSS_CAUSE_VERSION = "legal_material_loss_cause.v2"
VERIFIED_LINE_CAUSE_VERSION = "verified_line_cause.v1"
VERIFIED_LINE_CAUSAL_EVIDENCE_VERSION = "verified_line_cause.v2"
TARGET_LINE_CAUSAL_PROOF_VERSION = "target_line_causal_proof.v6"
TARGET_LINE_CAUSAL_QUALITY_ID = "review:target_line_causal_proof"
TARGET_LINE_MIN_PAYOFF_CP = PIECE_VALUE_CP[chess.KNIGHT]
FORCING_TEMPO_CAUSAL_PROOF_VERSION = "forcing_tempo_causal_proof.v2"
FORCING_TEMPO_CAUSAL_QUALITY_ID = "review:forcing_tempo_causal_proof"
ENDGAME_GEOMETRY_CAUSAL_PROOF_VERSION = "endgame_geometry_causal_proof.v2"
ENDGAME_GEOMETRY_CAUSAL_QUALITY_ID = "review:endgame_geometry_causal_proof"
BOARD_TRANSFORMATION_CAUSAL_PROOF_VERSION = (
    "board_transformation_causal_proof.v1"
)
BOARD_TRANSFORMATION_CAUSAL_QUALITY_ID = (
    "review:board_transformation_causal_proof"
)
HIDDEN_OPPORTUNITY_COMPOSER_VERSION = "hidden_opportunity_composer.v1"
UNSAFE_RECAPTURE_PAWN_FORK_PROOF_VERSION = (
    "unsafe_recapture_pawn_fork_proof.v1"
)
VERIFIED_LINE_MIN_CP_LOSS = 100
_LEGAL_MATERIAL_PURPOSES = frozenset({
    "moves_affected_piece",
    "removes_attacker",
    "adds_defender",
})
_VERIFIED_PLAYED_PURPOSES = frozenset({
    "gives_check",
    "captures",
    "develops",
    "pressures_king_ring",
    "attacks_opponent_piece",
})


@dataclass(frozen=True)
class PieceOnSquare:
    piece: str
    square: str

    def __post_init__(self) -> None:
        if self.piece not in set(PIECE_TYPE_NAMES.values()):
            raise ValueError("unknown piece type")
        chess.parse_square(self.square)

    def contract_dict(self) -> Dict[str, str]:
        return {"piece": self.piece, "square": self.square}


@dataclass(frozen=True)
class LegalMaterialLossCause:
    """Exact legal-exchange cause shared by captions, Review and PWC."""

    affected: PieceOnSquare
    attacker: PieceOnSquare
    punishment_san: str
    material_loss_cp: int
    best_move_san: str
    best_move_purpose: Optional[str]
    best_move_from: str
    best_move_to: str
    played_capture: Optional[PieceOnSquare] = None
    played_purposes: Tuple[str, ...] = ()
    # SAN of a legal move that would have kept the affected piece. Proof that
    # the loss was avoidable (clause 2 of services/concept_attribution.py), and
    # a verified remedy to name instead of asserting an unchecked "safer move".
    avoidable_with_san: Optional[str] = None
    # Where the affected piece stands after avoidable_with_san is played, and
    # where it stood before the played move when the played move is what put
    # it in danger (Qf3 walking the queen from d1 into a knight's reach). The
    # card's remedy sentence must name the square the piece is really kept on:
    # "Bxe6 would have kept the queen on f3" was printed for a queen that was
    # on d1 until Qf3 moved it. Outside the contract, so no fingerprint moves.
    avoidable_keeps_on: Optional[str] = None
    affected_from: Optional[str] = None
    proof_authority: str = "caption_facts.legally_hanging_pieces"
    proof_version: str = LEGAL_MATERIAL_LOSS_CAUSE_VERSION

    def __post_init__(self) -> None:
        if not self.punishment_san or not self.best_move_san:
            raise ValueError("cause moves must be non-empty")
        if self.material_loss_cp <= 0:
            raise ValueError("material loss must be positive")
        chess.parse_square(self.best_move_from)
        chess.parse_square(self.best_move_to)
        if (
            self.best_move_purpose is not None
            and self.best_move_purpose not in _LEGAL_MATERIAL_PURPOSES
        ):
            raise ValueError("unknown best-move purpose")
        if not isinstance(self.played_purposes, tuple) or any(
            purpose not in _VERIFIED_PLAYED_PURPOSES
            for purpose in self.played_purposes
        ):
            raise ValueError("unknown played-move purpose")

    @property
    def fingerprint(self) -> str:
        payload = json.dumps(
            self.contract_dict(include_fingerprint=False),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def contract_dict(self, *, include_fingerprint: bool = True) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "schema_version": self.proof_version,
            "kind": "legal_material_loss",
            "affected": self.affected.contract_dict(),
            "attacker": self.attacker.contract_dict(),
            "punishment_san": self.punishment_san,
            "material_loss_cp": self.material_loss_cp,
            "best_move_san": self.best_move_san,
            "best_move_purpose": self.best_move_purpose,
            "best_move_purpose_verified": self.best_move_purpose is not None,
            "best_move_from": self.best_move_from,
            "best_move_to": self.best_move_to,
            "played_capture": (
                self.played_capture.contract_dict()
                if self.played_capture is not None
                else None
            ),
            "played_purposes": list(self.played_purposes),
            "proof": {
                "authority": self.proof_authority,
                "version": self.proof_version,
            },
        }
        if include_fingerprint:
            payload["fingerprint"] = self.fingerprint
        return payload


@dataclass(frozen=True)
class VerifiedLineCapture:
    """One capture in a fully legal stored continuation."""

    ply: int
    actor: str
    move_san: str
    origin: str
    destination: str
    capturing_piece: str
    captured_piece: str
    captured_square: str
    captured_value_cp: int

    def __post_init__(self) -> None:
        if self.ply < 1 or self.actor not in {"initiator", "opponent"}:
            raise ValueError("invalid verified-line capture identity")
        for square in (self.origin, self.destination, self.captured_square):
            chess.parse_square(square)
        if self.capturing_piece not in set(PIECE_TYPE_NAMES.values()):
            raise ValueError("unknown capturing piece")
        if self.captured_piece not in set(PIECE_TYPE_NAMES.values()):
            raise ValueError("unknown captured piece")
        if self.captured_value_cp <= 0:
            raise ValueError("captured value must be positive")

    def contract_dict(self) -> Dict[str, Any]:
        return {
            "ply": self.ply,
            "actor": self.actor,
            "move_san": self.move_san,
            "origin": self.origin,
            "destination": self.destination,
            "capturing_piece": self.capturing_piece,
            "captured_piece": self.captured_piece,
            "captured_square": self.captured_square,
            "captured_value_cp": self.captured_value_cp,
        }


@dataclass(frozen=True)
class CauseRelationship:
    origin: str
    destination: str
    role: str

    def __post_init__(self) -> None:
        chess.parse_square(self.origin)
        chess.parse_square(self.destination)
        if self.role not in {"threat", "safe_move", "opportunity"}:
            raise ValueError("unknown cause relationship role")

    def contract_dict(self) -> Dict[str, str]:
        return {
            "from": self.origin,
            "to": self.destination,
            "role": self.role,
        }


@dataclass(frozen=True)
class VerifiedBranchDifference:
    """Objective differences between two complete stored branch traces."""

    played_trace_fingerprint: str
    best_trace_fingerprint: str
    played_terminal: str
    best_terminal: str
    net_material_edge_cp: int
    played_only_captures: Tuple[VerifiedLineCapture, ...]
    best_only_captures: Tuple[VerifiedLineCapture, ...]
    played_check_plies: Tuple[int, ...]
    best_check_plies: Tuple[int, ...]
    played_single_reply_plies: Tuple[int, ...]
    best_single_reply_plies: Tuple[int, ...]
    played_promotion_plies: Tuple[int, ...]
    best_promotion_plies: Tuple[int, ...]

    def __post_init__(self) -> None:
        if not self.played_trace_fingerprint or not self.best_trace_fingerprint:
            raise ValueError("branch trace fingerprints are required")
        terminals = {
            "none",
            "initiator_mates",
            "opponent_mates",
            "stalemate",
        }
        if (
            self.played_terminal not in terminals
            or self.best_terminal not in terminals
        ):
            raise ValueError("unknown branch terminal result")
        for values in (
            self.played_check_plies,
            self.best_check_plies,
            self.played_single_reply_plies,
            self.best_single_reply_plies,
            self.played_promotion_plies,
            self.best_promotion_plies,
        ):
            if any(value < 1 for value in values):
                raise ValueError("branch event plies must be positive")

    def contract_dict(self) -> Dict[str, Any]:
        return {
            "played_trace_fingerprint": self.played_trace_fingerprint,
            "best_trace_fingerprint": self.best_trace_fingerprint,
            "played_terminal": self.played_terminal,
            "best_terminal": self.best_terminal,
            "net_material_edge_cp": self.net_material_edge_cp,
            "played_only_captures": [
                item.contract_dict() for item in self.played_only_captures
            ],
            "best_only_captures": [
                item.contract_dict() for item in self.best_only_captures
            ],
            "played_check_plies": list(self.played_check_plies),
            "best_check_plies": list(self.best_check_plies),
            "played_single_reply_plies": list(
                self.played_single_reply_plies
            ),
            "best_single_reply_plies": list(self.best_single_reply_plies),
            "played_promotion_plies": list(self.played_promotion_plies),
            "best_promotion_plies": list(self.best_promotion_plies),
        }


@dataclass(frozen=True)
class VerifiedBranchEvidence:
    """Complete typed branch traces plus their objective difference.

    The trace objects are owned by stored_line_verifier. This wrapper is the
    canonical cause projection and deliberately contains no motif label.
    """

    played_trace: StoredLineReplay
    best_trace: StoredLineReplay
    difference: VerifiedBranchDifference

    def __post_init__(self) -> None:
        for name, trace in (
            ("played", self.played_trace),
            ("best", self.best_trace),
        ):
            if (
                not getattr(trace, "complete", False)
                or not getattr(trace, "events", ())
            ):
                raise ValueError(f"{name} branch trace must be complete")
            if trace.events[0].actor != "initiator":
                raise ValueError(f"{name} branch must start with initiator")
            if trace.fingerprint != getattr(
                self.difference, f"{name}_trace_fingerprint"
            ):
                raise ValueError(f"{name} trace fingerprint mismatch")

    def contract_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": VERIFIED_LINE_CAUSAL_EVIDENCE_VERSION,
            "played": self.played_trace.contract_dict(),
            "best": self.best_trace.contract_dict(),
            "difference": self.difference.contract_dict(),
        }


@dataclass(frozen=True)
class VerifiedCausalStep:
    """One exact setup, constraint, or payoff fact in a proved chain."""

    role: str
    branch: str
    ply: int
    fact_kind: str
    actor: str
    move_san: str
    moving_piece: str
    moving_piece_id: str
    origin: str
    destination: str
    target_piece: Optional[str] = None
    target_piece_id: Optional[str] = None
    target_square: Optional[str] = None
    target_value_cp: Optional[int] = None

    def __post_init__(self) -> None:
        if self.role not in {"setup", "constraint", "payoff"}:
            raise ValueError("unknown causal-step role")
        if self.branch not in {"played", "best"}:
            raise ValueError("unknown causal-step branch")
        if self.ply < 1 or not self.fact_kind:
            raise ValueError("causal step requires ply and fact kind")
        if not self.moving_piece_id:
            raise ValueError("causal step requires persistent piece identity")
        target_values = (
            self.target_piece,
            self.target_piece_id,
            self.target_square,
        )
        if any(target_values) and not all(target_values):
            raise ValueError("causal-step target identity must be complete")
        if self.target_value_cp is not None:
            if not all(target_values):
                raise ValueError(
                    "causal-step target value requires target identity"
                )
            if self.target_value_cp < 0:
                raise ValueError("causal-step target value cannot be negative")

    def contract_dict(self) -> Dict[str, Any]:
        payload = {
            "role": self.role,
            "branch": self.branch,
            "ply": self.ply,
            "fact_kind": self.fact_kind,
            "actor": self.actor,
            "move_san": self.move_san,
            "moving_piece": self.moving_piece,
            "moving_piece_id": self.moving_piece_id,
            "origin": self.origin,
            "destination": self.destination,
        }
        if self.target_piece_id is not None:
            payload.update({
                "target_piece": self.target_piece,
                "target_piece_id": self.target_piece_id,
                "target_square": self.target_square,
            })
            if self.target_value_cp is not None:
                payload["target_value_cp"] = self.target_value_cp
        return payload


@dataclass(frozen=True)
class VerifiedForkTarget:
    """One persistent opponent piece attacked by the proved pawn push."""

    piece: str
    piece_id: str
    square: str

    def __post_init__(self) -> None:
        if self.piece not in set(PIECE_TYPE_NAMES.values()) - {"king"}:
            raise ValueError("fork target must be a non-king piece")
        if not self.piece_id:
            raise ValueError("fork target requires persistent identity")
        chess.parse_square(self.square)

    def contract_dict(self) -> Dict[str, str]:
        return {
            "piece": self.piece,
            "piece_id": self.piece_id,
            "square": self.square,
        }


@dataclass(frozen=True)
class VerifiedUnsafeRecapturePawnFork:
    """A complete capture/recapture/pawn-fork line proved from stored moves."""

    setup: VerifiedCausalStep
    recapture: VerifiedCausalStep
    fork: VerifiedCausalStep
    recapturing_target: VerifiedForkTarget
    other_target: VerifiedForkTarget
    response: VerifiedCausalStep
    payoff: VerifiedCausalStep
    resolution_kind: str
    line_evidence: StoredLineReplay
    family: str = "unsafe_recapture_pawn_fork"
    proof_version: str = UNSAFE_RECAPTURE_PAWN_FORK_PROOF_VERSION

    def __post_init__(self) -> None:
        if self.resolution_kind not in {
            "fork_target_captures_pawn_then_is_recaptured",
            "one_target_moves_pawn_captures_other",
        }:
            raise ValueError("unknown unsafe-recapture resolution")
        if not self.line_evidence.complete or len(self.line_evidence.events) < 5:
            raise ValueError("unsafe-recapture proof requires five legal plies")
        if self.setup.role != "setup" or self.payoff.role != "payoff":
            raise ValueError("unsafe-recapture proof endpoints are invalid")
        if any(
            step.role != "constraint"
            for step in (self.recapture, self.fork, self.response)
        ):
            raise ValueError("unsafe-recapture proof steps are out of order")
        if self.fork.moving_piece != "pawn":
            raise ValueError("unsafe-recapture fork must be made by a pawn")
        if self.recapture.target_piece_id != self.setup.moving_piece_id:
            raise ValueError("recapture must take the exact setup piece")
        if self.recapturing_target.piece_id != self.recapture.moving_piece_id:
            raise ValueError("recapturing fork target identity mismatch")
        if self.recapturing_target.piece_id == self.other_target.piece_id:
            raise ValueError("unsafe-recapture fork needs two distinct targets")

    @property
    def fingerprint(self) -> str:
        encoded = json.dumps(
            self.contract_dict(include_fingerprint=False),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def contract_dict(
        self, *, include_fingerprint: bool = True
    ) -> Dict[str, Any]:
        payload = {
            "schema_version": self.proof_version,
            "family": self.family,
            "resolution_kind": self.resolution_kind,
            "setup": self.setup.contract_dict(),
            "recapture": self.recapture.contract_dict(),
            "fork": self.fork.contract_dict(),
            "fork_targets": [
                self.recapturing_target.contract_dict(),
                self.other_target.contract_dict(),
            ],
            "response": self.response.contract_dict(),
            "payoff": self.payoff.contract_dict(),
            "line": self.line_evidence.contract_dict(),
        }
        if include_fingerprint:
            payload["fingerprint"] = self.fingerprint
        return payload


@dataclass(frozen=True)
class VerifiedTargetLineOpportunity:
    """Shadow-only target/line chain derived from both stored branches."""

    mechanism: str
    setup: VerifiedCausalStep
    constraint: VerifiedCausalStep
    payoff: VerifiedCausalStep
    branch_evidence: VerifiedBranchEvidence
    settled_material_gain_cp: int
    supporting_quality_ids: Tuple[str, ...] = ()
    supporting_concept_ids: Tuple[str, ...] = ()
    family: str = "target_and_line_geometry_with_payoff"
    quality_id: str = TARGET_LINE_CAUSAL_QUALITY_ID
    proof_version: str = TARGET_LINE_CAUSAL_PROOF_VERSION

    def __post_init__(self) -> None:
        if self.mechanism not in {
            "persistent_piece_attack",
            "target_enters_controlled_square",
            "exchange_sequence",
            "remove_future_attacker",
            "immediate_free_capture",
        }:
            raise ValueError("unknown target/line mechanism")
        if (
            self.setup.role != "setup"
            or self.constraint.role != "constraint"
            or self.payoff.role != "payoff"
        ):
            raise ValueError("causal chain roles are out of order")
        if self.branch_evidence.difference.net_material_edge_cp <= 0:
            raise ValueError("target/line proof requires a positive branch edge")
        if (
            self.payoff.target_value_cp is None
            or self.payoff.target_value_cp < TARGET_LINE_MIN_PAYOFF_CP
        ):
            raise ValueError(
                "target/line payoff must win at least a minor piece"
            )
        if self.settled_material_gain_cp < TARGET_LINE_MIN_PAYOFF_CP:
            raise ValueError(
                "target/line payoff must survive whole-branch settlement"
            )
        if len(self.supporting_quality_ids) != len(
            self.supporting_concept_ids
        ):
            raise ValueError("supporting proof identities must stay paired")

    @property
    def fingerprint(self) -> str:
        encoded = json.dumps(
            self.contract_dict(include_fingerprint=False),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def contract_dict(
        self, *, include_fingerprint: bool = True
    ) -> Dict[str, Any]:
        payload = {
            "schema_version": self.proof_version,
            "family": self.family,
            "mechanism": self.mechanism,
            "quality_id": self.quality_id,
            "setup": self.setup.contract_dict(),
            "constraint": self.constraint.contract_dict(),
            "payoff": self.payoff.contract_dict(),
            "supporting_quality_ids": list(self.supporting_quality_ids),
            "supporting_concept_ids": list(self.supporting_concept_ids),
            "settled_material_gain_cp": self.settled_material_gain_cp,
            "branch_evidence": self.branch_evidence.contract_dict(),
        }
        if include_fingerprint:
            payload["fingerprint"] = self.fingerprint
        return payload


@dataclass(frozen=True)
class VerifiedForcingTempoOpportunity:
    """Shadow-only move-order proof from exact cross-branch events."""

    mechanism: str
    setup: VerifiedCausalStep
    constraint: VerifiedCausalStep
    payoff: VerifiedCausalStep
    material_payoff_cp: int
    branch_evidence: VerifiedBranchEvidence
    family: str = "forcing_tempo_and_move_order"
    quality_id: str = FORCING_TEMPO_CAUSAL_QUALITY_ID
    proof_version: str = FORCING_TEMPO_CAUSAL_PROOF_VERSION

    def __post_init__(self) -> None:
        if self.mechanism not in {
            "profitable_exchange_before_retreat",
            "check_displaces_recapturer",
            "forced_exchange_then_escape",
            "forcing_target_displacement",
            "check_saves_future_target",
            "capture_order_compound_payoff",
        }:
            raise ValueError("unknown forcing-tempo mechanism")
        if (
            self.setup.role != "setup"
            or self.constraint.role != "constraint"
            or self.payoff.role != "payoff"
        ):
            raise ValueError("forcing-tempo causal roles are out of order")
        if self.material_payoff_cp <= 0:
            raise ValueError("forcing-tempo proof requires positive payoff")
        if self.branch_evidence.difference.net_material_edge_cp <= 0:
            raise ValueError("forcing-tempo proof requires positive branch edge")

    @property
    def fingerprint(self) -> str:
        encoded = json.dumps(
            self.contract_dict(include_fingerprint=False),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def contract_dict(
        self, *, include_fingerprint: bool = True
    ) -> Dict[str, Any]:
        payload = {
            "schema_version": self.proof_version,
            "family": self.family,
            "mechanism": self.mechanism,
            "quality_id": self.quality_id,
            "setup": self.setup.contract_dict(),
            "constraint": self.constraint.contract_dict(),
            "payoff": self.payoff.contract_dict(),
            "material_payoff_cp": self.material_payoff_cp,
            "branch_evidence": self.branch_evidence.contract_dict(),
        }
        if include_fingerprint:
            payload["fingerprint"] = self.fingerprint
        return payload


@dataclass(frozen=True)
class VerifiedEndgameGeometryOpportunity:
    """Shadow-only endgame resource proved by stored-board geometry."""

    mechanism: str
    setup: VerifiedCausalStep
    constraint: VerifiedCausalStep
    payoff: VerifiedCausalStep
    payoff_kind: str
    payoff_value_cp: int
    branch_evidence: VerifiedBranchEvidence
    promotion_piece: Optional[str] = None
    family: str = "exact_endgame_and_promotion_geometry"
    quality_id: str = ENDGAME_GEOMETRY_CAUSAL_QUALITY_ID
    proof_version: str = ENDGAME_GEOMETRY_CAUSAL_PROOF_VERSION

    def __post_init__(self) -> None:
        mechanisms = {
            "king_route_reaches_pawn",
            "immediate_pawn_push_promotes",
            "king_move_preserves_rook_exchange",
            "alternate_rook_preserves_promotion_capture",
        }
        payoff_kinds = {
            "pawn_capture",
            "promotion",
            "checking_rook_exchange",
            "promoted_piece_capture",
        }
        if self.mechanism not in mechanisms:
            raise ValueError("unknown endgame-geometry mechanism")
        if self.payoff_kind not in payoff_kinds:
            raise ValueError("unknown endgame-geometry payoff kind")
        if (
            self.setup.role != "setup"
            or self.constraint.role != "constraint"
            or self.payoff.role != "payoff"
        ):
            raise ValueError("endgame-geometry causal roles are out of order")
        if self.payoff_value_cp <= 0:
            raise ValueError("endgame geometry requires a concrete payoff")
        if self.branch_evidence.difference.net_material_edge_cp <= 0:
            raise ValueError("endgame geometry requires a positive branch edge")
        if self.payoff_kind == "promotion":
            if self.promotion_piece is None:
                raise ValueError("promotion proof requires the promoted piece")
        elif self.promotion_piece is not None:
            raise ValueError("non-promotion proof cannot claim a promotion")

    @property
    def fingerprint(self) -> str:
        encoded = json.dumps(
            self.contract_dict(include_fingerprint=False),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def contract_dict(
        self, *, include_fingerprint: bool = True
    ) -> Dict[str, Any]:
        payload = {
            "schema_version": self.proof_version,
            "family": self.family,
            "mechanism": self.mechanism,
            "quality_id": self.quality_id,
            "payoff_kind": self.payoff_kind,
            "payoff_value_cp": self.payoff_value_cp,
            "setup": self.setup.contract_dict(),
            "constraint": self.constraint.contract_dict(),
            "payoff": self.payoff.contract_dict(),
            "branch_evidence": self.branch_evidence.contract_dict(),
        }
        if self.promotion_piece is not None:
            payload["promotion_piece"] = self.promotion_piece
        if include_fingerprint:
            payload["fingerprint"] = self.fingerprint
        return payload


@dataclass(frozen=True)
class VerifiedBoardTransformationOpportunity:
    """Shadow-only multi-step board transformation with a resolved payoff."""

    mechanism: str
    setup: VerifiedCausalStep
    transformation_steps: Tuple[VerifiedCausalStep, ...]
    payoff: VerifiedCausalStep
    line_net_material_gain_cp: int
    branch_evidence: VerifiedBranchEvidence
    family: str = "board_transformations_with_payoff"
    quality_id: str = BOARD_TRANSFORMATION_CAUSAL_QUALITY_ID
    proof_version: str = BOARD_TRANSFORMATION_CAUSAL_PROOF_VERSION

    def __post_init__(self) -> None:
        if self.mechanism not in {
            "intermediate_exchange_preserves_rook",
            "forced_king_capture_then_queen_capture",
            "sacrifice_opens_rook_capture_route",
        }:
            raise ValueError("unknown board-transformation mechanism")
        if self.setup.role != "setup" or self.payoff.role != "payoff":
            raise ValueError("board-transformation endpoints are invalid")
        if not self.transformation_steps or any(
            step.role != "constraint" for step in self.transformation_steps
        ):
            raise ValueError("board transformation requires ordered steps")
        if self.line_net_material_gain_cp <= 0:
            raise ValueError("board transformation requires a positive line gain")
        if self.branch_evidence.difference.net_material_edge_cp <= 0:
            raise ValueError("board transformation requires a positive branch edge")

    @property
    def fingerprint(self) -> str:
        encoded = json.dumps(
            self.contract_dict(include_fingerprint=False),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def contract_dict(
        self, *, include_fingerprint: bool = True
    ) -> Dict[str, Any]:
        payload = {
            "schema_version": self.proof_version,
            "family": self.family,
            "mechanism": self.mechanism,
            "quality_id": self.quality_id,
            "setup": self.setup.contract_dict(),
            "transformation_steps": [
                step.contract_dict() for step in self.transformation_steps
            ],
            "payoff": self.payoff.contract_dict(),
            "line_net_material_gain_cp": self.line_net_material_gain_cp,
            "branch_evidence": self.branch_evidence.contract_dict(),
        }
        if include_fingerprint:
            payload["fingerprint"] = self.fingerprint
        return payload


@dataclass(frozen=True)
class VerifiedLineCause:
    """Caption-only truth rebuilt from complete, already-stored legal lines.

    This does not name a tactical motif or diagnose recurrence. It says only
    what the two stored continuations prove: mate, an exchange ledger, or a
    concrete material opportunity.
    """

    lesson_kind: str
    phase: str
    position_kind: str
    played_move_san: str
    best_move_san: str
    best_move_from: str
    best_move_to: str
    played_line_san: Tuple[str, ...]
    best_line_san: Tuple[str, ...]
    played_captures: Tuple[VerifiedLineCapture, ...]
    best_captures: Tuple[VerifiedLineCapture, ...]
    played_net_material_gain_cp: int
    best_net_material_gain_cp: int
    played_purposes: Tuple[str, ...] = ()
    mate_in: Optional[int] = None
    reply_san: Optional[str] = None
    reply_from: Optional[str] = None
    reply_to: Optional[str] = None
    relationships: Tuple[CauseRelationship, ...] = ()
    branch_evidence: Optional[VerifiedBranchEvidence] = None
    proof_authority: str = "stored_line_verifier.replay_stored_line"
    proof_version: str = VERIFIED_LINE_CAUSE_VERSION

    def __post_init__(self) -> None:
        if self.lesson_kind not in {
            "missed_forced_mate",
            "allowed_forced_mate",
            "exchange_sequence",
            "missed_material_opportunity",
        }:
            raise ValueError("unknown verified-line lesson kind")
        if self.phase not in {"opening", "middlegame", "endgame"}:
            raise ValueError("unknown game phase")
        if self.position_kind not in {"pawn_ending", "general"}:
            raise ValueError("unknown verified-line position kind")
        if not self.played_move_san or not self.best_move_san:
            raise ValueError("verified-line moves must be non-empty")
        chess.parse_square(self.best_move_from)
        chess.parse_square(self.best_move_to)
        if not self.played_line_san or not self.best_line_san:
            raise ValueError("verified lines must be complete and non-empty")
        if self.mate_in is not None and self.mate_in < 1:
            raise ValueError("mate distance must be positive")
        if bool(self.reply_san) != bool(self.reply_from and self.reply_to):
            raise ValueError("reply identity must be complete")
        if (
            self.branch_evidence is not None
            and self.proof_version != VERIFIED_LINE_CAUSAL_EVIDENCE_VERSION
        ):
            raise ValueError("causal branch evidence requires cause schema v2")

    @property
    def first_best_capture(self) -> Optional[VerifiedLineCapture]:
        return self.best_captures[0] if self.best_captures else None

    @property
    def fingerprint(self) -> str:
        payload = json.dumps(
            self.contract_dict(include_fingerprint=False),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def contract_dict(self, *, include_fingerprint: bool = True) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "schema_version": self.proof_version,
            "kind": "verified_stored_line",
            "lesson_kind": self.lesson_kind,
            "phase": self.phase,
            "position_kind": self.position_kind,
            "played_move_san": self.played_move_san,
            "best_move_san": self.best_move_san,
            "best_move_from": self.best_move_from,
            "best_move_to": self.best_move_to,
            "played_line_san": list(self.played_line_san),
            "best_line_san": list(self.best_line_san),
            "played_captures": [item.contract_dict() for item in self.played_captures],
            "best_captures": [item.contract_dict() for item in self.best_captures],
            "played_net_material_gain_cp": self.played_net_material_gain_cp,
            "best_net_material_gain_cp": self.best_net_material_gain_cp,
            "played_purposes": list(self.played_purposes),
            "mate_in": self.mate_in,
            "reply_san": self.reply_san,
            "reply_from": self.reply_from,
            "reply_to": self.reply_to,
            "relationships": [item.contract_dict() for item in self.relationships],
            "proof": {
                "authority": self.proof_authority,
                "version": self.proof_version,
            },
        }
        if self.branch_evidence is not None:
            payload["branch_evidence"] = self.branch_evidence.contract_dict()
        if include_fingerprint:
            payload["fingerprint"] = self.fingerprint
        return payload


ReviewTeachingCause = LegalMaterialLossCause | VerifiedLineCause | ExactEndgameCause

# Phase boundary thresholds (mirrors detect_phase in game_decryption_v5_service)
_OPENING_MAX_MOVE_HIGH_PIECES = 10  # if piece_count >= 28
_OPENING_MAX_MOVE_MID_PIECES = 15   # if piece_count >= 24

# Eval thresholds — kept inside the extractor so renderers don't drift
# into their own "winning/losing" semantics. Numeric, deterministic,
# universally reusable. Renderers consume the booleans, not the threshold.
EVAL_WINNING_THRESHOLD_CP = 200    # user_is_winning when user_eval_after >= +200cp
EVAL_LOSING_THRESHOLD_CP = -200    # user_is_losing  when user_eval_after <= -200cp
WALKED_INTO_MATE_CP = 3000         # an eval this far down is a mate (services/severity.MATE_SENTINEL_CP)

# Exchange loss threshold — for is_exchange_losing flag (Phase 2).
# A move whose SEE loses more than this counts as a material-losing
# exchange. Set above small-fluctuation noise (a half-pawn).
EXCHANGE_LOSS_THRESHOLD_CP = 50


# ────────────────────────────────────────────────────────────────────
# Helpers (private — no chess judgment, just data)
# ────────────────────────────────────────────────────────────────────


def _fork_wins(board: "chess.Board", move: "chess.Move",
               board_before: "chess.Board" = None, played: "chess.Move" = None,
               line: Optional[List[str]] = None, targets: Optional[List[str]] = None) -> bool:
    """The stored reply is a fork that wins material: the fork prover shows it
    wins whatever the answer (position_reasons.is_proved_fork), or the stored
    line really loses one of the forked pieces (line_balance.lost_or_not).
    `board` is after the move played; `line` is the stored line after it."""
    from services.line_balance import LOST, lost_or_not
    from services.position_reasons import is_proved_fork

    try:
        if is_proved_fork(board, move):
            return True
        if board_before is None or played is None or not line or not targets:
            return False
        moves = [board_before.san(played), *[str(s) for s in line]]
        squares = {chess.parse_square(sq) for sq in targets}
        walk = board_before.copy(stack=False)
        for i, san in enumerate(moves):
            step = walk.parse_san(san)
            if i % 2 == 1 and step.to_square in squares and walk.piece_at(step.to_square) is not None:
                return lost_or_not(board_before.fen(), moves, i)[0] == LOST
            walk.push(step)
    except Exception:
        return False
    return False


def _normalize_san(san: str) -> str:
    """Strip annotation suffixes (!, ?, +, #) so equality comparisons work."""
    return (san or "").rstrip("!?+#")


def _freeze_state_key(components: Dict[str, Any]) -> Tuple:
    """Convert a state-key components dict to a hashable tuple.

    Used by the Phase 0.5 state-keyed suppression layer
    (see project_suppression_key_overhaul.md).

    Sorted by key so the tuple is stable across detectors. Nested
    lists are converted to tuples; everything else must be already
    hashable (str / int / bool / None).
    """
    items = []
    for k in sorted(components):
        v = components[k]
        if isinstance(v, list):
            v = tuple(v)
        elif isinstance(v, dict):
            v = _freeze_state_key(v)
        items.append((k, v))
    return tuple(items)


def _piece_type_at(board: chess.Board, square: int) -> Optional[int]:
    p = board.piece_at(square)
    return p.piece_type if p else None


def _piece_name_at(board: chess.Board, square: int) -> Optional[str]:
    pt = _piece_type_at(board, square)
    return PIECE_TYPE_NAMES.get(pt) if pt is not None else None


def _attackers_of(board: chess.Board, color: chess.Color, square: int) -> List[Tuple[str, str]]:
    """Return [(square_name, piece_name), ...] for every piece of `color`
    that attacks `square` in the given board position."""
    out: List[Tuple[str, str]] = []
    for sq in board.attackers(color, square):
        p = board.piece_at(sq)
        if p:
            out.append((chess.square_name(sq), PIECE_TYPE_NAMES.get(p.piece_type, "piece")))
    return out


def _detect_phase(board: chess.Board, full_move_number: int) -> str:
    """Game-phase determination mirrored from V5's detect_phase.
    Returns one of: opening | middlegame | endgame."""
    piece_count = len(board.piece_map())
    queens = (
        len(board.pieces(chess.QUEEN, chess.WHITE))
        + len(board.pieces(chess.QUEEN, chess.BLACK))
    )
    if full_move_number <= _OPENING_MAX_MOVE_HIGH_PIECES and piece_count >= 28:
        return "opening"
    if full_move_number <= _OPENING_MAX_MOVE_MID_PIECES and piece_count >= 24:
        return "opening"
    if queens == 0 or piece_count <= 12:
        return "endgame"
    if piece_count <= 18:
        return "endgame"
    return "middlegame"


# ────────────────────────────────────────────────────────────────────
# Static Exchange Evaluation (SEE) — chess-textbook capture-sequence math.
#
# Walks the recapture sequence on a target square. At each ply, the side
# to move uses their CHEAPEST available attacker and the OPPOSING side
# (now to move) decides whether to continue or stop. The "stop or
# continue" choice is the standard backwards pass:
#     gain[d] = -max(-gain[d], gain[d+1])
#
# Returns SEE in centipawns from the INITIATING side's perspective:
#     SEE > 0  → exchange wins material for initiator
#     SEE == 0 → even trade (or exchange not played)
#     SEE < 0  → exchange loses material; initiator should NOT initiate
#
# Why we need SEE instead of raw attacker/defender counts:
#   - pinned defenders don't really defend
#   - x-ray defenders/attackers need lining up
#   - piece-value imbalance: P-defended Q is still lost to a R attack
#   - recapture order matters (cheapest-first or you waste material)
# Counts get all of these wrong. SEE gets them right by simulation.
#
# Implementation notes:
#   - We exclude pieces already used in earlier captures from being
#     reused (the `consumed` set).
#   - Pinned attackers that can't legally move to the target are skipped
#     (would otherwise hang the king).
#   - En-passant is supported: the captured pawn is identified before
#     the simulated move.
# ────────────────────────────────────────────────────────────────────

def _square_set(squares) -> chess.SquareSet:
    """Tolerant SquareSet builder accepting iterables of squares."""
    if isinstance(squares, chess.SquareSet):
        return squares
    out = chess.SquareSet()
    for sq in squares:
        out.add(sq)
    return out


def _is_pinned_against_target(board: chess.Board, attacker_sq: int, target_sq: int) -> bool:
    """True if the piece on `attacker_sq` is absolutely pinned in a way
    that prevents it from moving to `target_sq` (i.e. moving there
    would expose its own king).

    Uses python-chess `board.pin(color, square)` which returns the set
    of squares the pinned piece CAN move to along the pin line. This
    check is TURN-INDEPENDENT — works whether or not the piece's side
    is currently to move (important inside SEE simulation where we
    flip sides on each ply without actually pushing moves).
    """
    piece = board.piece_at(attacker_sq)
    if not piece:
        return True
    if not board.is_pinned(piece.color, attacker_sq):
        return False
    # Get the squares the pinned piece can still legally reach.
    pin_mask = board.pin(piece.color, attacker_sq)
    # pin_mask may be a SquareSet or an int bitboard depending on version
    if isinstance(pin_mask, chess.SquareSet):
        return target_sq not in pin_mask
    return not (chess.BB_SQUARES[target_sq] & pin_mask)


def detect_relevant_king_pin(
    board: chess.Board,
    mover_color: chess.Color,
    played_move: Optional[chess.Move] = None,
    best_move: Optional[chess.Move] = None,
) -> Optional[Dict[str, Any]]:
    """The mover's most valuable non-pawn piece ABSOLUTELY pinned to its own king,
    when the pin is RELEVANT to this move — the pinned piece is attacked, OR a move
    under discussion (played/best) defends it. Emits GEOMETRIC EVIDENCE only (LAW 3:
    detectors emit geometry, the renderer labels it "pinned"): the pinned piece + its
    square + the pinning enemy slider + its square. Board-verified via board.is_pinned
    + the pin ray. Returns None when no relevant king-pin exists.
    docs/reasoning_correctness_scope.md — the crux the caption kept missing (m9)."""
    king_sq = board.king(mover_color)
    if king_sq is None:
        return None
    enemy = not mover_color
    best_ev: Optional[tuple] = None
    for sq, p in board.piece_map().items():
        if p.color != mover_color or p.piece_type in (chess.PAWN, chess.KING):
            continue
        if not board.is_pinned(mover_color, sq):
            continue
        # The pinner = the enemy slider on the pin ray (board.pin returns the ray).
        ray = board.pin(mover_color, sq)
        ray_sqs = ray if isinstance(ray, chess.SquareSet) else chess.SquareSet(ray)
        pinner_sq = None
        for rsq in ray_sqs:
            rp = board.piece_at(rsq)
            if rp is not None and rp.color == enemy and rp.piece_type in (
                chess.BISHOP, chess.ROOK, chess.QUEEN
            ):
                pinner_sq = rsq
                break
        if pinner_sq is None:
            continue
        # Relevance: attacked, OR a move under discussion adds a defender of it.
        relevant = bool(board.attackers(enemy, sq))
        if not relevant:
            for mv in (played_move, best_move):
                if mv is None or mv.from_square == sq:
                    continue
                b2 = board.copy()
                try:
                    b2.push(mv)
                except Exception:
                    continue
                if sq in b2.attacks(mv.to_square):
                    relevant = True
                    break
        if not relevant:
            continue
        val = PIECE_VALUE_CP.get(p.piece_type, 0)
        if best_ev is None or val > best_ev[0]:
            pinner = board.piece_at(pinner_sq)
            best_ev = (val, {
                "piece": PIECE_TYPE_NAMES.get(p.piece_type, "piece"),
                "square": chess.square_name(sq),
                "pinner_piece": PIECE_TYPE_NAMES.get(pinner.piece_type, "piece"),
                "pinner_square": chess.square_name(pinner_sq),
            })
    return best_ev[1] if best_ev else None


def static_exchange_eval(board: chess.Board, target_sq: int, initiating_side: chess.Color) -> int:
    """
    Compute SEE on `target_sq` assuming `initiating_side` makes the
    first capture using their cheapest legal attacker. Returns net
    material in centipawns from `initiating_side`'s POV.

    If `initiating_side` has no legal attacker on `target_sq`, returns 0.
    """
    # Find cheapest legal NON-KING attacker from initiating_side.
    # Kings are excluded from SEE recapture sequences by convention:
    # a king "recapture" is only legal when no other opponent attacker
    # remains AND the destination square isn't attacked. Modelling that
    # exactly is fragile; the conservative choice (skip the king) yields
    # SEE estimates that are correct in middlegame positions and slightly
    # too-cautious in some K+P endgames. Tracked as a Phase-1 limitation
    # in design doc §18.1.
    attackers = board.attackers(initiating_side, target_sq)
    if not attackers:
        return 0

    cheapest_sq = None
    cheapest_val = 10 ** 9
    for sq in attackers:
        piece = board.piece_at(sq)
        if not piece:
            continue
        if piece.piece_type == chess.KING:
            continue
        if _is_pinned_against_target(board, sq, target_sq):
            continue
        val = PIECE_VALUE_CP.get(piece.piece_type, 0)
        if val < cheapest_val:
            cheapest_val = val
            cheapest_sq = sq

    if cheapest_sq is None:
        return 0

    captured = board.piece_at(target_sq)
    if not captured:
        return 0
    captured_val = PIECE_VALUE_CP.get(captured.piece_type, 0)

    # First capture
    gain = [captured_val]
    current_piece_val = cheapest_val  # piece that just moved onto target
    consumed = {cheapest_sq}
    side = not initiating_side

    while True:
        # Same king-skip rule applies on every recapture ply.
        candidates = board.attackers(side, target_sq) & ~_square_set(consumed)
        cheapest_sq = None
        cheapest_val_iter = 10 ** 9
        for sq in candidates:
            piece = board.piece_at(sq)
            if not piece:
                continue
            if piece.piece_type == chess.KING:
                continue
            if _is_pinned_against_target(board, sq, target_sq):
                continue
            val = PIECE_VALUE_CP.get(piece.piece_type, 0)
            if val < cheapest_val_iter:
                cheapest_val_iter = val
                cheapest_sq = sq

        if cheapest_sq is None:
            break

        gain.append(current_piece_val - gain[-1])
        consumed.add(cheapest_sq)
        current_piece_val = cheapest_val_iter
        side = not side

    # Backwards pass: at each level, the side can choose not to continue.
    for d in range(len(gain) - 2, -1, -1):
        gain[d] = -max(-gain[d], gain[d + 1])

    return gain[0]


def _captured_value_for_legal_move(board: chess.Board, move: chess.Move) -> int:
    """Material removed by one legal capture, including en passant."""
    if board.is_en_passant(move):
        return PIECE_VALUE_CP[chess.PAWN]
    captured = board.piece_at(move.to_square)
    return PIECE_VALUE_CP.get(captured.piece_type, 0) if captured else 0


def _promotion_gain_for_move(move: chess.Move) -> int:
    """Material created when a pawn capture promotes on the exchange square."""
    if move.promotion is None:
        return 0
    return PIECE_VALUE_CP.get(move.promotion, 0) - PIECE_VALUE_CP[chess.PAWN]


def ways_out_of_check(board: chess.Board) -> List[str]:
    """What the side in check can really do, read off its legal moves:
    any of "move the king", "block the check", "take the <checker>"."""
    ways: List[str] = []
    checkers = board.checkers()
    for move in board.legal_moves:
        taken = move.to_square
        if board.is_en_passant(move):
            taken = chess.square(chess.square_file(move.to_square),
                                 chess.square_rank(move.from_square))
        if taken in checkers:
            way = f"take the {PIECE_TYPE_NAMES[board.piece_type_at(taken)]}"
        elif board.piece_type_at(move.from_square) == chess.KING:
            way = "move the king"
        else:
            way = "block the check"
        if way not in ways:
            ways.append(way)
    return sorted(ways, key=lambda w: (w != "move the king", w != "block the check", w))


def legal_exchange_gain(
    board: chess.Board,
    target_sq: int,
    initiating_side: chess.Color,
    *,
    first_move: Optional[chess.Move] = None,
) -> int:
    """Exact material gain for legal captures on one square.

    Unlike :func:`static_exchange_eval`, this pushes every capture on a copied
    board. That makes newly opened x-rays, king safety, checks, pins and king
    recaptures part of the truth. The side to move may stop at every later
    step; ``first_move`` forces only the already-played first capture.

    This function deliberately requires ``initiating_side == board.turn``.
    The older static evaluator also supports hypothetical captures by the side
    that is *not* to move, which is useful for shape research but is not valid
    evidence that a hanging piece can be taken now.
    """
    if initiating_side != board.turn:
        raise ValueError("legal_exchange_gain requires initiating_side to move")

    def best_gain(work: chess.Board, depth: int = 0) -> int:
        if depth > 32:
            return 0
        best = 0  # the side to move may decline the exchange
        for move in list(work.legal_moves):
            if move.to_square != target_sq or not work.is_capture(move):
                continue
            immediate = (
                _captured_value_for_legal_move(work, move)
                + _promotion_gain_for_move(move)
            )
            after = work.copy(stack=False)
            after.push(move)
            best = max(best, immediate - best_gain(after, depth + 1))
        return best

    if first_move is None:
        return best_gain(board)

    if (
        first_move not in board.legal_moves
        or first_move.to_square != target_sq
        or not board.is_capture(first_move)
    ):
        raise ValueError("first_move must be a legal capture on target_sq")
    immediate = (
        _captured_value_for_legal_move(board, first_move)
        + _promotion_gain_for_move(first_move)
    )
    after = board.copy(stack=False)
    after.push(first_move)
    return immediate - best_gain(after, 1)


def _capture_is_refuted_elsewhere(
    board: chess.Board,
    capture: chess.Move,
    captured_gain_cp: int,
    owner: chess.Color,
) -> bool:
    """True when taking the piece costs the capturer more than it wins.

    legal_exchange_gain only reasons about the target square, so it proves
    "capturing on e4 wins a knight" while staying silent about what the
    capture leaves behind. A knight holding a diagonal in front of its own
    queen is the everyday case: taking is legal, wins a knight on that
    square, and drops the queen on the next move.

    One ply is enough for the family that matters -- the capturer moves a
    piece that was doing a job, and the owner collects immediately somewhere
    else. Anything deeper is left to the engine gate above this.
    """
    try:
        after = board.copy(stack=False)
        after.push(capture)
        best_counter_cp = 0
        for reply in after.legal_moves:
            if not after.is_capture(reply):
                continue
            if reply.to_square == capture.to_square:
                # Recaptures on the contested square are already inside
                # legal_exchange_gain; only gains elsewhere are new news.
                continue
            gain = legal_exchange_gain(
                after, reply.to_square, owner, first_move=reply
            )
            if gain > best_counter_cp:
                best_counter_cp = gain
        return best_counter_cp > captured_gain_cp
    except Exception:
        return False


def legally_hanging_pieces(
    board: chess.Board,
    owner: chess.Color,
    minimum_gain_cp: int,
) -> List[Dict[str, Any]]:
    """Return owner pieces the side to move can win by legal exchange.

    This is the structured player-facing view of ``legal_exchange_gain``.
    ``owner`` must be the side that just moved, so the opponent is currently
    entitled to capture. The caller supplies the product-specific material
    floor; this function owns only chess truth.
    """
    if board.turn == owner:
        raise ValueError("legally_hanging_pieces requires the opponent to move")

    facts: List[Dict[str, Any]] = []
    for target_sq, piece in board.piece_map().items():
        if piece.color != owner or piece.piece_type == chess.KING:
            continue

        material_loss_cp = legal_exchange_gain(board, target_sq, board.turn)
        if material_loss_cp < minimum_gain_cp:
            continue

        winning_move = None
        winning_gain = 0
        for move in list(board.legal_moves):
            if move.to_square != target_sq or not board.is_capture(move):
                continue
            forced_gain = legal_exchange_gain(
                board,
                target_sq,
                board.turn,
                first_move=move,
            )
            if forced_gain > winning_gain:
                winning_gain = forced_gain
                winning_move = move

        # A piece is only hanging if taking it is actually good. Without
        # this, any attacked piece was reported as lost material even when
        # the capture hands back more than it wins.
        if winning_move is not None and _capture_is_refuted_elsewhere(
            board, winning_move, winning_gain, owner
        ):
            continue

        facts.append({
            "square": chess.square_name(target_sq),
            "piece_type": PIECE_TYPE_NAMES.get(piece.piece_type, "piece"),
            "piece_type_id": piece.piece_type,
            "piece_value_cp": PIECE_VALUE_CP.get(piece.piece_type, 0),
            "material_loss_cp": material_loss_cp,
            "winning_capture_san": board.san(winning_move) if winning_move else None,
            "winning_capture_uci": winning_move.uci() if winning_move else None,
        })

    facts.sort(
        key=lambda fact: (
            -fact["material_loss_cp"],
            -fact["piece_value_cp"],
            fact["square"],
        )
    )
    return facts


def verified_move_purposes(
    *, fen_before: str, played_san: str
) -> Tuple[str, ...]:
    """Return only literal, board-verifiable purposes of the played move."""
    try:
        board = chess.Board(fen_before)
        move = board.parse_san(played_san)
    except (ValueError, AssertionError):
        return ()
    piece = board.piece_at(move.from_square)
    opponent = not board.turn
    was_capture = board.is_capture(move)
    home_squares = {
        chess.B1,
        chess.G1,
        chess.C1,
        chess.F1,
        chess.B8,
        chess.G8,
        chess.C8,
        chess.F8,
    }
    purposes: List[str] = []
    board.push(move)
    moved = board.piece_at(move.to_square)
    if board.is_check():
        purposes.append("gives_check")
    if was_capture:
        purposes.append("captures")
    if (
        piece is not None
        and piece.piece_type in {chess.KNIGHT, chess.BISHOP}
        and move.from_square in home_squares
    ):
        purposes.append("develops")
    enemy_king = board.king(opponent)
    if moved is not None and enemy_king is not None:
        king_ring = set(chess.SquareSet(chess.BB_KING_ATTACKS[enemy_king]))
        if set(board.attacks(move.to_square)) & king_ring:
            purposes.append("pressures_king_ring")
    if moved is not None and any(
        (target := board.piece_at(square)) is not None
        and target.color == opponent
        for square in board.attacks(move.to_square)
    ):
        purposes.append("attacks_opponent_piece")
    return tuple(purposes)


# Cost guard mirroring concept_attribution.MAX_ALTERNATIVES: the avoidability
# search costs one exchange-truth run per legal move. It only runs once a cause
# has already been built (~8% of user moves in a 400-game sample), so the
# amortised cost is small.
MAX_SAVING_ALTERNATIVES = 60


def _material_loss_avoidable_with(
    *,
    before: chess.Board,
    owner: chess.Color,
    origin_square: int,
    target_piece_type: int,
    minimum_gain_cp: int,
    prefer: Optional[chess.Move] = None,
) -> Optional[Tuple[str, str]]:
    """Return (SAN, square kept on) of a legal move that keeps this piece.

    None when no legal move keeps it.

    This is clause 2 of the attribution contract in
    services/concept_attribution.py, applied to material loss: a move is only
    blamed for losing a piece when some other legal move would have kept it.
    If every move loses it, losing it is not this move's fault.

    A move only counts as saving the piece when the piece survives AND nothing
    of equal or greater value is left winnable -- otherwise "Rg1 would have
    kept the rook" is true only because it hands over the queen instead.

    Which saving move is named matters, because the card prints it as the
    remedy. The engine's move is tried first; failing that, the first move
    that leaves nothing hanging at all; only then any move that keeps the
    piece. The first-legal-move rule this replaces named Bxe6 for Qf3 on
    r1bqk2r/pp1p1ppp/4pn2/4n3/1b2P3/1BN5/PPP2PPP/R1BQK1NR w -- a bishop given
    for a pawn -- when the engine's Bd2 also kept the queen.
    """
    target_value = PIECE_VALUE_CP.get(target_piece_type, 0)

    def _kept(alternative: chess.Move) -> Optional[Tuple[str, bool]]:
        """(square kept on, nothing else hanging) when the piece is kept."""
        after_alt = before.copy(stack=False)
        after_alt.push(alternative)
        # Where the piece stands once the alternative is played.
        square_after = (
            alternative.to_square
            if alternative.from_square == origin_square
            else origin_square
        )
        survivor = after_alt.piece_at(square_after)
        if (
            survivor is None
            or survivor.color != owner
            or survivor.piece_type != target_piece_type
        ):
            return None
        still_hanging = legally_hanging_pieces(after_alt, owner, minimum_gain_cp)
        square_after_name = chess.square_name(square_after)
        for item in still_hanging:
            item_square = str(item.get("square") or "")
            if item_square == square_after_name:
                return None
            # Saving it by giving up something at least as valuable is not a save.
            if int(item.get("material_loss_cp") or 0) >= target_value:
                return None
        return square_after_name, not still_hanging

    def _named(alternative: chess.Move, square: str) -> Optional[Tuple[str, str]]:
        try:
            return before.san(alternative), square
        except (ValueError, AssertionError):
            return None

    if prefer is not None and prefer in before.legal_moves:
        kept = _kept(prefer)
        if kept is not None:
            return _named(prefer, kept[0])
    fallback: Optional[Tuple[chess.Move, str]] = None
    for index, alternative in enumerate(before.legal_moves):
        if index >= MAX_SAVING_ALTERNATIVES:
            break
        if alternative == prefer:
            continue
        kept = _kept(alternative)
        if kept is None:
            continue
        if kept[1]:
            return _named(alternative, kept[0])
        if fallback is None:
            fallback = (alternative, kept[0])
    if fallback is not None:
        return _named(*fallback)
    return None


def build_legal_material_loss_cause(
    *,
    fen_before: str,
    played_san: str,
    best_move_san: str,
    minimum_gain_cp: int,
) -> Optional[LegalMaterialLossCause]:
    """Build one exact loose-piece cause, or abstain when proof is incomplete.

    The best-move purpose is deliberately narrow. It is named only when the
    engine move moves the affected piece, captures its exact attacker, or adds
    a legal defender and the same exchange is no longer winning.
    """
    if not isinstance(minimum_gain_cp, int) or minimum_gain_cp <= 0:
        raise ValueError("minimum_gain_cp must be a positive integer")
    try:
        before = chess.Board(fen_before)
        played = before.parse_san(played_san)
        best = before.parse_san(best_move_san)
    except (ValueError, AssertionError):
        return None

    owner = before.turn
    opponent = not owner
    if best == played:
        # The engine's move IS the move played, so there is no better line to
        # offer and nothing was given away by choosing it. Without this the
        # card recommended the move back to the player -- "Nxe4 was the safer
        # move" printed under a card about playing Nxe4.
        return None
    if played.promotion is not None:
        # Promotion exchanges need dedicated wording for the material created
        # by promotion; the simple piece-for-piece contract cannot say this
        # completely, so it abstains.
        return None
    played_capture: Optional[PieceOnSquare] = None
    played_material_gain_cp = 0
    if before.is_capture(played):
        capture_square = played.to_square
        if before.is_en_passant(played):
            capture_square += -8 if owner == chess.WHITE else 8
        captured = before.piece_at(capture_square)
        if captured is None or captured.color == owner:
            return None
        played_capture = PieceOnSquare(
            piece=PIECE_TYPE_NAMES[captured.piece_type],
            square=chess.square_name(capture_square),
        )
        played_material_gain_cp = PIECE_VALUE_CP.get(captured.piece_type, 0)
    after_played = before.copy(stack=False)
    after_played.push(played)
    hanging = legally_hanging_pieces(after_played, owner, minimum_gain_cp)
    if not hanging:
        return None

    target_fact = hanging[0]
    net_material_loss_cp = (
        int(target_fact.get("material_loss_cp") or 0)
        - played_material_gain_cp
    )
    if net_material_loss_cp < minimum_gain_cp:
        return None
    target_square = chess.parse_square(str(target_fact["square"]))
    target = after_played.piece_at(target_square)
    try:
        reply = chess.Move.from_uci(str(target_fact.get("winning_capture_uci") or ""))
    except ValueError:
        return None
    if reply not in after_played.legal_moves or not after_played.is_capture(reply):
        return None
    # If the capture we are about to narrate is CHECKMATE, material is the
    # wrong lesson entirely: the player is being mated and the card would
    # discuss a rook. Measured over 500 games, 5 of 641 loose-piece cards had a
    # mate as their punishment -- rare, but wrong in the worst way when it
    # fires (e.g. "Ne2 ... Qxe2#" narrated as a lost knight at cp_loss 8742).
    # Abstain so the mate-specific path owns the moment.
    after_reply = after_played.copy(stack=False)
    after_reply.push(reply)
    if after_reply.is_checkmate():
        return None
    attacker = after_played.piece_at(reply.from_square)
    if (
        target is None
        or target.color != owner
        or attacker is None
        or attacker.color != opponent
    ):
        return None

    best_was_capture = before.is_capture(best)
    captured_by_best = (
        before.piece_at(best.to_square) if best_was_capture else None
    )
    after_best = before.copy(stack=False)
    after_best.push(best)
    hanging_after_best = legally_hanging_pieces(
        after_best, owner, minimum_gain_cp
    )
    hanging_squares_after_best = {
        str(item.get("square") or "") for item in hanging_after_best
    }
    target_name = chess.square_name(target_square)

    # Clause 2 of the attribution contract in services/concept_attribution.py:
    # "a move is only blamed for a concept when ... it was avoidable -- at
    # least one legal alternative did not flip it. Clause 2 is what stops the
    # coach blaming a player for a lost position."
    #
    # That standard was written for pawn races, back-rank mates and trapped
    # pieces and never reached this path, which is the highest-volume card in
    # the product. So it asked only "is something hanging after the played
    # move?" and blamed the move for whatever it found -- including pieces
    # that no move could have saved.
    #
    # Flagged live 2026-09-09 (Qa4, "4r2k/5pp1/p4b1p/8/7P/1QP5/1P3Pq1/2KN3R w"):
    # the rook on h1 was already hanging before the move and no legal move
    # kept it. The card blamed Qa4 for it and offered Qxf7 as "safer" when
    # Qxf7 loses the rook too, while Qa4 was only 19cp behind. The capture it
    # warned about (Qxh1) would in fact have thrown away the opponent's win
    # (-864cp to -43cp after Qxe8+).
    played_piece = before.piece_at(played.from_square)
    affected_origin_before = (
        played.from_square
        if target_square == played.to_square
        and played_piece is not None
        and played_piece.color == owner
        and played_piece.piece_type == target.piece_type
        else target_square
    )
    # Track the piece from where it stood BEFORE the played move. When the
    # played move is the capture that put it on the target square, the target
    # square holds an enemy piece in `before` -- searching from there finds no
    # alternatives at all and would call every capture-into-a-loss
    # "unavoidable". affected_origin_before is the existing answer to
    # "where was the affected piece before this move".
    avoidable = _material_loss_avoidable_with(
        before=before,
        owner=owner,
        origin_square=affected_origin_before,
        target_piece_type=target.piece_type,
        minimum_gain_cp=minimum_gain_cp,
        prefer=best,
    )
    if avoidable is None:
        return None
    avoidable_with_san, avoidable_keeps_on = avoidable
    target_after_best = after_best.piece_at(target_square)
    affected_remains_on_target = (
        affected_origin_before == target_square
        and target_after_best is not None
        and target_after_best.color == owner
        and target_after_best.piece_type == target.piece_type
    )
    purpose: Optional[str] = None
    if best.from_square == affected_origin_before and chess.square_name(
        best.to_square
    ) not in hanging_squares_after_best:
        purpose = "moves_affected_piece"
    elif (
        affected_remains_on_target
        and
        captured_by_best is not None
        and best.to_square == reply.from_square
        and target_name not in hanging_squares_after_best
    ):
        purpose = "removes_attacker"
    elif (
        affected_remains_on_target
        and
        target_name not in hanging_squares_after_best
        and best.to_square in after_best.attackers(owner, target_square)
    ):
        purpose = "adds_defender"

    return LegalMaterialLossCause(
        affected=PieceOnSquare(
            piece=PIECE_TYPE_NAMES[target.piece_type], square=target_name
        ),
        attacker=PieceOnSquare(
            piece=PIECE_TYPE_NAMES[attacker.piece_type],
            square=chess.square_name(reply.from_square),
        ),
        punishment_san=str(target_fact.get("winning_capture_san") or ""),
        material_loss_cp=net_material_loss_cp,
        best_move_san=best_move_san,
        best_move_purpose=purpose,
        best_move_from=chess.square_name(best.from_square),
        best_move_to=chess.square_name(best.to_square),
        avoidable_with_san=avoidable_with_san,
        avoidable_keeps_on=avoidable_keeps_on,
        affected_from=(
            chess.square_name(affected_origin_before)
            if affected_origin_before != target_square
            else None
        ),
        played_capture=played_capture,
        played_purposes=verified_move_purposes(
            fen_before=fen_before, played_san=played_san
        ),
    )


def _verified_line_capture(raw: Any) -> VerifiedLineCapture:
    return VerifiedLineCapture(
        ply=int(raw.ply),
        actor=str(raw.actor),
        move_san=str(raw.move_san),
        origin=str(raw.origin),
        destination=str(raw.destination),
        capturing_piece=str(raw.capturing_piece),
        captured_piece=str(raw.captured_piece),
        captured_square=str(raw.captured_square),
        captured_value_cp=int(raw.captured_value_cp),
    )


def _capture_identity(
    capture: VerifiedLineCapture,
) -> Tuple[str, str, str]:
    """Identify the payoff target without conflating branch move order."""
    return (
        capture.actor,
        capture.captured_piece,
        capture.captured_square,
    )


def _capture_difference(
    primary: Tuple[VerifiedLineCapture, ...],
    comparison: Tuple[VerifiedLineCapture, ...],
) -> Tuple[VerifiedLineCapture, ...]:
    remaining: Dict[Tuple[str, str, str], int] = {}
    for capture in comparison:
        key = _capture_identity(capture)
        remaining[key] = remaining.get(key, 0) + 1
    unique = []
    for capture in primary:
        key = _capture_identity(capture)
        if remaining.get(key, 0):
            remaining[key] -= 1
        else:
            unique.append(capture)
    return tuple(unique)


def _branch_terminal(replay: Any) -> str:
    if replay.checkmate:
        first_actor_color = chess.Board(replay.initial_fen).turn
        if replay.checkmating_color == first_actor_color:
            return "initiator_mates"
        return "opponent_mates"
    if replay.events and replay.events[-1].stalemate:
        return "stalemate"
    return "none"


def _verified_branch_evidence(
    *,
    played_replay: Any,
    best_replay: Any,
    played_captures: Tuple[VerifiedLineCapture, ...],
    best_captures: Tuple[VerifiedLineCapture, ...],
) -> VerifiedBranchEvidence:
    difference = VerifiedBranchDifference(
        played_trace_fingerprint=played_replay.fingerprint,
        best_trace_fingerprint=best_replay.fingerprint,
        played_terminal=_branch_terminal(played_replay),
        best_terminal=_branch_terminal(best_replay),
        net_material_edge_cp=(
            best_replay.net_material_gain_cp
            - played_replay.net_material_gain_cp
        ),
        played_only_captures=_capture_difference(
            played_captures, best_captures
        ),
        best_only_captures=_capture_difference(
            best_captures, played_captures
        ),
        played_check_plies=tuple(
            event.ply for event in played_replay.events if event.gave_check
        ),
        best_check_plies=tuple(
            event.ply for event in best_replay.events if event.gave_check
        ),
        played_single_reply_plies=tuple(
            event.ply
            for event in played_replay.events
            if event.legal_reply_count == 1
        ),
        best_single_reply_plies=tuple(
            event.ply
            for event in best_replay.events
            if event.legal_reply_count == 1
        ),
        played_promotion_plies=tuple(
            event.ply
            for event in played_replay.events
            if event.promotion_piece is not None
        ),
        best_promotion_plies=tuple(
            event.ply
            for event in best_replay.events
            if event.promotion_piece is not None
        ),
    )
    return VerifiedBranchEvidence(
        played_trace=played_replay,
        best_trace=best_replay,
        difference=difference,
    )


def build_verified_branch_evidence(
    *,
    fen_before: str,
    played_san: str,
    best_move_san: str,
    pv_after_played: Tuple[Any, ...] | List[Any],
    pv_after_best: Tuple[Any, ...] | List[Any],
) -> Optional[VerifiedBranchEvidence]:
    """Build complete branch traces without selecting a lesson or motif."""
    try:
        before = chess.Board(fen_before)
        played = before.parse_san(played_san)
        best = before.parse_san(best_move_san)
    except (ValueError, AssertionError):
        return None
    if played == best:
        return None

    from services.stored_line_verifier import replay_stored_line

    played_replay = replay_stored_line(
        before,
        played,
        pv_after_played,
        include_events=True,
        resolve_ambiguous_continuation=True,
    )
    best_replay = replay_stored_line(
        before,
        best,
        pv_after_best,
        include_events=True,
        resolve_ambiguous_continuation=True,
    )
    if (
        not played_replay.complete
        or not best_replay.complete
        or not played_replay.events
        or not best_replay.events
    ):
        return None
    return _verified_branch_evidence(
        played_replay=played_replay,
        best_replay=best_replay,
        played_captures=tuple(
            _verified_line_capture(item)
            for item in played_replay.captures
        ),
        best_captures=tuple(
            _verified_line_capture(item)
            for item in best_replay.captures
        ),
    )


def _causal_step(
    event: StoredLineEvent,
    *,
    role: str,
    branch: str,
    fact_kind: str,
    target_piece: Optional[str] = None,
    target_piece_id: Optional[str] = None,
    target_square: Optional[str] = None,
    target_value_cp: Optional[int] = None,
) -> VerifiedCausalStep:
    return VerifiedCausalStep(
        role=role,
        branch=branch,
        ply=event.ply,
        fact_kind=fact_kind,
        actor=event.actor,
        move_san=event.move_san,
        moving_piece=event.moving_piece,
        moving_piece_id=event.moving_piece_id,
        origin=event.origin,
        destination=event.destination,
        target_piece=target_piece,
        target_piece_id=target_piece_id,
        target_square=target_square,
        target_value_cp=target_value_cp,
    )


def _captured_target(event: StoredLineEvent) -> Dict[str, Any]:
    if (
        event.captured_piece is None
        or event.captured_piece_id is None
        or event.captured_square is None
    ):
        raise ValueError("capture event has no complete target identity")
    return {
        "target_piece": event.captured_piece,
        "target_piece_id": event.captured_piece_id,
        "target_square": event.captured_square,
        "target_value_cp": event.captured_value_cp,
    }


def _state_after_for_piece(
    event: StoredLineEvent,
    piece_id: str,
) -> Optional[Any]:
    return next(
        (
            change.after
            for change in event.relation_changes
            if change.after is not None
            and change.after.piece_id == piece_id
        ),
        None,
    )


def _pawn_fork_targets_after(
    event: StoredLineEvent,
) -> Tuple[VerifiedForkTarget, ...]:
    """Return exact non-king opponent targets newly attacked by this pawn."""
    if event.moving_piece != "pawn":
        return ()
    targets = []
    for change in event.relation_changes:
        state = change.after
        if (
            state is None
            or state.actor != "opponent"
            or state.piece == "king"
            or event.destination not in state.enemy_attackers
        ):
            continue
        targets.append(
            VerifiedForkTarget(
                piece=state.piece,
                piece_id=state.piece_id,
                square=state.square,
            )
        )
    return tuple(sorted(targets, key=lambda item: (item.square, item.piece_id)))


def build_unsafe_recapture_pawn_fork_proof(
    *,
    post_opp_fen: str,
    user_best_reply_san: str,
    pv_after_best: Tuple[Any, ...] | List[Any],
) -> Optional[VerifiedUnsafeRecapturePawnFork]:
    """Prove capture → exact recapture → pawn fork → stored payoff.

    This is deliberately narrower than a general fork detector. It speaks only
    when all five plies are legal, the recapture takes the exact initiating
    piece, the pawn attacks that recapturing piece plus another persistent
    target, and the stored line resolves the double attack.
    """
    try:
        board = chess.Board(post_opp_fen)
        setup_move = board.parse_san(user_best_reply_san)
    except (ValueError, AssertionError, TypeError):
        return None

    # Local import avoids the module cycle: stored_line_verifier reads the
    # canonical piece-value table owned by this module.
    from services.stored_line_verifier import replay_stored_line

    replay = replay_stored_line(
        board,
        setup_move,
        pv_after_best,
        include_events=True,
        resolve_ambiguous_continuation=True,
    )
    if not replay.complete or len(replay.events) < 5:
        return None

    setup, recapture, fork, response, payoff = replay.events[:5]
    if (
        setup.actor != "initiator"
        or setup.captured_piece is None
        or setup.captured_piece_id is None
        or recapture.actor != "opponent"
        or recapture.captured_piece_id != setup.moving_piece_id
        or recapture.destination != setup.destination
        or recapture.moving_piece == "pawn"
        or fork.actor != "initiator"
        or fork.moving_piece != "pawn"
        or fork.captured_piece is not None
        or fork.promotion_piece is not None
        or response.actor != "opponent"
        or payoff.actor != "initiator"
        or payoff.captured_piece_id is None
    ):
        return None

    try:
        after_fork = chess.Board(fork.fen_after)
        fork_square = chess.parse_square(fork.destination)
        fork_piece = after_fork.piece_at(fork_square)
    except (ValueError, TypeError):
        return None
    if (
        fork_piece is None
        or fork_piece.piece_type != chess.PAWN
        or after_fork.is_pinned(fork_piece.color, fork_square)
    ):
        return None

    targets = _pawn_fork_targets_after(fork)
    recapturing_target = next(
        (
            target
            for target in targets
            if target.piece_id == recapture.moving_piece_id
            and target.square == recapture.destination
        ),
        None,
    )
    other_targets = tuple(
        target
        for target in targets
        if recapturing_target is None
        or target.piece_id != recapturing_target.piece_id
    )
    if recapturing_target is None or len(other_targets) != 1:
        return None
    other_target = other_targets[0]

    target_ids = {
        recapturing_target.piece_id,
        other_target.piece_id,
    }
    resolution_kind: Optional[str] = None
    if (
        response.moving_piece_id == other_target.piece_id
        and response.captured_piece_id == fork.moving_piece_id
        and payoff.captured_piece_id == response.moving_piece_id
    ):
        resolution_kind = "fork_target_captures_pawn_then_is_recaptured"
    elif (
        response.moving_piece_id in target_ids
        and payoff.moving_piece_id == fork.moving_piece_id
        and payoff.captured_piece_id in target_ids
        and payoff.captured_piece_id != response.moving_piece_id
    ):
        resolution_kind = "one_target_moves_pawn_captures_other"
    if resolution_kind is None:
        return None

    try:
        return VerifiedUnsafeRecapturePawnFork(
            setup=_causal_step(
                setup,
                role="setup",
                branch="best",
                fact_kind="capture_invites_exact_recapture",
                **_captured_target(setup),
            ),
            recapture=_causal_step(
                recapture,
                role="constraint",
                branch="best",
                fact_kind="opponent_recaptures_exact_setup_piece",
                **_captured_target(recapture),
            ),
            fork=_causal_step(
                fork,
                role="constraint",
                branch="best",
                fact_kind="pawn_attacks_recapturer_and_second_target",
            ),
            recapturing_target=recapturing_target,
            other_target=other_target,
            response=_causal_step(
                response,
                role="constraint",
                branch="best",
                fact_kind=(
                    "fork_target_captures_attacking_pawn"
                    if response.captured_piece_id == fork.moving_piece_id
                    else "fork_target_moves"
                ),
                **(
                    _captured_target(response)
                    if response.captured_piece_id is not None
                    else {}
                ),
            ),
            payoff=_causal_step(
                payoff,
                role="payoff",
                branch="best",
                fact_kind=(
                    "capture_recovers_fork_target"
                    if resolution_kind
                    == "fork_target_captures_pawn_then_is_recaptured"
                    else "forking_pawn_captures_second_target"
                ),
                **_captured_target(payoff),
            ),
            resolution_kind=resolution_kind,
            line_evidence=replay,
        )
    except (ValueError, TypeError):
        return None


def _supporting_target_line_proofs(
    *,
    board: chess.Board,
    played_uci: str,
    best_uci: str,
    pv_after_best: Tuple[Any, ...] | List[Any],
    cp_loss: Any,
) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """Reuse canonical exact proof owners; never recreate their motifs."""
    from services.aligned_tactic_puzzle_proof import (
        build_aligned_tactic_proof,
    )
    from services.fork_puzzle_proof import build_fork_proof
    from services.free_piece_puzzle_proof import build_free_piece_proof

    candidates = (
        build_free_piece_proof(board, played_uci, best_uci, cp_loss),
        build_fork_proof(
            board,
            played_uci,
            best_uci,
            pv_after_best,
            cp_loss,
        ),
        build_aligned_tactic_proof(
            board,
            played_uci,
            best_uci,
            pv_after_best,
            cp_loss,
        ),
    )
    verified = tuple(
        bundle
        for bundle in candidates
        if bundle is not None and bundle.verifier.verified
    )
    return (
        tuple(bundle.quality_id for bundle in verified),
        tuple(bundle.verifier.concept_id for bundle in verified),
    )


def _line_piece_material_yield_cp(
    events: Tuple[Any, ...],
    *,
    moving_piece_id: str,
    payoff_event: Any,
) -> int:
    """Return the proved material yield of one physical piece's sequence.

    A captured target is not a payoff when the capturing piece is simply
    recaptured for an equal or worse trade.  When the payoff is the final
    stored ply, a legal immediate recapture is treated pessimistically as a
    loss of the capturing piece.  This closes the four-ply horizon leak while
    preserving genuinely profitable exchanges such as bishop-for-rook.
    """
    later_recapture = next(
        (
            event
            for event in events[payoff_event.ply :]
            if event.captured_piece_id == moving_piece_id
        ),
        None,
    )
    captured_value_cp = sum(
        event.captured_value_cp
        for event in events
        if (
            event.moving_piece_id == moving_piece_id
            and event.captured_piece_id is not None
            and (
                later_recapture is None
                or event.ply < later_recapture.ply
            )
        )
    )
    if later_recapture is not None:
        return captured_value_cp - later_recapture.captured_value_cp

    last_piece_move = next(
        (
            event
            for event in reversed(events)
            if event.moving_piece_id == moving_piece_id
        ),
        payoff_event,
    )
    board = chess.Board(events[-1].fen_after)
    payoff_square = chess.parse_square(last_piece_move.destination)
    payoff_piece = board.piece_at(payoff_square)
    if payoff_piece is None or payoff_piece.color == board.turn:
        return captured_value_cp
    # Resolve the complete legal exchange on the payoff square. A legal
    # recapture is not automatically a refutation when the recapturing piece
    # is itself lost (for example ...Qxd4 Rxd4). The canonical legal exchange
    # evaluator pushes every capture, includes king legality and x-rays, and
    # lets each later side stop. Subtract only material the opponent can
    # actually win from initiating that exchange.
    return captured_value_cp - legal_exchange_gain(
        board,
        payoff_square,
        board.turn,
    )


def _causal_sequence_material_yield_cp(
    events: Tuple[Any, ...],
    *,
    payoff_piece_id: str,
    payoff_event: Any,
) -> int:
    """Net material proved by the complete sequence through one payoff.

    Every capture before the payoff is counted for its side, so an equal queen
    trade contributes zero rather than being mistaken for a queen sacrifice.
    The payoff piece's canonical yield then adds any pessimistic post-horizon
    recapture adjustment without counting its captures twice.
    """
    through_payoff = sum(
        (
            event.captured_value_cp
            if event.actor == "initiator"
            else -event.captured_value_cp
        )
        for event in events[: payoff_event.ply]
        if event.captured_piece_id is not None
    )
    payoff_piece_captures = sum(
        event.captured_value_cp
        for event in events[: payoff_event.ply]
        if (
            event.actor == "initiator"
            and event.moving_piece_id == payoff_piece_id
            and event.captured_piece_id is not None
        )
    )
    payoff_piece_yield = _line_piece_material_yield_cp(
        events,
        moving_piece_id=payoff_piece_id,
        payoff_event=payoff_event,
    )
    return through_payoff + payoff_piece_yield - payoff_piece_captures


def _piece_survives_stored_horizon(
    events: Tuple[Any, ...],
    *,
    piece_id: str,
) -> bool:
    """Require an escaping piece to remain safe through the stored horizon.

    A line ending immediately before a legal recapture does not prove that the
    piece was saved. If the same side is to move at the horizon, it has already
    survived to its next turn; otherwise every legal immediate capture is
    checked pessimistically.
    """
    if any(event.captured_piece_id == piece_id for event in events):
        return False
    last_piece_move = next(
        (
            event
            for event in reversed(events)
            if event.moving_piece_id == piece_id
        ),
        None,
    )
    if last_piece_move is None:
        return False
    board = chess.Board(events[-1].fen_after)
    square = chess.parse_square(last_piece_move.destination)
    piece = board.piece_at(square)
    if piece is None:
        return False
    if piece.color == board.turn:
        return True
    return not any(
        board.is_capture(move) and move.to_square == square
        for move in board.legal_moves
    )


def _piece_name_value_cp(piece_name: str) -> int:
    return next(
        (
            PIECE_VALUE_CP[piece_type]
            for piece_type, name in PIECE_TYPE_NAMES.items()
            if name == piece_name
        ),
        0,
    )


def _moved_piece_target(event: Any) -> Dict[str, Any]:
    return {
        "target_piece": event.moving_piece,
        "target_piece_id": event.moving_piece_id,
        "target_square": event.destination,
        "target_value_cp": _piece_name_value_cp(event.moving_piece),
    }


def _persistent_piece_attack_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep]]:
    best_events = evidence.best_trace.events
    if not best_events:
        return None
    setup_event = best_events[0]
    setup_state = _state_after_for_piece(
        setup_event, setup_event.moving_piece_id
    )
    if setup_state is None:
        return None
    played_captures = {
        event.captured_piece_id
        for event in evidence.played_trace.events
        if event.actor == "initiator" and event.captured_piece_id
    }
    candidates = []
    for payoff_event in best_events[1:]:
        if (
            payoff_event.actor != "initiator"
            or payoff_event.moving_piece_id != setup_event.moving_piece_id
            or payoff_event.captured_piece_id is None
            or payoff_event.captured_piece_id in played_captures
            or payoff_event.destination not in setup_state.attack_squares
        ):
            continue
        intervening = tuple(
            event
            for event in best_events[1 : payoff_event.ply - 1]
            if event.moving_piece_id == setup_event.moving_piece_id
        )
        if intervening:
            continue
        causal_sequence_yield_cp = _causal_sequence_material_yield_cp(
            best_events,
            payoff_piece_id=setup_event.moving_piece_id,
            payoff_event=payoff_event,
        )
        if causal_sequence_yield_cp <= 0:
            continue
        target_moves = tuple(
            event
            for event in best_events[1 : payoff_event.ply - 1]
            if event.moving_piece_id == payoff_event.captured_piece_id
        )
        if target_moves:
            target_move = target_moves[-1]
            if target_move.destination != payoff_event.destination:
                continue
            mechanism = "target_enters_controlled_square"
            constraint = _causal_step(
                target_move,
                role="constraint",
                branch="best",
                fact_kind="target_enters_controlled_square",
                target_piece=setup_event.moving_piece,
                target_piece_id=setup_event.moving_piece_id,
                target_square=setup_event.destination,
            )
        else:
            initial_target_square = payoff_event.captured_piece_id.rsplit(
                ":", 1
            )[-1]
            if initial_target_square != payoff_event.destination:
                continue
            target_state = _state_after_for_piece(
                setup_event, payoff_event.captured_piece_id
            )
            fact_kind = (
                "pinned_target"
                if target_state is not None
                and target_state.pinned_to_king
                else "target_starts_on_controlled_square"
            )
            mechanism = "persistent_piece_attack"
            constraint = _causal_step(
                setup_event,
                role="constraint",
                branch="best",
                fact_kind=fact_kind,
                **_captured_target(payoff_event),
            )
        candidates.append((
            payoff_event.captured_value_cp,
            -payoff_event.ply,
            mechanism,
            _causal_step(
                setup_event,
                role="setup",
                branch="best",
                fact_kind="establishes_persistent_attack",
                **_captured_target(payoff_event),
            ),
            constraint,
            _causal_step(
                payoff_event,
                role="payoff",
                branch="best",
                fact_kind="same_piece_captures_target",
                **_captured_target(payoff_event),
            ),
        ))
    if not candidates:
        return None
    _, _, mechanism, setup, constraint, payoff = max(
        candidates, key=lambda item: item[:2]
    )
    return mechanism, setup, constraint, payoff


def _exchange_sequence_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep]]:
    events = evidence.best_trace.events
    if len(events) < 3:
        return None
    first, second, third = events[:3]
    played_initiator_captures = {
        event.captured_piece_id
        for event in evidence.played_trace.events
        if event.actor == "initiator" and event.captured_piece_id
    }
    if (
        first.actor != "initiator"
        or first.captured_piece_id is None
        or first.captured_piece_id in played_initiator_captures
        or second.actor != "opponent"
        or second.captured_piece_id != first.moving_piece_id
        or third.actor != "initiator"
        or third.captured_piece_id != second.moving_piece_id
    ):
        return None
    return (
        "exchange_sequence",
        _causal_step(
            first,
            role="setup",
            branch="best",
            fact_kind="initiates_exchange",
            **_captured_target(first),
        ),
        _causal_step(
            second,
            role="constraint",
            branch="best",
            fact_kind="opponent_recaptures",
            **_captured_target(second),
        ),
        _causal_step(
            third,
            role="payoff",
            branch="best",
            fact_kind="initiator_recaptures",
            **_captured_target(third),
        ),
    )


def _remove_future_attacker_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep]]:
    best_events = evidence.best_trace.events
    if not best_events or best_events[0].captured_piece_id is None:
        return None
    setup_event = best_events[0]
    future_attacker_id = setup_event.captured_piece_id
    best_opponent_losses = {
        event.captured_piece_id
        for event in best_events
        if event.actor == "opponent" and event.captured_piece_id
    }
    candidates = []
    for contrast_event in evidence.played_trace.events:
        if (
            contrast_event.actor != "opponent"
            or contrast_event.moving_piece_id != future_attacker_id
            or contrast_event.captured_piece_id is None
            or contrast_event.captured_piece_id in best_opponent_losses
        ):
            continue
        candidates.append((
            contrast_event.captured_value_cp,
            -contrast_event.ply,
            contrast_event,
        ))
    if not candidates:
        return None
    _, _, contrast_event = max(
        candidates, key=lambda item: item[:2]
    )
    return (
        "remove_future_attacker",
        _causal_step(
            setup_event,
            role="setup",
            branch="best",
            fact_kind="captures_future_attacker",
            **_captured_target(setup_event),
        ),
        _causal_step(
            contrast_event,
            role="constraint",
            branch="played",
            fact_kind="same_piece_attacks_in_played_branch",
            **_captured_target(contrast_event),
        ),
        _causal_step(
            contrast_event,
            role="payoff",
            branch="played",
            fact_kind="piece_loss_absent_from_best_branch",
            **_captured_target(contrast_event),
        ),
    )


def _immediate_free_capture_chain(
    evidence: VerifiedBranchEvidence,
    supporting_quality_ids: Tuple[str, ...],
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep]]:
    if "tactic:free_piece_exact" not in supporting_quality_ids:
        return None
    event = evidence.best_trace.events[0]
    if event.captured_piece_id is None:
        return None
    if _line_piece_material_yield_cp(
        evidence.best_trace.events,
        moving_piece_id=event.moving_piece_id,
        payoff_event=event,
    ) <= 0:
        return None
    if any(
        played_event.actor == "initiator"
        and played_event.captured_piece_id == event.captured_piece_id
        for played_event in evidence.played_trace.events
    ):
        return None
    target = _captured_target(event)
    return (
        "immediate_free_capture",
        _causal_step(
            event,
            role="setup",
            branch="best",
            fact_kind="loose_target_is_capturable",
            **target,
        ),
        _causal_step(
            event,
            role="constraint",
            branch="best",
            fact_kind="no_legal_immediate_recapture",
            **target,
        ),
        _causal_step(
            event,
            role="payoff",
            branch="best",
            fact_kind="captures_loose_target",
            **target,
        ),
    )


def build_target_line_opportunity_proof(
    *,
    fen_before: str,
    played_san: str,
    best_move_san: str,
    pv_after_played: Tuple[Any, ...] | List[Any],
    pv_after_best: Tuple[Any, ...] | List[Any],
    cp_loss: Any,
    _branch_evidence: Optional[VerifiedBranchEvidence] = None,
) -> Optional[VerifiedTargetLineOpportunity]:
    """Build one shadow target/line chain without authoring a motif claim."""
    evidence = _branch_evidence or build_verified_branch_evidence(
        fen_before=fen_before,
        played_san=played_san,
        best_move_san=best_move_san,
        pv_after_played=pv_after_played,
        pv_after_best=pv_after_best,
    )
    if (
        evidence is None
        or evidence.difference.net_material_edge_cp <= 0
    ):
        return None
    board = chess.Board(fen_before)
    played = board.parse_san(played_san)
    best = board.parse_san(best_move_san)
    quality_ids, concept_ids = _supporting_target_line_proofs(
        board=board,
        played_uci=played.uci(),
        best_uci=best.uci(),
        pv_after_best=pv_after_best,
        cp_loss=cp_loss,
    )
    chain = next(
        (
            candidate
            for candidate in (
                _persistent_piece_attack_chain(evidence),
                _exchange_sequence_chain(evidence),
                _remove_future_attacker_chain(evidence),
                _immediate_free_capture_chain(evidence, quality_ids),
            )
            if (
                candidate is not None
                and candidate[3].target_value_cp is not None
                and candidate[3].target_value_cp
                >= TARGET_LINE_MIN_PAYOFF_CP
            )
        ),
        None,
    )
    if chain is None:
        return None
    mechanism, setup, constraint, payoff = chain
    # Local import avoids the existing module cycle: the stored-line verifier
    # reads this module's canonical piece-value table.
    from services.stored_line_verifier import settled_material_gain_cp

    settled_gain = settled_material_gain_cp(evidence.best_trace)
    if settled_gain is None or settled_gain < TARGET_LINE_MIN_PAYOFF_CP:
        return None
    return VerifiedTargetLineOpportunity(
        mechanism=mechanism,
        setup=setup,
        constraint=constraint,
        payoff=payoff,
        branch_evidence=evidence,
        settled_material_gain_cp=settled_gain,
        supporting_quality_ids=quality_ids,
        supporting_concept_ids=concept_ids,
    )


def _profitable_exchange_tempo_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, int]]:
    events = evidence.best_trace.events
    if len(events) < 2:
        return None
    first, second = events[:2]
    if (
        first.actor != "initiator"
        or first.captured_piece_id is None
        or second.actor != "opponent"
        or second.captured_piece_id != first.moving_piece_id
    ):
        return None
    material_payoff_cp = (
        first.captured_value_cp - second.captured_value_cp
    )
    if material_payoff_cp <= 0 or any(
        event.actor == "initiator"
        and event.captured_piece_id == first.captured_piece_id
        for event in evidence.played_trace.events
    ):
        return None
    return (
        "profitable_exchange_before_retreat",
        _causal_step(
            first,
            role="setup",
            branch="best",
            fact_kind="captures_higher_value_target_first",
            **_captured_target(first),
        ),
        _causal_step(
            second,
            role="constraint",
            branch="best",
            fact_kind="opponent_recaptures",
            **_captured_target(second),
        ),
        _causal_step(
            first,
            role="payoff",
            branch="best",
            fact_kind="exchange_remains_materially_profitable",
            **_captured_target(first),
        ),
        material_payoff_cp,
    )


def _check_displaces_recapturer_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, int]]:
    played = evidence.played_trace.events
    best = evidence.best_trace.events
    if len(played) < 2 or len(best) < 3:
        return None
    played_capture, played_recapture = played[:2]
    setup, king_move, payoff = best[:3]
    if (
        played_capture.actor != "initiator"
        or played_capture.captured_piece_id is None
        or played_recapture.actor != "opponent"
        or played_recapture.moving_piece != "king"
        or played_recapture.captured_piece_id
        != played_capture.moving_piece_id
        or not setup.gave_check
        or king_move.actor != "opponent"
        or king_move.moving_piece_id != played_recapture.moving_piece_id
        or payoff.actor != "initiator"
        or payoff.moving_piece_id != played_capture.moving_piece_id
        or payoff.captured_piece_id != played_capture.captured_piece_id
    ):
        return None
    material_payoff_cp = _line_piece_material_yield_cp(
        best,
        moving_piece_id=payoff.moving_piece_id,
        payoff_event=payoff,
    )
    if material_payoff_cp <= 0:
        return None
    return (
        "check_displaces_recapturer",
        _causal_step(
            setup,
            role="setup",
            branch="best",
            fact_kind="inserts_check_before_capture",
            **(
                _captured_target(setup)
                if setup.captured_piece_id is not None
                else _moved_piece_target(setup)
            ),
        ),
        _causal_step(
            king_move,
            role="constraint",
            branch="best",
            fact_kind="recapturing_king_is_displaced",
            **_moved_piece_target(king_move),
        ),
        _causal_step(
            payoff,
            role="payoff",
            branch="best",
            fact_kind="same_target_captured_without_king_recapture",
            **_captured_target(payoff),
        ),
        material_payoff_cp,
    )


def _forced_exchange_then_escape_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, int]]:
    best = evidence.best_trace.events
    played = evidence.played_trace.events
    if len(best) < 3:
        return None
    setup, recapture = best[:2]
    if (
        not setup.gave_check
        or setup.captured_piece_id is None
        or setup.legal_reply_count != 1
        or recapture.actor != "opponent"
        or recapture.captured_piece_id != setup.moving_piece_id
    ):
        return None
    played_losses = [
        event
        for event in played
        if event.actor == "opponent" and event.captured_piece_id
    ]
    for loss in sorted(
        played_losses, key=lambda event: (-event.captured_value_cp, event.ply)
    ):
        escape = next(
            (
                event
                for event in best[2:]
                if (
                    event.actor == "initiator"
                    and event.moving_piece_id == loss.captured_piece_id
                    and event.captured_piece_id is None
                )
            ),
            None,
        )
        if (
            escape is None
            or not _piece_survives_stored_horizon(
                best,
                piece_id=loss.captured_piece_id,
            )
        ):
            continue
        return (
            "forced_exchange_then_escape",
            _causal_step(
                setup,
                role="setup",
                branch="best",
                fact_kind="forces_exchange_with_check",
                **_captured_target(setup),
            ),
            _causal_step(
                recapture,
                role="constraint",
                branch="best",
                fact_kind="sole_reply_completes_exchange",
                **_captured_target(recapture),
            ),
            _causal_step(
                escape,
                role="payoff",
                branch="best",
                fact_kind="endangered_piece_escapes_after_exchange",
                **_moved_piece_target(escape),
            ),
            loss.captured_value_cp,
        )
    return None


def _forcing_target_displacement_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, int]]:
    best = evidence.best_trace.events
    if len(best) < 3:
        return None
    setup, displaced, payoff = best[:3]
    if (
        not setup.gave_check
        or setup.legal_reply_count != 1
        or displaced.actor != "opponent"
        or payoff.actor != "initiator"
        or payoff.moving_piece_id != setup.moving_piece_id
        or payoff.captured_piece_id != displaced.moving_piece_id
        or payoff.destination not in (
            _state_after_for_piece(setup, setup.moving_piece_id).attack_squares
            if _state_after_for_piece(setup, setup.moving_piece_id)
            is not None
            else ()
        )
    ):
        return None
    material_payoff_cp = _line_piece_material_yield_cp(
        best,
        moving_piece_id=setup.moving_piece_id,
        payoff_event=payoff,
    )
    if material_payoff_cp <= 0:
        return None
    return (
        "forcing_target_displacement",
        _causal_step(
            setup,
            role="setup",
            branch="best",
            fact_kind="check_controls_forced_reply_square",
            **_captured_target(payoff),
        ),
        _causal_step(
            displaced,
            role="constraint",
            branch="best",
            fact_kind="sole_reply_moves_target_into_control",
            **_moved_piece_target(displaced),
        ),
        _causal_step(
            payoff,
            role="payoff",
            branch="best",
            fact_kind="forcing_piece_captures_displaced_target",
            **_captured_target(payoff),
        ),
        material_payoff_cp,
    )


def _check_saves_future_target_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, int]]:
    best = evidence.best_trace.events
    if not best or not best[0].gave_check:
        return None
    setup = best[0]
    played_loss = next(
        (
            event
            for event in evidence.played_trace.events
            if (
                event.actor == "opponent"
                and event.captured_piece_id == setup.moving_piece_id
            )
        ),
        None,
    )
    if (
        played_loss is None
        or not _piece_survives_stored_horizon(
            best,
            piece_id=setup.moving_piece_id,
        )
    ):
        return None
    return (
        "check_saves_future_target",
        _causal_step(
            setup,
            role="setup",
            branch="best",
            fact_kind="moves_endangered_piece_with_check",
            **_moved_piece_target(setup),
        ),
        _causal_step(
            played_loss,
            role="constraint",
            branch="played",
            fact_kind="same_piece_is_captured_without_tempo",
            **_captured_target(played_loss),
        ),
        _causal_step(
            setup,
            role="payoff",
            branch="best",
            fact_kind="piece_survives_by_moving_with_tempo",
            **_moved_piece_target(setup),
        ),
        played_loss.captured_value_cp,
    )


def _capture_order_compound_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, int]]:
    best = evidence.best_trace.events
    played = evidence.played_trace.events
    if not best or best[0].captured_piece_id is None:
        return None
    moving_piece_id = best[0].moving_piece_id
    best_captures = [
        event
        for event in best
        if (
            event.actor == "initiator"
            and event.moving_piece_id == moving_piece_id
            and event.captured_piece_id is not None
        )
    ]
    if len(best_captures) < 2:
        return None
    played_capture = next(
        (
            event
            for event in played
            if (
                event.actor == "initiator"
                and event.moving_piece_id == moving_piece_id
                and event.captured_piece_id is not None
            )
        ),
        None,
    )
    played_loss = next(
        (
            event
            for event in played
            if event.captured_piece_id == moving_piece_id
        ),
        None,
    )
    if played_capture is None or played_loss is None:
        return None
    best_payoff = _line_piece_material_yield_cp(
        best,
        moving_piece_id=moving_piece_id,
        payoff_event=best_captures[-1],
    )
    played_payoff = _line_piece_material_yield_cp(
        played,
        moving_piece_id=moving_piece_id,
        payoff_event=played_capture,
    )
    material_payoff_cp = best_payoff - played_payoff
    if material_payoff_cp <= 0:
        return None
    return (
        "capture_order_compound_payoff",
        _causal_step(
            best[0],
            role="setup",
            branch="best",
            fact_kind="starts_capture_route_with_correct_target",
            **_captured_target(best[0]),
        ),
        _causal_step(
            played_loss,
            role="constraint",
            branch="played",
            fact_kind="same_piece_is_lost_in_played_order",
            **_captured_target(played_loss),
        ),
        _causal_step(
            best_captures[-1],
            role="payoff",
            branch="best",
            fact_kind="same_piece_completes_compound_capture_route",
            **_captured_target(best_captures[-1]),
        ),
        material_payoff_cp,
    )


def build_forcing_tempo_opportunity_proof(
    *,
    fen_before: str,
    played_san: str,
    best_move_san: str,
    pv_after_played: Tuple[Any, ...] | List[Any],
    pv_after_best: Tuple[Any, ...] | List[Any],
    cp_loss: Any,
    _branch_evidence: Optional[VerifiedBranchEvidence] = None,
    _prior_owner_checked: bool = False,
) -> Optional[VerifiedForcingTempoOpportunity]:
    """Prove a forcing move-order payoff from both complete stored lines."""
    if not _prior_owner_checked and build_target_line_opportunity_proof(
        fen_before=fen_before,
        played_san=played_san,
        best_move_san=best_move_san,
        pv_after_played=pv_after_played,
        pv_after_best=pv_after_best,
        cp_loss=cp_loss,
        _branch_evidence=_branch_evidence,
    ) is not None:
        return None
    evidence = _branch_evidence or build_verified_branch_evidence(
        fen_before=fen_before,
        played_san=played_san,
        best_move_san=best_move_san,
        pv_after_played=pv_after_played,
        pv_after_best=pv_after_best,
    )
    if (
        evidence is None
        or evidence.difference.net_material_edge_cp <= 0
    ):
        return None
    chain = (
        _profitable_exchange_tempo_chain(evidence)
        or _check_displaces_recapturer_chain(evidence)
        or _forced_exchange_then_escape_chain(evidence)
        or _forcing_target_displacement_chain(evidence)
        or _check_saves_future_target_chain(evidence)
        or _capture_order_compound_chain(evidence)
    )
    if chain is None:
        return None
    mechanism, setup, constraint, payoff, material_payoff_cp = chain
    return VerifiedForcingTempoOpportunity(
        mechanism=mechanism,
        setup=setup,
        constraint=constraint,
        payoff=payoff,
        material_payoff_cp=material_payoff_cp,
        branch_evidence=evidence,
    )


def _king_route_reaches_pawn_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, str, int, Optional[str]]]:
    board = chess.Board(evidence.best_trace.initial_fen)
    if any(
        piece.piece_type not in {chess.KING, chess.PAWN}
        for piece in board.piece_map().values()
    ):
        return None
    best = evidence.best_trace.events
    played = evidence.played_trace.events
    if not best or best[0].moving_piece != "king":
        return None
    king_id = best[0].moving_piece_id
    payoff = next(
        (
            event
            for event in best[1:]
            if (
                event.actor == "initiator"
                and event.moving_piece_id == king_id
                and event.captured_piece == "pawn"
            )
        ),
        None,
    )
    if payoff is None or any(
        event.actor == "initiator"
        and event.captured_piece_id == payoff.captured_piece_id
        for event in played
    ):
        return None
    route_step = next(
        (
            event
            for event in reversed(best[1 : payoff.ply - 1])
            if (
                event.actor == "initiator"
                and event.moving_piece_id == king_id
            )
        ),
        None,
    )
    if route_step is None:
        return None
    material_yield = _line_piece_material_yield_cp(
        best,
        moving_piece_id=king_id,
        payoff_event=payoff,
    )
    if material_yield <= 0:
        return None
    return (
        "king_route_reaches_pawn",
        _causal_step(
            best[0],
            role="setup",
            branch="best",
            fact_kind="king_starts_capture_route",
            **_moved_piece_target(best[0]),
        ),
        _causal_step(
            route_step,
            role="constraint",
            branch="best",
            fact_kind="same_king_continues_route",
            **_moved_piece_target(route_step),
        ),
        _causal_step(
            payoff,
            role="payoff",
            branch="best",
            fact_kind="same_king_reaches_pawn",
            **_captured_target(payoff),
        ),
        "pawn_capture",
        payoff.captured_value_cp,
        None,
    )


def _immediate_pawn_push_promotes_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, str, int, Optional[str]]]:
    best = evidence.best_trace.events
    played = evidence.played_trace.events
    if (
        not best
        or best[0].moving_piece != "pawn"
        or best[0].captured_piece_id is not None
        or best[0].promotion_piece is not None
    ):
        return None
    pawn_id = best[0].moving_piece_id
    promotion = next(
        (
            event
            for event in best[1:]
            if (
                event.actor == "initiator"
                and event.moving_piece_id == pawn_id
                and event.promotion_piece is not None
            )
        ),
        None,
    )
    played_push = next(
        (
            event
            for event in played
            if (
                event.actor == "initiator"
                and event.moving_piece_id == pawn_id
                and event.destination == best[0].destination
            )
        ),
        None,
    )
    if (
        promotion is None
        or played_push is None
        or played_push.ply <= best[0].ply
        or any(
            event.moving_piece_id == pawn_id
            and event.promotion_piece is not None
            for event in played
        )
        or not _piece_survives_stored_horizon(best, piece_id=pawn_id)
    ):
        return None
    promoted_type = chess.PIECE_NAMES.index(promotion.promotion_piece)
    promotion_gain = (
        PIECE_VALUE_CP[promoted_type] - PIECE_VALUE_CP[chess.PAWN]
    )
    if promotion_gain <= 0:
        return None
    return (
        "immediate_pawn_push_promotes",
        _causal_step(
            best[0],
            role="setup",
            branch="best",
            fact_kind="pushes_passed_pawn_immediately",
            **_moved_piece_target(best[0]),
        ),
        _causal_step(
            played_push,
            role="constraint",
            branch="played",
            fact_kind="same_pawn_push_arrives_later",
            **_moved_piece_target(played_push),
        ),
        _causal_step(
            promotion,
            role="payoff",
            branch="best",
            fact_kind="same_pawn_promotes_in_stored_line",
            **_moved_piece_target(promotion),
        ),
        "promotion",
        promotion_gain,
        promotion.promotion_piece,
    )


def _king_move_preserves_rook_exchange_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, str, int, Optional[str]]]:
    best = evidence.best_trace.events
    played = evidence.played_trace.events
    if (
        not best
        or not played
        or best[0].moving_piece != "king"
        or played[0].moving_piece != "rook"
    ):
        return None
    rook_id = played[0].moving_piece_id
    payoff = next(
        (
            event
            for event in best[1:]
            if (
                event.actor == "initiator"
                and event.moving_piece_id == rook_id
                and event.captured_piece == "rook"
            )
        ),
        None,
    )
    if payoff is None or payoff.ply < 2:
        return None
    checking_rook = best[payoff.ply - 2]
    if (
        not checking_rook.gave_check
        or payoff.captured_piece_id != checking_rook.moving_piece_id
        or any(
            event.moving_piece_id == rook_id
            for event in best[: payoff.ply - 1]
        )
        or any(
            event.actor == "initiator"
            and event.captured_piece_id == checking_rook.moving_piece_id
            for event in played
        )
    ):
        return None
    return (
        "king_move_preserves_rook_exchange",
        _causal_step(
            best[0],
            role="setup",
            branch="best",
            fact_kind="king_moves_without_displacing_rook",
            **_moved_piece_target(best[0]),
        ),
        _causal_step(
            checking_rook,
            role="constraint",
            branch="best",
            fact_kind="opponent_rook_gives_check_on_capture_line",
            **_moved_piece_target(checking_rook),
        ),
        _causal_step(
            payoff,
            role="payoff",
            branch="best",
            fact_kind="preserved_rook_exchanges_checking_rook",
            **_captured_target(payoff),
        ),
        "checking_rook_exchange",
        payoff.captured_value_cp,
        None,
    )


def _alternate_rook_preserves_promotion_capture_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[Tuple[str, VerifiedCausalStep, VerifiedCausalStep, VerifiedCausalStep, str, int, Optional[str]]]:
    best = evidence.best_trace.events
    played = evidence.played_trace.events
    if (
        not best
        or not played
        or best[0].moving_piece != "rook"
        or played[0].moving_piece != "rook"
        or best[0].moving_piece_id == played[0].moving_piece_id
        or best[0].captured_piece_id is None
        or best[0].captured_piece_id != played[0].captured_piece_id
    ):
        return None
    best_promotion = next(
        (event for event in best if event.promotion_piece is not None),
        None,
    )
    played_promotion = next(
        (event for event in played if event.promotion_piece is not None),
        None,
    )
    if (
        best_promotion is None
        or played_promotion is None
        or best_promotion.moving_piece_id
        != played_promotion.moving_piece_id
        or best_promotion.destination != played_promotion.destination
        or best_promotion.promotion_piece != played_promotion.promotion_piece
    ):
        return None
    preserved_rook_id = played[0].moving_piece_id
    payoff = next(
        (
            event
            for event in best
            if (
                event.actor == "initiator"
                and event.moving_piece_id == preserved_rook_id
                and event.captured_piece_id == best_promotion.moving_piece_id
            )
        ),
        None,
    )
    if (
        payoff is None
        or not _piece_survives_stored_horizon(
            played,
            piece_id=played_promotion.moving_piece_id,
        )
        or any(
            event.actor == "initiator"
            and event.captured_piece_id == played_promotion.moving_piece_id
            for event in played
        )
        or _line_piece_material_yield_cp(
            best,
            moving_piece_id=preserved_rook_id,
            payoff_event=payoff,
        ) <= 0
    ):
        return None
    return (
        "alternate_rook_preserves_promotion_capture",
        _causal_step(
            best[0],
            role="setup",
            branch="best",
            fact_kind="other_rook_captures_blocker",
            **_captured_target(best[0]),
        ),
        _causal_step(
            best_promotion,
            role="constraint",
            branch="best",
            fact_kind="opponent_pawn_promotes_on_first_rank",
            **_moved_piece_target(best_promotion),
        ),
        _causal_step(
            payoff,
            role="payoff",
            branch="best",
            fact_kind="preserved_rook_captures_promoted_piece",
            **_captured_target(payoff),
        ),
        "promoted_piece_capture",
        payoff.captured_value_cp,
        None,
    )


def build_endgame_geometry_opportunity_proof(
    *,
    fen_before: str,
    played_san: str,
    best_move_san: str,
    pv_after_played: Tuple[Any, ...] | List[Any],
    pv_after_best: Tuple[Any, ...] | List[Any],
    cp_loss: Any,
    _branch_evidence: Optional[VerifiedBranchEvidence] = None,
    _prior_owner_checked: bool = False,
) -> Optional[VerifiedEndgameGeometryOpportunity]:
    """Prove one endgame resource without asserting an unproved result."""
    common = {
        "fen_before": fen_before,
        "played_san": played_san,
        "best_move_san": best_move_san,
        "pv_after_played": pv_after_played,
        "pv_after_best": pv_after_best,
        "cp_loss": cp_loss,
    }
    if not _prior_owner_checked and (
        build_target_line_opportunity_proof(**common) is not None
        or build_forcing_tempo_opportunity_proof(**common) is not None
    ):
        return None
    evidence = _branch_evidence or build_verified_branch_evidence(
        fen_before=fen_before,
        played_san=played_san,
        best_move_san=best_move_san,
        pv_after_played=pv_after_played,
        pv_after_best=pv_after_best,
    )
    if (
        evidence is None
        or evidence.difference.net_material_edge_cp <= 0
        or _detect_phase(chess.Board(fen_before), chess.Board(fen_before).fullmove_number)
        != "endgame"
    ):
        return None
    chain = (
        _king_route_reaches_pawn_chain(evidence)
        or _immediate_pawn_push_promotes_chain(evidence)
        or _king_move_preserves_rook_exchange_chain(evidence)
        or _alternate_rook_preserves_promotion_capture_chain(evidence)
    )
    if chain is None:
        return None
    (
        mechanism,
        setup,
        constraint,
        payoff,
        payoff_kind,
        payoff_value_cp,
        promotion_piece,
    ) = chain
    return VerifiedEndgameGeometryOpportunity(
        mechanism=mechanism,
        setup=setup,
        constraint=constraint,
        payoff=payoff,
        payoff_kind=payoff_kind,
        payoff_value_cp=payoff_value_cp,
        promotion_piece=promotion_piece,
        branch_evidence=evidence,
    )


def _line_net_material_after_horizon_exchange_cp(
    trace: Any,
    *,
    payoff_event: Any,
) -> int:
    """Resolve any immediate legal exchange after the stored payoff line."""
    events = trace.events
    if not events or payoff_event not in events:
        return 0
    if any(
        event.ply > payoff_event.ply
        and event.captured_piece_id == payoff_event.moving_piece_id
        for event in events
    ):
        return trace.net_material_gain_cp
    last_piece_move = next(
        (
            event
            for event in reversed(events)
            if event.moving_piece_id == payoff_event.moving_piece_id
        ),
        None,
    )
    if last_piece_move is None:
        return 0
    board = chess.Board(events[-1].fen_after)
    square = chess.parse_square(last_piece_move.destination)
    piece = board.piece_at(square)
    if piece is None or piece.color == board.turn:
        return trace.net_material_gain_cp
    return trace.net_material_gain_cp - legal_exchange_gain(
        board,
        square,
        board.turn,
    )


def _transformation_step(
    event: Any,
    *,
    fact_kind: str,
) -> VerifiedCausalStep:
    target = (
        _captured_target(event)
        if event.captured_piece_id is not None
        else _moved_piece_target(event)
    )
    return _causal_step(
        event,
        role="constraint",
        branch="best",
        fact_kind=fact_kind,
        **target,
    )


def _intermediate_exchange_preserves_rook_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[
    Tuple[
        str,
        VerifiedCausalStep,
        Tuple[VerifiedCausalStep, ...],
        VerifiedCausalStep,
        int,
    ]
]:
    best = evidence.best_trace.events
    played = evidence.played_trace.events
    if len(best) < 5 or len(played) < 2:
        return None
    setup, recapture = best[:2]
    if (
        setup.actor != "initiator"
        or setup.captured_piece_id is None
        or recapture.actor != "opponent"
        or recapture.captured_piece_id != setup.moving_piece_id
    ):
        return None
    played_rook_loss = next(
        (
            event
            for event in played
            if (
                event.actor == "opponent"
                and event.captured_piece == "rook"
                and event.captured_piece_id is not None
            )
        ),
        None,
    )
    if played_rook_loss is None:
        return None
    rook_escape = next(
        (
            event
            for event in best[2:]
            if (
                event.actor == "initiator"
                and event.moving_piece_id == played_rook_loss.captured_piece_id
                and event.captured_piece_id is None
            )
        ),
        None,
    )
    payoff = next(
        (
            event
            for event in best[2:]
            if (
                event.actor == "initiator"
                and event.ply > (rook_escape.ply if rook_escape else 0)
                and event.captured_piece_id == played_rook_loss.moving_piece_id
            )
        ),
        None,
    )
    if rook_escape is None or payoff is None:
        return None
    between = tuple(event for event in best[1 : payoff.ply - 1])
    if rook_escape not in between:
        return None
    line_gain = _line_net_material_after_horizon_exchange_cp(
        evidence.best_trace,
        payoff_event=payoff,
    )
    if line_gain <= 0:
        return None
    step_kinds = {
        recapture.ply: "opponent_accepts_intermediate_exchange",
        rook_escape.ply: "same_threatened_rook_leaves_capture_line",
    }
    return (
        "intermediate_exchange_preserves_rook",
        _causal_step(
            setup,
            role="setup",
            branch="best",
            fact_kind="starts_intermediate_exchange_before_rook_escape",
            **_captured_target(setup),
        ),
        tuple(
            _transformation_step(
                event,
                fact_kind=step_kinds.get(
                    event.ply,
                    "opponent_uses_intervening_move_before_payoff",
                ),
            )
            for event in between
        ),
        _causal_step(
            payoff,
            role="payoff",
            branch="best",
            fact_kind="captures_exact_rook_attacker_after_escape",
            **_captured_target(payoff),
        ),
        line_gain,
    )


def _forced_king_capture_then_queen_capture_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[
    Tuple[
        str,
        VerifiedCausalStep,
        Tuple[VerifiedCausalStep, ...],
        VerifiedCausalStep,
        int,
    ]
]:
    best = evidence.best_trace.events
    if len(best) < 5:
        return None
    setup, king_capture, queen_check, queen_move, payoff = best[:5]
    if (
        setup.actor != "initiator"
        or setup.moving_piece != "rook"
        or not setup.gave_check
        or setup.legal_reply_count != 1
        or king_capture.actor != "opponent"
        or king_capture.moving_piece != "king"
        or king_capture.captured_piece_id != setup.moving_piece_id
        or queen_check.actor != "initiator"
        or queen_check.moving_piece != "queen"
        or not queen_check.gave_check
        or queen_move.actor != "opponent"
        or queen_move.moving_piece != "queen"
        or payoff.actor != "initiator"
        or payoff.moving_piece_id != queen_check.moving_piece_id
        or payoff.captured_piece_id != queen_move.moving_piece_id
    ):
        return None
    if any(
        event.actor == "initiator"
        and event.captured_piece_id == payoff.captured_piece_id
        for event in evidence.played_trace.events
    ):
        return None
    line_gain = _line_net_material_after_horizon_exchange_cp(
        evidence.best_trace,
        payoff_event=payoff,
    )
    if line_gain <= 0:
        return None
    return (
        "forced_king_capture_then_queen_capture",
        _causal_step(
            setup,
            role="setup",
            branch="best",
            fact_kind="offers_rook_with_only_one_legal_reply",
            **_moved_piece_target(setup),
        ),
        (
            _transformation_step(
                king_capture,
                fact_kind="king_is_forced_to_capture_offered_rook",
            ),
            _transformation_step(
                queen_check,
                fact_kind="queen_check_uses_displaced_king",
            ),
            _transformation_step(
                queen_move,
                fact_kind="opponent_queen_interposes_on_capture_square",
            ),
        ),
        _causal_step(
            payoff,
            role="payoff",
            branch="best",
            fact_kind="same_queen_captures_interposing_queen",
            **_captured_target(payoff),
        ),
        line_gain,
    )


def _sacrifice_opens_rook_capture_route_chain(
    evidence: VerifiedBranchEvidence,
) -> Optional[
    Tuple[
        str,
        VerifiedCausalStep,
        Tuple[VerifiedCausalStep, ...],
        VerifiedCausalStep,
        int,
    ]
]:
    best = evidence.best_trace.events
    if len(best) < 5:
        return None
    setup, recapture, rook_capture = best[:3]
    if (
        setup.actor != "initiator"
        or setup.moving_piece in {"pawn", "rook", "queen", "king"}
        or setup.captured_piece != "pawn"
        or recapture.actor != "opponent"
        or recapture.moving_piece != "pawn"
        or recapture.captured_piece_id != setup.moving_piece_id
        or rook_capture.actor != "initiator"
        or rook_capture.moving_piece != "rook"
        or rook_capture.captured_piece_id != recapture.moving_piece_id
        or not rook_capture.gave_check
    ):
        return None
    opened_route = any(
        change.kind == "opened"
        and change.actor == "initiator"
        and change.piece == "rook"
        and change.slider_square == rook_capture.origin
        and rook_capture.destination in change.changed_squares
        for change in recapture.line_geometry_changes
    )
    if not opened_route:
        return None
    payoff = next(
        (
            event
            for event in best[3:]
            if (
                event.actor == "initiator"
                and event.moving_piece_id == rook_capture.moving_piece_id
                and event.captured_piece
                in {"knight", "bishop", "rook", "queen"}
            )
        ),
        None,
    )
    if payoff is None or any(
        event.actor == "initiator"
        and event.captured_piece_id == payoff.captured_piece_id
        for event in evidence.played_trace.events
    ):
        return None
    between = tuple(event for event in best[1 : payoff.ply - 1])
    if recapture not in between or rook_capture not in between:
        return None
    line_gain = _line_net_material_after_horizon_exchange_cp(
        evidence.best_trace,
        payoff_event=payoff,
    )
    if line_gain <= 0:
        return None
    step_kinds = {
        recapture.ply: "pawn_recapture_opens_exact_rook_route",
        rook_capture.ply: "same_rook_enters_opened_route_with_check",
    }
    return (
        "sacrifice_opens_rook_capture_route",
        _causal_step(
            setup,
            role="setup",
            branch="best",
            fact_kind="sacrifices_minor_piece_for_pawn_recapture",
            **_captured_target(setup),
        ),
        tuple(
            _transformation_step(
                event,
                fact_kind=step_kinds.get(
                    event.ply,
                    "opponent_blocks_first_rook_check",
                ),
            )
            for event in between
        ),
        _causal_step(
            payoff,
            role="payoff",
            branch="best",
            fact_kind="same_rook_captures_piece_after_route_opens",
            **_captured_target(payoff),
        ),
        line_gain,
    )


def build_board_transformation_opportunity_proof(
    *,
    fen_before: str,
    played_san: str,
    best_move_san: str,
    pv_after_played: Tuple[Any, ...] | List[Any],
    pv_after_best: Tuple[Any, ...] | List[Any],
    cp_loss: Any,
    _branch_evidence: Optional[VerifiedBranchEvidence] = None,
    _prior_owner_checked: bool = False,
) -> Optional[VerifiedBoardTransformationOpportunity]:
    """Prove a multi-step board change and its legal material payoff."""
    common = {
        "fen_before": fen_before,
        "played_san": played_san,
        "best_move_san": best_move_san,
        "pv_after_played": pv_after_played,
        "pv_after_best": pv_after_best,
        "cp_loss": cp_loss,
    }
    if not _prior_owner_checked and (
        build_target_line_opportunity_proof(**common) is not None
        or build_forcing_tempo_opportunity_proof(**common) is not None
        or build_endgame_geometry_opportunity_proof(**common) is not None
    ):
        return None
    evidence = _branch_evidence or build_verified_branch_evidence(
        fen_before=fen_before,
        played_san=played_san,
        best_move_san=best_move_san,
        pv_after_played=pv_after_played,
        pv_after_best=pv_after_best,
    )
    if (
        evidence is None
        or evidence.difference.net_material_edge_cp <= 0
    ):
        return None
    chain = (
        _intermediate_exchange_preserves_rook_chain(evidence)
        or _forced_king_capture_then_queen_capture_chain(evidence)
        or _sacrifice_opens_rook_capture_route_chain(evidence)
    )
    if chain is None:
        return None
    mechanism, setup, transformation_steps, payoff, line_gain = chain
    return VerifiedBoardTransformationOpportunity(
        mechanism=mechanism,
        setup=setup,
        transformation_steps=transformation_steps,
        payoff=payoff,
        line_net_material_gain_cp=line_gain,
        branch_evidence=evidence,
    )


def build_verified_hidden_opportunity(
    *,
    fen_before: str,
    played_san: str,
    best_move_san: str,
    pv_after_played: Tuple[Any, ...] | List[Any],
    pv_after_best: Tuple[Any, ...] | List[Any],
    cp_loss: Any,
) -> Optional[
    VerifiedTargetLineOpportunity
    | VerifiedForcingTempoOpportunity
    | VerifiedEndgameGeometryOpportunity
    | VerifiedBoardTransformationOpportunity
]:
    """Return the single canonical exact owner for a hidden opportunity.

    The order is the locked Phase 3A proof-family order. Lower-priority
    builders already reject positions owned by an earlier family; keeping the
    composition here prevents packet builders, Game Review, and future
    analysis jobs from recreating that ownership policy independently.

    This function establishes chess evidence only. It does not authorize a
    player-facing surface, rank the moment, or render coaching language.
    """
    evidence = build_verified_branch_evidence(
        fen_before=fen_before,
        played_san=played_san,
        best_move_san=best_move_san,
        pv_after_played=pv_after_played,
        pv_after_best=pv_after_best,
    )
    if (
        evidence is None
        or evidence.difference.net_material_edge_cp <= 0
    ):
        return None
    arguments = {
        "fen_before": fen_before,
        "played_san": played_san,
        "best_move_san": best_move_san,
        "pv_after_played": pv_after_played,
        "pv_after_best": pv_after_best,
        "cp_loss": cp_loss,
        "_branch_evidence": evidence,
    }
    for index, builder in enumerate((
        build_target_line_opportunity_proof,
        build_forcing_tempo_opportunity_proof,
        build_endgame_geometry_opportunity_proof,
        build_board_transformation_opportunity_proof,
    )):
        call_arguments = dict(arguments)
        if index:
            call_arguments["_prior_owner_checked"] = True
        proof = builder(**call_arguments)
        if proof is not None:
            return proof
    return None


def build_verified_line_cause(
    *,
    fen_before: str,
    played_san: str,
    best_move_san: str,
    pv_after_played: Tuple[Any, ...] | List[Any],
    pv_after_best: Tuple[Any, ...] | List[Any],
    cp_loss: int,
    include_branch_evidence: bool = False,
) -> Optional[VerifiedLineCause]:
    """Build a narrow caption cause from two complete legal stored lines.

    No engine is run and no motif is inferred. The returned lesson is limited
    to terminal mate, a full capture/recapture ledger, or a material payoff
    that occurs inside the already-stored best continuation.
    """
    try:
        loss = int(cp_loss)
    except (TypeError, ValueError):
        return None
    if loss < VERIFIED_LINE_MIN_CP_LOSS:
        return None
    try:
        before = chess.Board(fen_before)
        played = before.parse_san(played_san)
        best = before.parse_san(best_move_san)
    except (ValueError, AssertionError):
        return None
    if played == best:
        return None

    # Local import avoids a module cycle: stored_line_verifier consumes the
    # canonical piece-value table owned by this module.
    from services.stored_line_verifier import replay_stored_line

    played_replay = replay_stored_line(before, played, pv_after_played)
    best_replay = replay_stored_line(before, best, pv_after_best)
    if (
        not played_replay.complete
        or not best_replay.complete
        or not played_replay.replayed_san
        or not best_replay.replayed_san
    ):
        return None

    initiator = before.turn
    played_captures = tuple(
        _verified_line_capture(item) for item in played_replay.captures
    )
    best_captures = tuple(
        _verified_line_capture(item) for item in best_replay.captures
    )
    opponent_reply = (
        played_replay.replayed_uci[1]
        if len(played_replay.replayed_uci) > 1
        else None
    )
    reply_san = (
        played_replay.replayed_san[1]
        if len(played_replay.replayed_san) > 1
        else None
    )
    reply_from = opponent_reply[:2] if opponent_reply else None
    reply_to = opponent_reply[2:4] if opponent_reply else None

    lesson_kind: Optional[str] = None
    mate_in: Optional[int] = None
    if (
        best_replay.checkmate
        and best_replay.checkmating_color == initiator
        and best_replay.mate_ply is not None
    ):
        lesson_kind = "missed_forced_mate"
        mate_in = (best_replay.mate_ply + 1) // 2
    elif (
        played_replay.checkmate
        and played_replay.checkmating_color == (not initiator)
        and played_replay.mate_ply is not None
    ):
        lesson_kind = "allowed_forced_mate"
        # The opponent moves on even plies in the player-initiated line.
        mate_in = max(1, played_replay.mate_ply // 2)
    else:
        capture_actors = {item.actor for item in played_captures}
        if (
            len(played_captures) >= 2
            and capture_actors == {"initiator", "opponent"}
            and played_replay.net_material_gain_cp <= -100
        ):
            lesson_kind = "exchange_sequence"
        elif (
            best_captures
            and best_replay.net_material_gain_cp >= 100
            and (
                best_replay.net_material_gain_cp
                - played_replay.net_material_gain_cp
            ) >= 100
        ):
            lesson_kind = "missed_material_opportunity"
    if lesson_kind is None:
        return None

    relationships: List[CauseRelationship] = []
    if reply_from and reply_to and lesson_kind in {
        "allowed_forced_mate",
        "exchange_sequence",
    }:
        relationships.append(CauseRelationship(reply_from, reply_to, "threat"))
    relationships.append(CauseRelationship(
        chess.square_name(best.from_square),
        chess.square_name(best.to_square),
        "safe_move",
    ))
    first_best_capture = best_captures[0] if best_captures else None
    if (
        lesson_kind == "missed_material_opportunity"
        and
        first_best_capture is not None
        and (
            first_best_capture.origin,
            first_best_capture.destination,
        ) != (
            chess.square_name(best.from_square),
            chess.square_name(best.to_square),
        )
    ):
        relationships.append(CauseRelationship(
            first_best_capture.origin,
            first_best_capture.destination,
            "opportunity",
        ))

    branch_evidence = None
    if include_branch_evidence:
        branch_evidence = build_verified_branch_evidence(
            fen_before=fen_before,
            played_san=played_san,
            best_move_san=best_move_san,
            pv_after_played=pv_after_played,
            pv_after_best=pv_after_best,
        )
        if branch_evidence is None:
            return None

    return VerifiedLineCause(
        lesson_kind=lesson_kind,
        phase=_detect_phase(before, before.fullmove_number),
        position_kind=(
            "pawn_ending"
            if not any(
                before.pieces(piece_type, color)
                for piece_type in (
                    chess.KNIGHT,
                    chess.BISHOP,
                    chess.ROOK,
                    chess.QUEEN,
                )
                for color in (chess.WHITE, chess.BLACK)
            )
            else "general"
        ),
        played_move_san=played_san,
        best_move_san=best_move_san,
        best_move_from=chess.square_name(best.from_square),
        best_move_to=chess.square_name(best.to_square),
        played_line_san=played_replay.replayed_san,
        best_line_san=best_replay.replayed_san,
        played_captures=played_captures,
        best_captures=best_captures,
        played_net_material_gain_cp=played_replay.net_material_gain_cp,
        best_net_material_gain_cp=best_replay.net_material_gain_cp,
        played_purposes=verified_move_purposes(
            fen_before=fen_before, played_san=played_san
        ),
        mate_in=mate_in,
        reply_san=reply_san,
        reply_from=reply_from,
        reply_to=reply_to,
        relationships=tuple(relationships),
        branch_evidence=branch_evidence,
        proof_version=(
            VERIFIED_LINE_CAUSAL_EVIDENCE_VERSION
            if branch_evidence is not None
            else VERIFIED_LINE_CAUSE_VERSION
        ),
    )


def _see_for_played_move(board_before: chess.Board, played_move: chess.Move) -> Optional[int]:
    """Return SEE for a capture move (the played side's perspective),
    or None if the move is not a capture."""
    if not board_before.is_capture(played_move):
        return None
    # Force the move that was actually played. The legacy SEE picked the
    # cheapest attacker instead, which could grade a different capture.
    initiator = board_before.turn
    return legal_exchange_gain(
        board_before,
        played_move.to_square,
        initiator,
        first_move=played_move,
    )


def _target_square_exchange_cp(board_after: chess.Board, target_sq: int) -> Optional[int]:
    """For NON-CAPTURE moves: after the played move, would the opponent
    capturing on `target_sq` win material? Returns SEE from the
    opponent's POV (positive = they win material by capturing).
    Returns None when there's nothing on target_sq.

    Named target_square_exchange_cp (was see_target_square_cp) to prevent
    semantic overload — there are now multiple SEE-flavoured fields and
    each one needs to say WHICH exchange it represents.
    """
    piece_on_target = board_after.piece_at(target_sq)
    if not piece_on_target:
        return None
    initiator = board_after.turn  # opponent is to move in board_after
    return legal_exchange_gain(board_after, target_sq, initiator)


def _exchange_participants(
    board: chess.Board,
    target_sq: int,
    initiating_side: chess.Color,
) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """Return (effective_attackers, effective_defenders) — the pieces
    that would actually participate in the SEE sequence in cheapest-
    first order, with pinned-against-king pieces filtered out.

    Distinct from raw `attackers_on_target` / `defenders_on_target`
    which list ALL pieces with line-of-sight regardless of legality.
    """
    eff_attackers: List[Tuple[str, str]] = []
    eff_defenders: List[Tuple[str, str]] = []

    # Walk the exchange sequence. We don't actually need the SEE result
    # here — just the order of participants.
    consumed: set = set()
    side = initiating_side

    while True:
        attackers = board.attackers(side, target_sq) & ~_square_set(consumed)
        cheapest_sq = None
        cheapest_val = 10 ** 9
        for sq in attackers:
            piece = board.piece_at(sq)
            if not piece:
                continue
            if piece.piece_type == chess.KING:
                continue  # Kings don't participate in SEE per convention
            if _is_pinned_against_target(board, sq, target_sq):
                continue
            val = PIECE_VALUE_CP.get(piece.piece_type, 0)
            if val < cheapest_val:
                cheapest_val = val
                cheapest_sq = sq
        if cheapest_sq is None:
            break

        piece = board.piece_at(cheapest_sq)
        entry = (chess.square_name(cheapest_sq), PIECE_TYPE_NAMES.get(piece.piece_type, "piece"))
        if side == initiating_side:
            eff_attackers.append(entry)
        else:
            eff_defenders.append(entry)
        consumed.add(cheapest_sq)
        side = not side

    return eff_attackers, eff_defenders


# ────────────────────────────────────────────────────────────────────
# Threats and undefended pieces
# ────────────────────────────────────────────────────────────────────

def _threats_created(
    board_before: chess.Board,
    board_after: chess.Board,
    played_move: chess.Move,
) -> List[Dict[str, Any]]:
    """Return structured evidence of every threat the played move creates.

    A threat is: own piece NOW attacks an enemy piece such that SEE on
    capturing that enemy piece is favorable for us. Evidence (NOT labels)
    per LAW 3 — renderer can render but never re-derive.

    Each threat:
      {
        "attacker_square":          str,   # piece that's now threatening
        "target_square":            str,   # enemy piece being threatened
        "target_piece_type":        str,
        "target_value_cp":          int,
        "see_cp":                   int,   # net material if we capture
        "is_immediate":             bool,  # we'd play it next without prep
        "via_moving_piece":         bool,  # the moving piece is the attacker
        "via_discovered":           bool,  # a different own piece's line opened up
      }
    """
    threats: List[Dict[str, Any]] = []
    own_color = not board_after.turn  # we just moved; board_after.turn is opp
    opp_color = board_after.turn

    # Pre-compute which enemy pieces are attacked by which of OUR pieces
    # in board_before vs board_after. The diff = new threats.
    enemy_squares = [sq for pt in range(chess.PAWN, chess.KING + 1)
                       for sq in board_after.pieces(pt, opp_color)]

    for enemy_sq in enemy_squares:
        enemy_piece = board_after.piece_at(enemy_sq)
        if not enemy_piece or enemy_piece.piece_type == chess.KING:
            continue  # checks are handled by is_check, not threats

        attackers_after = board_after.attackers(own_color, enemy_sq)
        attackers_before = board_before.attackers(own_color, enemy_sq)
        # A NEW attacker is one that's in 'after' but not in 'before'.
        # Or: the from-square was an attacker and it moved away (capture case — handled elsewhere).
        new_attackers = attackers_after - attackers_before
        if not new_attackers:
            continue

        # Pick the cheapest new attacker as the "primary threat-maker"
        cheapest_attacker_sq = None
        cheapest_val = 10 ** 9
        for atk_sq in new_attackers:
            piece = board_after.piece_at(atk_sq)
            if not piece:
                continue
            val = PIECE_VALUE_CP.get(piece.piece_type, 0)
            if val < cheapest_val:
                cheapest_val = val
                cheapest_attacker_sq = atk_sq
        if cheapest_attacker_sq is None:
            continue

        # SEE: if we initiate a capture on enemy_sq, do we win material?
        see_cp = static_exchange_eval(board_after, enemy_sq, own_color)
        if see_cp <= 0:
            continue  # not a winning threat — opponent defends adequately

        # Mutual-line / attacker-survival gate. The above SEE assumes WE
        # initiate, but it's actually opp's move next. If opp can take
        # our threatening attacker at SEE ≥ 0, the threat doesn't
        # materialise — they capture before we get to. From d7ce40cf
        # corpus: #14 Kf1 was emitting "threatens Rxe8 winning the rook"
        # while ...Rxe1+ was the immediate reply on the same cleared line.
        opp_attackers_on_attacker = board_after.attackers(opp_color, cheapest_attacker_sq)
        if opp_attackers_on_attacker:
            opp_see_on_attacker = static_exchange_eval(
                board_after, cheapest_attacker_sq, opp_color
            )
            if opp_see_on_attacker >= 0:
                continue

        attacker_piece = board_after.piece_at(cheapest_attacker_sq)
        target_value_cp = PIECE_VALUE_CP.get(enemy_piece.piece_type, 0)
        # If see_cp < target_value, the winning sequence cost us some
        # material along the way → it required at least one recapture
        # exchange. Renderer uses this to phrase confidently for free
        # captures vs. cautiously for trade-required ones.
        winning_line_requires_recapture = see_cp < target_value_cp

        threats.append({
            "attacker_square": chess.square_name(cheapest_attacker_sq),
            "attacker_piece_type": (
                PIECE_TYPE_NAMES.get(attacker_piece.piece_type, "piece")
                if attacker_piece else "piece"
            ),
            "target_square": chess.square_name(enemy_sq),
            "target_piece_type": PIECE_TYPE_NAMES.get(enemy_piece.piece_type, "piece"),
            "target_value_cp": target_value_cp,
            "see_cp": see_cp,
            "is_immediate": True,  # for now all detected threats are immediate;
                                   # multi-ply threat chains arrive in commit #4.
            "via_moving_piece": cheapest_attacker_sq == played_move.to_square,
            "via_discovered": cheapest_attacker_sq != played_move.to_square,
            "winning_line_requires_recapture": winning_line_requires_recapture,
        })

    # Sort by target value descending — highest-value threat first.
    threats.sort(key=lambda t: -t["target_value_cp"])
    return threats


def _pieces_now_undefended(
    board_before: chess.Board,
    board_after: chess.Board,
    played_move: chess.Move,
) -> List[Dict[str, Any]]:
    """Return own pieces that LOST a defender as a result of the played move.

    Evidence (NOT a label per LAW 3):
      [
        {
          "square":                 str,    # the undefended piece
          "piece_type":             str,
          "piece_color":            "white|black",
          "lost_defender_square":   str | None,  # if a specific defender disappeared
          "lost_defender_piece":    str | None,
          "now_attacked":           bool,   # is this piece under attack from opp?
          "see_if_captured_cp":     int,    # SEE from opp's POV
        },
        ...
      ]

    Computed by diffing defender counts before vs after for each own
    piece. Renderer decides how to phrase it (or whether to mention).
    """
    out: List[Dict[str, Any]] = []
    own_color = not board_after.turn
    opp_color = board_after.turn
    from_sq = played_move.from_square

    # Own pieces that existed BEFORE the move and still exist after.
    # (The moved piece itself is on a different square afterwards — skip.)
    own_squares_before = [
        sq for pt in range(chess.PAWN, chess.KING + 1)
        for sq in board_before.pieces(pt, own_color)
        if sq != from_sq
    ]

    for sq in own_squares_before:
        piece = board_after.piece_at(sq)
        if not piece or piece.color != own_color:
            # Piece was captured during the move (e.g., en passant edge case)
            continue

        defenders_before = board_before.attackers(own_color, sq)
        defenders_after = board_after.attackers(own_color, sq)
        lost = defenders_before - defenders_after

        # Did this piece lose a defender? The from_square will normally
        # appear in `lost` if the moved piece was defending sq.
        if not lost:
            continue

        # Was the lost defender the moved piece?
        lost_defender_sq = None
        lost_defender_piece = None
        if from_sq in lost:
            moved_piece = board_before.piece_at(from_sq)
            if moved_piece:
                lost_defender_sq = chess.square_name(from_sq)
                lost_defender_piece = PIECE_TYPE_NAMES.get(moved_piece.piece_type, "piece")
        else:
            # A different defender disappeared (e.g. through-line broken).
            # Pick the most valuable lost defender.
            best_lost = None
            best_val = -1
            for ldsq in lost:
                piece_lost = board_before.piece_at(ldsq)
                if piece_lost and PIECE_VALUE_CP.get(piece_lost.piece_type, 0) > best_val:
                    best_val = PIECE_VALUE_CP[piece_lost.piece_type]
                    best_lost = (ldsq, piece_lost)
            if best_lost:
                lost_defender_sq = chess.square_name(best_lost[0])
                lost_defender_piece = PIECE_TYPE_NAMES.get(best_lost[1].piece_type, "piece")

        attackers_after = board_after.attackers(opp_color, sq)
        now_attacked = bool(attackers_after)
        # Defenders of `sq` are own-color pieces that ATTACK that square
        # (in chess parlance, defending = attacking your own piece's square).
        # The piece on sq doesn't defend itself.
        remaining_defenders = board_after.attackers(own_color, sq)
        remaining_defender_count = len(remaining_defenders)
        see_if_captured = 0
        if now_attacked:
            see_if_captured = legal_exchange_gain(board_after, sq, opp_color)
        # "Hanging" is a strong renderer signal — distinct from "lost a
        # defender but still adequately defended." Defined as:
        # under attack AND the exchange loses material AND no other
        # defender remains. Renderer can branch on this without re-
        # checking geometry.
        is_now_hanging = (
            now_attacked
            and see_if_captured > 0
            and remaining_defender_count == 0
        )

        out.append({
            "square": chess.square_name(sq),
            "piece_type": PIECE_TYPE_NAMES.get(piece.piece_type, "piece"),
            "piece_value_cp": PIECE_VALUE_CP.get(piece.piece_type, 0),
            "piece_color": "white" if piece.color == chess.WHITE else "black",
            "lost_defender_square": lost_defender_sq,
            "lost_defender_piece": lost_defender_piece,
            "now_attacked": now_attacked,
            "see_if_captured_cp": see_if_captured,
            "remaining_defender_count": remaining_defender_count,
            "is_now_hanging": is_now_hanging,
        })

    # Sort: pieces that are now under losing exchange first (highest material at risk).
    out.sort(key=lambda x: -x["see_if_captured_cp"] if x["now_attacked"] else 0)
    return out


# ────────────────────────────────────────────────────────────────────
# Tactic-shape detectors
#
# Each detector emits STRUCTURED EVIDENCE — coordinates, piece types,
# values — never a label like "fork" or "pin". The renderer decides
# whether to call something a fork / double attack / pressure / battery
# based on the evidence + context.
#
# Per LAW 3 in the module docstring. Per user instruction (2026-05-11):
# "Same for pins. DO NOT emit `is_pinned: true`. Emit the geometric
# evidence of the line."
# ────────────────────────────────────────────────────────────────────

# ── Promotion policy, NOT geometry ───────────────────────────────────────────
#
# Minimum value of a WINNABLE target before ChessGuru will NAME a shape as a
# fork and use it as training material. The enemy king never counts toward it.
#
# This is deliberately NOT a gate inside the detector. A knight that checks the
# king while attacking a pawn IS a fork — saying otherwise would make the
# canonical evidence assert something chessically false, and would let the
# caption layer and the lesson layer drift into different definitions of the
# word. So: the evidence records the complete geometry, and this one shared
# predicate decides what gets promoted into named teaching.
#
# Locked against the distribution, not picked by feel (2026-08-13, 6k-move
# corpus): of 82 royal forks, 47 (57%) had a pawn as their only winnable target
# and 35 (43%) had a minor piece or better. 300 keeps the 35 meaningful ones
# across queens, knights, rooks and bishops; 500 would wrongly discard valid
# check-plus-minor forks such as Qb5+ (king + knight). Pawn-only royal forks are
# not silenced — they fall through to the existing "check, and it attacks a
# pawn" explanation. Confirmed by Mohit 2026-08-13.
FORK_MIN_NAMED_TARGET_CP = 300


def is_named_fork(shape: Dict[str, Any]) -> bool:
    """Should ChessGuru NAME this multi-target shape as a fork and teach from it?

    THE one promotion predicate. Captions, Gold-content selection and the
    Stage 8 grader all call this, so "what counts as a teachable fork" cannot
    diverge between the caption system and the lesson system.

    Chess truth (is it a fork?) lives in the evidence. Product policy (do we
    name it?) lives here. Piece-agnostic — a bishop, rook or queen fork is
    judged exactly like a knight's.

    THE RULE: at least one target we can actually WIN must be worth a minor
    piece or more. The enemy king never counts toward that — it is a forced
    target, not winnable material — so a royal fork is named on the strength of
    its other target alone.

    Applied uniformly to royal and normal shapes. The asymmetric version (floor
    on royal only) was tried first and rejected: it forced Gold-content
    selection to use a STRICTER predicate than the caption layer, which is the
    exact drift this function exists to prevent — Gold-eligible candidates
    inflated from 97 to 193 by admitting pawn+pawn forks nobody would teach.

    Measured cost of uniformity, 6,000-move corpus: **32 moves (0.5%)** lose a
    fork caption and fall back to another rule rather than to silence. (An
    earlier note said "20 / 0.3%" — that was counting pawn-only normal *shapes*,
    not moves; one move can carry several shapes. 32 moves is the user-visible
    figure and the one the evidence doc uses.) The existing principle path
    `_p_tac_fork_pattern` already applied this same >=300 bar, so this aligns
    `extract_primary_reason` with a rule the codebase already held.
    """
    winnable = [
        t for t in (shape.get("attacked_targets") or []) if not t.get("is_forced")
    ]
    return any(
        (t.get("value_cp") or 0) >= FORK_MIN_NAMED_TARGET_CP for t in winnable
    )


def named_fork_shapes(evidence: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """The subset of multi_target_attack_evidence eligible to be named/taught."""
    return [s for s in (evidence or []) if is_named_fork(s)]


def _forced_king_target(
    threats: List[Dict[str, Any]],
    board_after: chess.Board,
    played_move: Optional[chess.Move] = None,
) -> Optional[Dict[str, Any]]:
    """The royal-fork gap: one attacker giving CHECK while also attacking a
    winnable piece is a fork, but `_threats_created` can never see it.

    `_threats_created` skips the king outright ("checks are handled by is_check,
    not threats") because a king is not winnable material and every SEE on it is
    meaningless. Correct for material accounting — but it means a check-plus-piece
    fork reaches the grouper with only ONE target and is discarded.

    Measured 2026-08-13: this rejected the historically-correct fork move on 16 of
    63 gold knight-fork positions, every one a check-plus-piece shape
    (`Nxc2+` -> targets seen `['rook','pawn']`). Royal forks are the most
    instructive forks there are, and the canonical detector could not express one.

    This is PIECE-AGNOSTIC by construction: it keys off "the checking piece" and
    "the attacker already has a winnable target", never off knights. A bishop
    checking while hitting a rook, or a pawn checking while hitting a knight, is
    the same shape and is treated identically.

    Returns a synthetic target entry to append to that attacker's group, or None.
    Three gates, all required — a checking move is NOT automatically a fork:

      1. SEE on the other target — inherited. Every entry in `threats` already
         passed `see_cp > 0` in _threats_created, so the second target is
         genuinely winnable, not merely attacked.
      2. Moving piece — the CHECK must come from the piece that just moved.
         A pre-existing check, or a discovered check from another piece, is a
         different shape and is not folded in here.
      3. Material safety — the checking piece must not simply hang. If the
         opponent profits by capturing it (SEE > 0 on the forker's own square),
         the "fork" resolves by taking the forker and there is nothing to win.

    Gate 3 is where `pattern_confidence/fork.py:120` was too lenient: it treated
    `gives_check` as making the forker safe outright, which accepts a knight that
    checks and is captured by the king for free.

    Known approximation: SEE ignores check legality, so a recapture by a pinned
    defender is still counted. Same approximation used throughout this module.
    """
    if not board_after.is_check():
        return None

    king_sq = board_after.king(board_after.turn)
    if king_sq is None:
        return None

    checkers = board_after.checkers()
    if len(checkers) != 1:
        return None  # double check is a different (stronger) shape — not folded in

    checker_sq = next(iter(checkers))

    # Gate 2 — the check must come from the piece that just moved.
    if played_move is not None and checker_sq != played_move.to_square:
        return None

    # Gate 1 — that same attacker must already hold a winnable target.
    # NO value floor here on purpose: check + pawn is still geometrically a fork,
    # and the evidence layer must say so. Whether we NAME it is decided later by
    # is_named_fork(). Keeping the floor here would make the canonical evidence
    # claim a real fork does not exist.
    checker_name = chess.square_name(checker_sq)
    if not any(t.get("attacker_square") == checker_name for t in threats):
        return None

    # Gate 3 — the checking piece must survive.
    opp_color = board_after.turn
    if static_exchange_eval(board_after, checker_sq, opp_color) > 0:
        return None

    return {
        "attacker_square": checker_name,
        "attacker_piece_type": chess.piece_name(
            board_after.piece_at(checker_sq).piece_type
        ),
        "target_square": chess.square_name(king_sq),
        "target_piece_type": "king",
        # A king is never won. Value 0 keeps it out of every material
        # calculation while still counting as a target that must be answered.
        "target_value_cp": 0,
        "see_cp": 0,
        "is_forced": True,
        "is_immediate": True,
        "via_moving_piece": played_move is None or checker_sq == played_move.to_square,
        "via_discovered": False,
    }


def _multi_target_attack_evidence(
    threats: List[Dict[str, Any]],
    board_after: Optional[chess.Board] = None,
    played_move: Optional[chess.Move] = None,
) -> List[Dict[str, Any]]:
    """Group `threats_created` entries by attacker_square. Any attacker
    with ≥2 separately-winning threats forms a multi-target-attack shape.

    NAMED `multi_target_attack` rather than `fork`: the geometric primitive
    is "one piece, multiple targets." The renderer decides whether to
    call it "fork" / "double attack" / "pressure on two pieces" based on
    context (piece type, target values, position).

    King-defender filter (2026-05-17 Parth fb_e5fff03bdde6 "no fork"):
    static_exchange_eval explicitly skips the king as an attacker
    (caption_facts.py:272-273) — a known SEE limitation. Targets
    defended ONLY by the enemy king register as see_cp > 0 even when
    capturing them would clearly lose the attacker (queen takes pawn,
    king takes queen). Drop targets where attacker_value > target_value
    AND the enemy king is among the target's defenders in board_after.
    """
    by_attacker: Dict[str, List[Dict[str, Any]]] = {}
    for t in threats:
        by_attacker.setdefault(t["attacker_square"], []).append(t)

    # Royal forks: fold in the enemy king as a forced target when the checking
    # piece is also holding a winnable target. Appended AFTER grouping by
    # attacker so it can only ever join an attacker that already has a real
    # threat — it can never create a group on its own. See _forced_king_target.
    if board_after is not None:
        _king_t = _forced_king_target(threats, board_after, played_move)
        if _king_t is not None:
            by_attacker.setdefault(_king_t["attacker_square"], []).append(_king_t)

    out: List[Dict[str, Any]] = []
    for attacker_sq, ts in by_attacker.items():
        if board_after is not None:
            # The king entry is exempt from the king-defended-overvalue filter:
            # that filter drops targets whose only defender is the enemy king,
            # which is meaningless for the king itself.
            _forced = [t for t in ts if t.get("is_forced")]
            ts = _filter_king_defended_overvalue_targets(
                [t for t in ts if not t.get("is_forced")], board_after
            ) + _forced
        if len(ts) < 2:
            continue
        # Sort targets by value descending so renderer sees the most valuable first
        targets_sorted = sorted(ts, key=lambda t: -t["target_value_cp"])
        out.append({
            "attacker_square": attacker_sq,
            "attacker_piece_type": ts[0]["attacker_piece_type"],
            "attacked_targets": [
                {
                    "square": t["target_square"],
                    "piece_type": t["target_piece_type"],
                    "value_cp": t["target_value_cp"],
                    "see_cp": t["see_cp"],
                    # True only for the enemy king in a royal fork: a target that
                    # must be answered but can never be won. Consumers doing
                    # material maths must skip it; consumers counting "how many
                    # things are attacked" must not.
                    "is_forced": bool(t.get("is_forced")),
                }
                for t in targets_sorted
            ],
            # Lets a consumer branch on royal-vs-normal without re-scanning targets.
            "includes_forced_king": any(t.get("is_forced") for t in ts),
            "via_moving_piece": all(t.get("via_moving_piece", False) for t in ts),
        })
    # Sort fork shapes by the highest-value target descending
    out.sort(key=lambda f: -f["attacked_targets"][0]["value_cp"])
    return out


def _filter_king_defended_overvalue_targets(
    ts: List[Dict[str, Any]],
    board_after: chess.Board,
) -> List[Dict[str, Any]]:
    """Drop threat entries where capturing the target loses the attacker.

    Specifically: target defended by enemy king AND attacker value >
    target value. SEE misses this because it skips kings as attackers.
    """
    kept: List[Dict[str, Any]] = []
    for t in ts:
        attacker_sq_name = t.get("attacker_square")
        target_sq_name = t.get("target_square")
        attacker_piece_type_name = t.get("attacker_piece_type", "")
        # Map piece-type name back to chess.PieceType for value lookup.
        type_lookup = {
            "pawn": chess.PAWN, "knight": chess.KNIGHT, "bishop": chess.BISHOP,
            "rook": chess.ROOK, "queen": chess.QUEEN, "king": chess.KING,
        }
        attacker_pt = type_lookup.get(attacker_piece_type_name)
        attacker_value = PIECE_VALUE_CP.get(attacker_pt, 0) if attacker_pt else 0
        target_value = t.get("target_value_cp", 0) or 0
        try:
            target_sq = chess.parse_square(target_sq_name)
            attacker_sq = chess.parse_square(attacker_sq_name)
        except (TypeError, ValueError):
            kept.append(t)
            continue
        attacker_piece = board_after.piece_at(attacker_sq)
        if attacker_piece is None:
            kept.append(t)
            continue
        enemy_color = not attacker_piece.color
        defenders = board_after.attackers(enemy_color, target_sq)
        if not defenders:
            kept.append(t)
            continue
        # Is the king among the defenders?
        king_defends = any(
            board_after.piece_at(sq) is not None
            and board_after.piece_at(sq).piece_type == chess.KING
            for sq in defenders
        )
        if king_defends and attacker_value > target_value:
            # Capturing loses the attacker — not a real fork target.
            continue
        kept.append(t)
    return kept


# Pin/skewer shapes share a common geometry: a sliding own piece lines
# up two enemy pieces. The difference is value ordering of front/rear.
# The renderer decides terminology; the extractor only emits evidence.

_SLIDING_PIECE_TYPES = (chess.BISHOP, chess.ROOK, chess.QUEEN)


def _ray_squares(from_sq: int, direction: Tuple[int, int]) -> List[int]:
    """Walk a (dx, dy) direction from from_sq, yielding each on-board
    square in order until off-board."""
    df, dr = direction
    file_, rank_ = chess.square_file(from_sq), chess.square_rank(from_sq)
    out: List[int] = []
    while True:
        file_ += df
        rank_ += dr
        if not (0 <= file_ < 8 and 0 <= rank_ < 8):
            break
        out.append(chess.square(file_, rank_))
    return out


def _piece_can_move_along_line(
    board: chess.Board,
    piece_square: int,
    line_squares: List[int],
) -> bool:
    """Returns True if the piece on `piece_square` can move to ANY square
    in `line_squares` legally. Used to determine whether a pinned piece
    can still slide along the pin line (e.g. a rook pinned on a file can
    still move on the file)."""
    piece = board.piece_at(piece_square)
    if not piece:
        return False
    # We don't need legal_moves (turn-dependent). We check pin geometry:
    # piece can move along the line iff the line direction is the SAME
    # as the pin direction. python-chess `board.pin(color, sq)` returns
    # the SquareSet of legal destinations (along the pin line).
    pin_mask = board.pin(piece.color, piece_square)
    if isinstance(pin_mask, chess.SquareSet):
        return any(sq in pin_mask for sq in line_squares)
    return any(bool(chess.BB_SQUARES[sq] & pin_mask) for sq in line_squares)


def _aligned_pieces_evidence(
    board_after: chess.Board,
    own_color: chess.Color,
) -> List[Dict[str, Any]]:
    """Return ALL aligned-piece configurations seen in board_after — the
    geometric shape that the renderer can interpret as a pin / skewer /
    x-ray depending on value relations.

    For each own sliding piece (bishop, rook, queen), walk its rays.
    If a ray hits enemy piece A then enemy piece B (further along,
    same line), emit one evidence dict with a `front_value_vs_rear`
    flag — "lower" | "higher" | "equal" — that lets the renderer
    decide naming.

    NAMED `aligned_pieces` rather than `pin_shape`/`skewer_shape`:
    pin and skewer are RENDER-time names; the geometric primitive is
    "three pieces on a line." Merging them into one field with a value-
    comparison flag prevents the extractor from cementing renderer
    taxonomy (per user feedback 2026-05-11).
    """
    out: List[Dict[str, Any]] = []
    opp_color = not own_color

    # Directions per piece type
    DIAGONAL_DIRS = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    ORTHO_DIRS = [(1, 0), (-1, 0), (0, 1), (0, -1)]

    sliding_pieces = []
    for piece_type in _SLIDING_PIECE_TYPES:
        for sq in board_after.pieces(piece_type, own_color):
            sliding_pieces.append((sq, piece_type))

    for slider_sq, slider_type in sliding_pieces:
        if slider_type == chess.BISHOP:
            dirs = DIAGONAL_DIRS
        elif slider_type == chess.ROOK:
            dirs = ORTHO_DIRS
        else:  # QUEEN
            dirs = DIAGONAL_DIRS + ORTHO_DIRS

        slider_piece = board_after.piece_at(slider_sq)

        for direction in dirs:
            ray = _ray_squares(slider_sq, direction)
            # Walk along the ray, collecting up to 2 enemy pieces.
            first_enemy = None
            second_enemy = None
            blocked_by_own = False
            for sq in ray:
                piece = board_after.piece_at(sq)
                if not piece:
                    continue
                if piece.color == own_color:
                    blocked_by_own = True
                    break
                if first_enemy is None:
                    first_enemy = (sq, piece)
                else:
                    second_enemy = (sq, piece)
                    break
            if blocked_by_own or first_enemy is None or second_enemy is None:
                continue

            front_sq, front_piece = first_enemy
            rear_sq, rear_piece = second_enemy
            # A king is the load-bearing rear piece in an absolute pin. The
            # general material table intentionally gives kings no exchange
            # value, but using that zero here reverses the alignment taxonomy:
            # a knight pinned to its king looks "higher" than the rear piece
            # and downstream motif code calls it a skewer. Alignment needs an
            # ordering value, not a capturable-material value, so kings sort
            # above every other piece on either side of the pair.
            front_val = (
                10_000
                if front_piece.piece_type == chess.KING
                else PIECE_VALUE_CP.get(front_piece.piece_type, 0)
            )
            rear_val = (
                10_000
                if rear_piece.piece_type == chess.KING
                else PIECE_VALUE_CP.get(rear_piece.piece_type, 0)
            )

            # Front-vs-rear value comparison (renderer decides taxonomy):
            #   "lower"  → front cheaper than rear  (classic pin shape)
            #   "higher" → front more valuable      (classic skewer shape)
            #   "equal"  → renderer's call          (e.g. R+R battery, N+B)
            if front_val < rear_val:
                front_value_vs_rear = "lower"
            elif front_val > rear_val:
                front_value_vs_rear = "higher"
            else:
                front_value_vs_rear = "equal"

            line_kind = (
                "diagonal" if direction in DIAGONAL_DIRS else
                ("file" if direction[0] == 0 else "rank")
            )

            # Can the front piece move along this line (sliding piece
            # of same direction)? If not, even a non-king rear creates
            # an effective pin.
            front_can_move_along = False
            front_pt = front_piece.piece_type
            if front_pt == chess.QUEEN:
                front_can_move_along = True
            elif front_pt == chess.ROOK and line_kind in ("file", "rank"):
                front_can_move_along = True
            elif front_pt == chess.BISHOP and line_kind == "diagonal":
                front_can_move_along = True

            out.append({
                "attacker_square": chess.square_name(slider_sq),
                "attacker_piece_type": PIECE_TYPE_NAMES.get(slider_type, "piece"),
                "front_piece_square": chess.square_name(front_sq),
                "front_piece_type": PIECE_TYPE_NAMES.get(front_piece.piece_type, "piece"),
                "front_piece_value_cp": front_val,
                "rear_piece_square": chess.square_name(rear_sq),
                "rear_piece_type": PIECE_TYPE_NAMES.get(rear_piece.piece_type, "piece"),
                "rear_piece_value_cp": rear_val,
                "line_kind": line_kind,
                "front_value_vs_rear": front_value_vs_rear,
                "front_can_move_along_line": front_can_move_along,
                "rear_is_king": rear_piece.piece_type == chess.KING,
                "front_is_king": front_piece.piece_type == chess.KING,
            })

    return out


def _own_alignment_exposure(
    board: chess.Board,
    own_color: chess.Color,
) -> List[Dict[str, Any]]:
    """The MIRROR of `_aligned_pieces_evidence`: two of OUR units on one line
    that an ENEMY slider can enter and exploit.

    `_aligned_pieces_evidence` above walks our own sliders looking for two
    enemy pieces — the motif we CREATE. It is read by six other services
    (caption_rules, board_geometry_service, motif_profile_service,
    aligned_tactic_puzzle_proof, …), so this is a separate key rather than a
    widening of that one: the offensive output must not move.

    Deliberately NOT a new module. Same file, same `_ray_squares`, same
    `PIECE_VALUE_CP`, same `front_value_vs_rear` vocabulary — per
    memory/feedback_single_source_of_truth.

    This returns GEOMETRY ONLY, and geometry alone is noise: measured over
    500 games it sits on 52% of user mistakes and 41% of good moves, a lift
    of 1.3x. Nothing may caption off this list directly. The engine gate that
    makes it mean something is applied in extract_facts and lands in
    `own_alignment_confirmed`.

    No slider-survival test on purpose (locked 2026-10-19,
    docs/own_side_alignment_scope.md §0c): precision was 98% with the check
    and 98% without, while the check cost 58% of coverage. The engine gate
    already requires Stockfish's own best reply to land on the entry square,
    and the engine does not play a move that hangs the piece.
    """
    enemy = not own_color
    out: List[Dict[str, Any]] = []
    seen: set = set()

    DIAGONAL_DIRS = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    ORTHO_DIRS = [(1, 0), (-1, 0), (0, 1), (0, -1)]

    probe = board.copy(stack=False)
    probe.turn = enemy
    for move in probe.pseudo_legal_moves:
        slider = probe.piece_at(move.from_square)
        if slider is None or slider.color != enemy:
            continue
        if slider.piece_type == chess.BISHOP:
            dirs = DIAGONAL_DIRS
        elif slider.piece_type == chess.ROOK:
            dirs = ORTHO_DIRS
        elif slider.piece_type == chess.QUEEN:
            dirs = DIAGONAL_DIRS + ORTHO_DIRS
        else:
            continue

        after = probe.copy(stack=False)
        after.push(move)
        entry = move.to_square

        for direction in dirs:
            front = rear = None
            for sq in _ray_squares(entry, direction):
                piece = after.piece_at(sq)
                if piece is None:
                    continue
                if front is None:
                    front = (sq, piece)
                else:
                    rear = (sq, piece)
                    break
            if front is None or rear is None:
                continue
            front_sq, front_piece = front
            rear_sq, rear_piece = rear
            if front_piece.color != own_color or rear_piece.color != own_color:
                continue

            rear_value = PIECE_VALUE_CP.get(rear_piece.piece_type, 0)
            # Rear worth at least a pawn (locked §0c): raising this to 300 or
            # 500 bought no precision — 97-100% at every level — and cost
            # 70-85% of the family, including the gold case.
            if rear_value < 100:
                continue

            front_value = PIECE_VALUE_CP.get(front_piece.piece_type, 0)
            front_undefended = not after.attackers(own_color, front_sq)
            # The front unit has to be one we'd actually move: either nothing
            # defends it, or it is worth more than what stands behind it.
            if not (front_undefended or front_value > rear_value):
                continue

            key = (chess.square_name(entry), chess.square_name(front_sq),
                   chess.square_name(rear_sq))
            if key in seen:
                continue
            seen.add(key)

            out.append({
                "attacker_square": chess.square_name(move.from_square),
                "attacker_piece": chess.piece_name(slider.piece_type),
                "entry_square": chess.square_name(entry),
                "front_piece": chess.piece_name(front_piece.piece_type),
                "front_piece_square": chess.square_name(front_sq),
                "front_piece_value_cp": front_value,
                "front_undefended": front_undefended,
                "rear_piece": chess.piece_name(rear_piece.piece_type),
                "rear_piece_square": chess.square_name(rear_sq),
                "rear_piece_value_cp": rear_value,
                # Same vocabulary the offensive shape emits, so a renderer
                # reads one taxonomy, not two.
                "front_value_vs_rear": (
                    "higher" if front_value > rear_value
                    else "lower" if front_value < rear_value else "equal"
                ),
                "rear_is_passed_pawn": (
                    rear_piece.piece_type == chess.PAWN
                    and rear_sq in _own_passed_pawns(board, own_color)
                ),
            })
    return out


def _confirm_own_alignment(
    board_before: chess.Board,
    own_color: chess.Color,
    played_san: str,
    best_move_san: Optional[str],
    pv_after_played: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    """Promote ONE geometric shape to a claim, using the engine as the gate.

    Measured over 500 games (2,285 user mistakes vs 9,815 good moves,
    docs/own_side_alignment_scope.md §0b/§0c):

        geometry alone                         52.3% bad / 40.8% good   1.3x
        + engine's best move addresses it      46.5% / 35.8%            1.3x
        + opponent's real reply enters         6.1%  / 0.1%             85x
        + that reply ATTACKS the front unit    4.4%  / 0.04%           107x
        + no king in the pair, reply not mate  5.5%  / 0.03%           180x

    The first two rows are why nothing captions off geometry. The last three
    are the gate. The king and mate exclusions were found by READING cases,
    not by the statistics: at 107x it was still catching `Qd2#` and `Re2+`,
    where the two aligned units are incidental to a check or a mate. Those
    are a different lesson and belong to a different rule.

    Engine gates, board explains — memory/feedback_engine_gates_board_
    explains_caption_silent. This never decides THAT a move was bad.
    """
    if not best_move_san or not pv_after_played:
        return None

    shapes = _own_alignment_exposure(board_before, own_color)
    if not shapes:
        return None

    # 1. Does the engine's preferred move actually deal with the shape?
    try:
        best_move = board_before.parse_san(best_move_san)
    except Exception:
        return None
    after_best = board_before.copy(stack=False)
    after_best.push(best_move)
    surviving = {
        (s["entry_square"], s["front_piece_square"], s["rear_piece_square"])
        for s in _own_alignment_exposure(after_best, own_color)
    }

    # 2. Where does the opponent actually go after the move that was played?
    after_played = board_before.copy(stack=False)
    try:
        after_played.push_san(played_san)
        reply = after_played.parse_san(pv_after_played[0])
    except Exception:
        return None
    after_reply = after_played.copy(stack=False)
    after_reply.push(reply)
    # A mate is its own lesson and has its own rule; the alignment under it
    # is coincidence.
    if after_reply.is_checkmate():
        return None
    entry_played = chess.square_name(reply.to_square)

    for shape in shapes:
        if shape["entry_square"] != entry_played:
            continue
        front_sq = chess.parse_square(shape["front_piece_square"])
        rear_sq = chess.parse_square(shape["rear_piece_square"])
        # A check is not a skewer. Excluding the king on either end is what
        # took the family from 107x to 180x and removed the Qd2#/Re2+ cases.
        if board_before.piece_type_at(front_sq) == chess.KING:
            continue
        if board_before.piece_type_at(rear_sq) == chess.KING:
            continue
        # The entering move must hit the front unit, not merely share a line
        # with it.
        if reply.to_square == front_sq:
            continue
        if front_sq not in after_reply.attacks(reply.to_square):
            continue
        key = (shape["entry_square"], shape["front_piece_square"],
               shape["rear_piece_square"])
        entry_sq = chess.parse_square(shape["entry_square"])
        # The engine's move answers the shape either by removing it or by
        # taking the entry square away. Widening this to also accept
        # "defends the front unit" / "moves either unit" was tried and
        # rejected: it took the corpus from 125 to 144 fires and precision
        # from 98% to 97%, because almost any developing move incidentally
        # defends something.
        addressed = (
            key not in surviving
            or bool(after_best.attackers(own_color, entry_sq))
        )
        if not addressed:
            continue
        return dict(
            shape,
            opponent_reply_san=pv_after_played[0],
            best_move_san=best_move_san,
            # "X covers d4" credits X, so X itself must look at the square,
            # and nothing of ours may have looked at it already. Any guard at
            # all used to count: one card read "Bxf7+ covers d4"
            # when the queen on d1 was the guard (R152: 18 of 26 such cards).
            best_move_guards_entry=(
                entry_sq in after_best.attacks(best_move.to_square)
                and not board_before.attackers(own_color, entry_sq)
            ),
        )
    return None


def _discovered_attack_evidence(
    board_before: chess.Board,
    board_after: chess.Board,
    played_move: chess.Move,
) -> List[Dict[str, Any]]:
    """If the played move's from_square was on a line between an own
    sliding piece and an enemy piece, the move uncovered the slider's
    attack. Emit evidence per such uncovered line.

    Pure geometry — slider on one side, played-move from_square in the
    middle, enemy piece on the other side. After the move, the line is
    open and the slider attacks the enemy.

    NAMED `discovered_attack` rather than `discovery_shape`: cleaner
    primitive; the "shape" suffix added no information.
    """
    out: List[Dict[str, Any]] = []
    own_color = not board_after.turn  # we just moved
    opp_color = board_after.turn
    from_sq = played_move.from_square

    # For each own sliding piece, walk rays. If a ray passes through
    # from_sq (the played move's origin) and lands on an enemy piece,
    # AND the slider doesn't attack that enemy in board_before but DOES
    # in board_after, → discovered attack.
    for piece_type in _SLIDING_PIECE_TYPES:
        for slider_sq in board_after.pieces(piece_type, own_color):
            if slider_sq == played_move.to_square:
                continue  # the moving piece itself isn't doing "discovery"
            # Walk all rays from slider_sq
            slider_piece = board_after.piece_at(slider_sq)
            if piece_type == chess.BISHOP:
                dirs = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
            elif piece_type == chess.ROOK:
                dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
            else:
                dirs = [(1, 1), (1, -1), (-1, 1), (-1, -1),
                        (1, 0), (-1, 0), (0, 1), (0, -1)]
            for direction in dirs:
                ray = _ray_squares(slider_sq, direction)
                if from_sq not in ray:
                    continue
                from_idx = ray.index(from_sq)
                # Ray BETWEEN slider and from_sq must be clear in
                # board_after — otherwise the line was already blocked
                # by some OTHER piece, and the moving piece never had a
                # blocking role on this ray. Bug from feedback
                # fb_a6f596afbba0 / move Nc2: detector claimed bishop f8
                # uncovered onto a3, but f8→a3 is blocked at c5 by
                # black's own queen. Moving the knight off b4 doesn't
                # open that line. Without this check, ANY slider whose
                # ray crosses from_sq looks like a discoverer.
                blocked = False
                for sq in ray[:from_idx]:
                    if board_after.piece_at(sq) is not None:
                        blocked = True
                        break
                if blocked:
                    continue
                # Find the first piece on this ray AFTER from_sq.
                target_sq = None
                target_piece = None
                for sq in ray[from_idx + 1:]:
                    p = board_after.piece_at(sq)
                    if p:
                        target_sq = sq
                        target_piece = p
                        break
                if target_sq is None or target_piece is None:
                    continue
                if target_piece.color == own_color:
                    continue  # uncovered to an own piece — not a threat
                if target_piece.piece_type == chess.KING:
                    # Discovered CHECK — emit separately; renderer will pick
                    # check-with-bonus template (R06) but the discovery
                    # evidence is useful for explaining why.
                    pass
                # Verify it's actually a NEW attack — in board_before the
                # slider's attack on target_sq was blocked by the piece
                # on from_sq.
                if board_before.is_attacked_by(own_color, target_sq):
                    # The slider already attacked this square via another
                    # path; not a real discovery for this target.
                    # Heuristic: check if from_sq blocks the line in board_before
                    pre_attackers = board_before.attackers(own_color, target_sq)
                    if slider_sq in pre_attackers:
                        continue  # slider already attacked via clear line

                # Mutual-line gate. The line that opened works both ways
                # — opponent may now see our slider through the same gap.
                # Since it's opp's move next, if they can capture our
                # slider at SEE ≥ 0 the discovered attack is illusory:
                # the slider is taken before it can execute the discovery.
                # From d7ce40cf corpus: #14 Kf1 was emitting "uncovers
                # rook hitting e8" while black's Rxe1+ was right there.
                # attackers() is geometric: it does not know the opponent is
                # in CHECK and must answer that first. Measured against
                # Lichess's discoveredAttack puzzles, 149 of 367 misses
                # (40.6%) were exactly this -- the discovering move gives
                # check, the slider "looks attacked", and the gate threw away
                # a real discovery the opponent had no time to punish. Same
                # class of bug as the pseudo-legal attackers() that made
                # simple_hang call pinned attackers a threat.
                #
                # Ask whether they can LEGALLY take it instead.
                opp_attackers_on_slider = [
                    mv.from_square for mv in board_after.legal_moves
                    if mv.to_square == slider_sq and board_after.is_capture(mv)
                ]
                if opp_attackers_on_slider:
                    opp_see_on_slider = static_exchange_eval(
                        board_after, slider_sq, opp_color
                    )
                    if opp_see_on_slider >= 0:
                        continue
                out.append({
                    "discovered_attacker_square": chess.square_name(slider_sq),
                    "discovered_attacker_piece_type": PIECE_TYPE_NAMES.get(piece_type, "piece"),
                    "moved_piece_from_square": chess.square_name(from_sq),
                    "target_square": chess.square_name(target_sq),
                    "target_piece_type": PIECE_TYPE_NAMES.get(target_piece.piece_type, "piece"),
                    "target_value_cp": PIECE_VALUE_CP.get(target_piece.piece_type, 0),
                    "is_check": target_piece.piece_type == chess.KING,
                    "line_direction": direction,
                })
    return out


# ────────────────────────────────────────────────────────────────────
# PV material walks + mate threat detection
#
# SEE tells us about IMMEDIATE exchange material. The PV walk tells us
# about MULTI-PLY tactical material — e.g. a 4-ply combination that
# wins a piece in the third move. SEE alone misses these; the PV walk
# resolves them.
#
# Mate threat detection: walks the PV for checkmate notation (#) or
# detects mate-distance via eval sentinel. Mate priority overrides
# material in primary_reason scoring.
# ────────────────────────────────────────────────────────────────────


def _side_material_cp(board: chess.Board, color: chess.Color) -> int:
    """Sum of piece values for `color` in board. Excludes king (no
    SEE value). Centipawns."""
    total = 0
    for pt in (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        total += len(board.pieces(pt, color)) * PIECE_VALUE_CP[pt]
    return total


def _normalize_pv_starting_with(
    leading_san: Optional[str], pv: List[str]
) -> List[str]:
    """Ensure the PV list starts with `leading_san`. Different engine
    record formats include or omit the leading move; this helper makes
    walks idempotent regardless.

    Returns a NEW list; doesn't mutate input.
    """
    if not leading_san:
        return list(pv)
    leading_clean = _normalize_san(leading_san)
    if pv and _normalize_san(pv[0]) == leading_clean:
        return list(pv)
    return [leading_san] + list(pv)


def _pv_material_delta(
    board_before: chess.Board,
    pv_san: List[str],
    initiator_color: chess.Color,
    max_plies: int = 8,
) -> int:
    """Walk the PV (SAN list) up to `max_plies` plies; return net
    material change for `initiator_color` in centipawns.

    Positive = initiator gained material.
    Returns 0 if the PV can't be replayed cleanly.
    """
    if not pv_san:
        return 0

    sim = board_before.copy()
    init_own = _side_material_cp(sim, initiator_color)
    init_opp = _side_material_cp(sim, not initiator_color)

    plies_pushed = 0
    for san in pv_san[:max_plies]:
        try:
            move = sim.parse_san(san)
            sim.push(move)
            plies_pushed += 1
        except (chess.InvalidMoveError, chess.IllegalMoveError, ValueError):
            break

    if plies_pushed == 0:
        return 0

    final_own = _side_material_cp(sim, initiator_color)
    final_opp = _side_material_cp(sim, not initiator_color)

    own_delta = final_own - init_own         # ≤ 0 (can only lose pieces)
    opp_delta = final_opp - init_opp         # ≤ 0
    # Net gain for initiator = pieces they took (= -opp_delta) minus
    # pieces they lost (= -own_delta). Equivalent: own_delta - opp_delta.
    return own_delta - opp_delta


def _pv_resolves_to_mate(pv_san: List[str], max_plies: int = 8) -> Optional[int]:
    """If the PV ends in checkmate (SAN ending with '#'), return the
    1-indexed ply at which mate is delivered. Otherwise None.
    """
    for i, san in enumerate(pv_san[:max_plies]):
        if san.endswith("#"):
            return i + 1
    return None


def _mate_threat_evidence(
    board_before: chess.Board,
    played_san: str,
    best_move_san: Optional[str],
    eval_before_cp: Optional[int],
    eval_after_cp: Optional[int],
    pv_after_played: List[str],
    pv_after_best: List[str],
    own_color: chess.Color,
    is_checkmate: bool = False,
) -> Optional[Dict[str, Any]]:
    """Build branch-owned mate evidence from complete stored continuations.

    ``eval_before_cp`` belongs to the best branch; ``eval_after_cp`` belongs
    to the played branch.  Older code merged a mate suffix from either PV with
    the played-branch evaluation.  That made a missed winning mate read as
    "you allowed mate."  This contract keeps each result attached to its
    branch and emits one explicit transition from the mover's perspective.

    No engine is run here.  Legal lines are replayed by the canonical stored
    line verifier; a mate sentinel may establish the winner when the stored PV
    is truncated, but it never supplies a made-up distance.
    """

    def _eval_mating_side(value: Optional[int]) -> Optional[str]:
        if value is None or abs(value) < 9000:
            return None
        return "white" if value > 0 else "black"

    def _branch(
        leading_move: Optional[str],
        continuation: List[str],
        branch_eval: Optional[int],
        *,
        delivered_now: bool = False,
    ) -> Dict[str, Any]:
        # Local import avoids the existing module cycle: the stored-line
        # verifier reads this module's canonical piece-value table.
        from services.stored_line_verifier import replay_stored_line

        replay = (
            replay_stored_line(board_before, leading_move, continuation)
            if leading_move
            else None
        )
        replay_side = None
        if replay and replay.complete and replay.checkmate:
            replay_side = (
                "white"
                if replay.checkmating_color == chess.WHITE
                else "black"
            )
        eval_side = _eval_mating_side(branch_eval)
        conflict = bool(replay_side and eval_side and replay_side != eval_side)
        side = None if conflict else (replay_side or eval_side)
        raw_ply = replay.mate_ply if replay_side and replay else None
        if delivered_now:
            side = "white" if own_color == chess.WHITE else "black"
            raw_ply = 1
            conflict = False
        mate_in = None
        if raw_ply is not None and side is not None:
            branch_mover = board_before.turn
            mating_color = chess.WHITE if side == "white" else chess.BLACK
            mate_in = (
                (raw_ply + 1) // 2
                if mating_color == branch_mover
                else max(1, raw_ply // 2)
            )
        sources = []
        if delivered_now:
            sources.append("board_checkmate")
        elif replay_side:
            sources.append("stored_line_replay")
        if eval_side:
            sources.append("stored_eval_sentinel")
        return {
            "complete": bool(replay and replay.complete),
            "has_forced_mate": bool(side),
            "side_delivering_mate": side,
            "ply_to_mate": raw_ply,
            "mate_in": mate_in,
            "line_san": list(replay.replayed_san) if replay else [],
            "engine_eval_indicates_mate": bool(eval_side),
            "proof_sources": sources,
            "evidence_conflict": conflict,
        }

    played_branch = _branch(
        played_san,
        pv_after_played,
        eval_after_cp,
        delivered_now=is_checkmate,
    )
    best_branch = _branch(
        best_move_san,
        pv_after_best,
        eval_before_cp,
    )
    if (
        played_branch["evidence_conflict"]
        or best_branch["evidence_conflict"]
    ):
        return None

    mover = "white" if own_color == chess.WHITE else "black"
    opponent = "black" if own_color == chess.WHITE else "white"
    played_side = played_branch["side_delivering_mate"]
    best_side = best_branch["side_delivering_mate"]

    if is_checkmate:
        transition = "delivered"
        relevant = played_branch
    elif played_side == opponent:
        transition = "already_lost" if best_side == opponent else "allowed"
        relevant = played_branch
    elif played_side == mover:
        transition = "preserved"
        relevant = played_branch
    elif best_side == mover:
        transition = "missed"
        relevant = best_branch
    elif best_side == opponent:
        transition = "already_lost"
        relevant = best_branch
    else:
        return None

    return {
        "transition": transition,
        "mover_color": mover,
        "opponent_color": opponent,
        "played_branch": played_branch,
        "best_branch": best_branch,
        # Backward-compatible summary fields.  They are derived from the
        # branch-owned result and must never be used to infer a transition.
        "side_delivering_mate": relevant["side_delivering_mate"],
        "ply_to_mate": relevant["mate_in"],
        "mate_in": relevant["mate_in"],
        "via_played_move": played_branch["has_forced_mate"],
        "via_best_move": best_branch["has_forced_mate"],
        "engine_eval_indicates_mate": bool(
            played_branch["engine_eval_indicates_mate"]
            or best_branch["engine_eval_indicates_mate"]
        ),
        "delivered_on_this_move": is_checkmate,
    }


# ────────────────────────────────────────────────────────────────────
# Missed-tactic detection (commit #4b)
#
# Run the same tactic-shape detectors that we use on the played position
# but apply them to the position AFTER the engine's best move. If a
# tactic shape exists in pv_after_best that didn't exist in
# pv_after_played, the user missed a tactic.
#
# Visibility scoring (per user feedback 2026-05-11):
#   The shape must be HUMAN-VISIBLE — Stockfish ghost tactics that
#   require 6-ply only-move precision should NOT trigger missed-tactic
#   coaching. Score 1 = trivial (immediate, ≥minor piece), score 5 =
#   engine-only depth.
#
# Renderer thresholds the score via DEFAULT_VISIBLE_TACTIC_THRESHOLD in
# caption renderer config (default 2). Different surfaces (1200 coach,
# 1800 coach, puzzle mode) can set different thresholds.
# ────────────────────────────────────────────────────────────────────


def _missed_tactic_evidence(
    board_before: chess.Board,
    pv_after_best: List[str],
    best_move_san: Optional[str],
    played_tactics_exist: bool,
) -> List[Dict[str, Any]]:
    """If the user did NOT play the best move, run the shape detectors
    on the position after best_move and the next opponent reply.

    Returns a list of missed-tactic entries — each with:
      - tactic_kind: "multi_target_attack" | "aligned_pieces" | "discovered_attack"
      - tactic_data: the evidence dict from the corresponding detector
      - tactic_resolves_at_ply: 1 = after best move; 2 = after best
        move + forced response; etc.
      - minimum_material_gain_cp: SEE value of best capturing move
        in the detected shape
      - human_visibility_score: 1 = trivial, 5 = engine-only depth.
        Computed from tactic_resolves_at_ply + material gain +
        complexity of intervening moves.
    """
    if not pv_after_best or not best_move_san:
        return []
    if played_tactics_exist:
        # User already created a tactic with the played move; don't
        # bother surfacing alternative tactics from pv_after_best.
        return []

    # Walk pv_after_best up to a few plies, run shape detectors on each
    # board_after-best-line position, return any new shapes found.
    sim = board_before.copy()
    normalized_pv = _normalize_pv_starting_with(best_move_san, pv_after_best)

    plies_walked = 0
    own_color = sim.turn  # whoever was to move at board_before
    out: List[Dict[str, Any]] = []

    for ply_idx, san in enumerate(normalized_pv[:4]):
        try:
            move = sim.parse_san(san)
            sim.push(move)
            plies_walked += 1
        except (chess.InvalidMoveError, chess.IllegalMoveError, ValueError):
            break

        # Only check tactics AFTER own-color moves resolve (i.e. after
        # plies 1 (best), 3 (best + opponent reply + own next), etc.).
        # Tactic in board AFTER own move means we're looking at what
        # WE could have created.
        is_own_move = (ply_idx % 2 == 0)
        if not is_own_move:
            continue

        # Synthesize a played_move stub for discovery detection (using
        # the actual played move at this ply). We need the move object,
        # not just SAN.
        # _discovered_attack_evidence needs the pre-move and post-move
        # boards. Since we already pushed `move`, we'd need to track the
        # pre-move state. Simplest: skip discovered_attack here; it's
        # heavily move-context dependent. Focus on aligned_pieces and
        # multi-target patterns which depend only on the post-move
        # position.

        # Run aligned-pieces and multi-target detectors on the current
        # sim board (which is the post-ply position from own POV).
        aligned = _aligned_pieces_evidence(sim, own_color)
        # Multi-target requires threats_created which requires a
        # before+after diff. We approximate: any aligned-pieces shape
        # with rear_value > 300 counts as a potential winning tactic.
        for shape in aligned:
            # Only flag shapes that win material — front_value_vs_rear
            # = "lower" (classic pin/winning skewer scenario) and rear
            # is high-value (rook or queen).
            if shape["rear_piece_value_cp"] < 500:
                continue
            # Resolves at the ply where the shape was detected.
            tactic_resolves_at_ply = plies_walked
            minimum_material_gain_cp = shape["rear_piece_value_cp"] - shape["front_piece_value_cp"]
            if minimum_material_gain_cp <= 0:
                # Not actually a winning gain at this geometry.
                continue
            # Visibility: 1 if resolves on ply 1, +1 per extra ply.
            # If gain is < 200cp (less than a minor piece), bump score
            # by 1 (smaller targets are harder for humans to value).
            visibility = tactic_resolves_at_ply
            if minimum_material_gain_cp < 200:
                visibility += 1
            out.append({
                "tactic_kind": "aligned_pieces",
                "tactic_data": shape,
                "tactic_resolves_at_ply": tactic_resolves_at_ply,
                "minimum_material_gain_cp": minimum_material_gain_cp,
                "human_visibility_score": visibility,
            })

    # Sort by visibility ascending (most visible first), then by gain desc
    out.sort(key=lambda x: (x["human_visibility_score"], -x["minimum_material_gain_cp"]))
    return out


# ────────────────────────────────────────────────────────────────────
# Primary-reason scoring layer (commit #4b)
#
# Pick ONE category of reason from the facts dict using a HARD priority
# order. Returns a structured dict identifying the category and the
# reference to the supporting evidence — NOT a coaching string. The
# renderer turns the category into prose.
#
# Priority (highest first):
#   1.  mate            — mate_threat_evidence is present
#   2.  tactic_played   — own tactic shape on the played move
#   3.  check_extra     — is_check AND threats_created non-empty
#   4.  forced_recapture — single-best forced response
#   5.  material        — gated: material delta accounts for ≥70% of
#                         eval swing AND is positive (own gain)
#   6.  king_safety     — is_castling
#   7.  defense         — defends a higher-value attacked piece
#   8.  threat          — threats_created non-empty (no tactic above)
#   9.  pawn_structure  — recapture toward centre (Phase 1 minimal)
#  10.  development     — opening + develops_minor + concrete next-step
#  11.  None            — no extractable reason; renderer stays silent
# ────────────────────────────────────────────────────────────────────


def _eval_swing_cp(facts: Dict[str, Any]) -> int:
    """Eval delta from side-to-move's POV. Positive = the move made the
    position better for the side that just moved."""
    eb = facts.get("eval_before_cp")
    ea = facts.get("eval_after_cp")
    if eb is None or ea is None:
        return 0
    side_white = facts.get("moving_piece_color") == "white"
    # Eval-after is white-POV; for black, we flip both then take diff.
    if side_white:
        return ea - eb
    return -(ea - eb)


def _material_explains_eval(facts: Dict[str, Any]) -> bool:
    """Material gain accounts for at least 70% of the eval swing.
    Prevents 'wins a pawn' from drowning out 'creates a mating attack'
    when the eval swing is much larger than the material gain.

    Free-capture short-circuit (from d7ce40cf #22 USER Rxc6): when the
    capture has no recapture (free_capture=True), the move's STORY is
    the capture even if the engine eval swing is ~0 because it already
    discounted the captured piece in scoring the previous opp blunder.
    Without this short-circuit, "punish the opp's hung knight" reads
    silent — exactly when the user most needs the celebration.
    """
    delta_played = facts.get("material_delta_played_cp") or 0
    if delta_played <= 0:
        return False
    if facts.get("free_capture"):
        return True
    swing = _eval_swing_cp(facts)
    if swing <= 50:
        return False
    return abs(delta_played) >= 0.7 * abs(swing) - 50


def extract_primary_reason(facts: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return a structured dict identifying THE primary-reason category
    for this move, plus a reference to the supporting evidence in the
    facts dict. Returns None when no extractable reason exists (renderer
    should render silently per R-FALLBACK).

    Output shape:
      {
        "category": "mate" | "tactic_played" | "check_extra" | ...,
        "ref_field": str,             # which facts key holds the evidence
        "priority_level": int,        # for debugging / regression
      }

    Does NOT produce coaching prose — LAW 1 (no smart strings).
    """
    # Priority 1: mate (essence overrides everything)
    if facts.get("mate_threat_evidence"):
        return {
            "category": "mate",
            "ref_field": "mate_threat_evidence",
            "priority_level": 1,
        }

    # ── Tactic-celebration safety gate ──────────────────────────────
    # If the engine calls this move a mistake/blunder, the geometric
    # tactic shape is incidental — celebrating "you forked X and Y"
    # on a 286-cp blunder is teaching the wrong thing. Fall through
    # to the blunder/mistake rules (added in a later commit) instead.
    # Bug from d7ce40cf corpus: #19 Re7, #17 a3, #9 Bg5.
    # How bad was THIS move, for whoever played it. This single
    # line decides the CATEGORY, and the category decides which
    # rules are even candidates -- so with cp_loss (the USER's
    # loss, 0 on an opponent card) an opponent move could never
    # reach category "blunder", and R12_blunder was never offered.
    # It also left _tactic_ok True on their blunders, qualifying
    # them for tactic celebration.
    _move_cpl = (facts.get("mover_cp_loss")
                 if facts.get("mover_cp_loss") is not None
                 else (facts.get("cp_loss") or 0))
    _tactic_ok = _move_cpl < MAX_CP_LOSS_FOR_TACTIC_CELEBRATION

    # Priority 2: own tactic shape on the played move (gated)
    # Routed through is_named_fork() — the shared promotion policy. A royal fork
    # whose only winnable target is a pawn is a real fork geometrically, but it
    # is not worth NAMING as one; it falls through to the check_extra rule
    # below, which explains the check and the pawn honestly.
    if _tactic_ok and named_fork_shapes(facts.get("multi_target_attack_evidence")):
        return {
            "category": "tactic_played",
            "ref_field": "named_fork_evidence",
            "priority_level": 2,
        }
    if _tactic_ok and facts.get("aligned_pieces_evidence"):
        # Only fire if rear piece has real value (≥ rook) — pawn pins
        # are too trivial to be the primary reason. Also skip pawn-front
        # pins (front=pawn) unless the rear is a king — "pins the pawn
        # on d2 against the queen on d1" reads as a real pin but isn't
        # actionable (pawn pushes don't expose anything on an x-ray
        # geometry where the attacker is also on the file). Pawn pinned
        # against king IS absolute and worth captioning.
        for shape in facts["aligned_pieces_evidence"]:
            if shape.get("rear_piece_value_cp", 0) < 500:
                continue
            if (shape.get("front_piece_type") == "pawn"
                and not shape.get("rear_is_king", False)):
                continue
            return {
                "category": "tactic_played",
                "ref_field": "aligned_pieces_evidence",
                "priority_level": 2,
            }
    if _tactic_ok and facts.get("discovered_attack_evidence"):
        for ev in facts["discovered_attack_evidence"]:
            if ev.get("target_value_cp", 0) >= 300:
                return {
                    "category": "tactic_played",
                    "ref_field": "discovered_attack_evidence",
                    "priority_level": 2,
                }

    # Priority 3: check + extra attack (concrete tactical pressure)
    # Gated on _tactic_ok: don't celebrate a check on a blunder move
    # (e.g., Qxc2+ cp_loss=9923 that gives check). Fix #5.
    if _tactic_ok and facts.get("is_check") and facts.get("threats_created"):
        return {
            "category": "check_extra",
            "ref_field": "threats_created",
            "priority_level": 3,
        }

    # Priority 4: plain check — is_check without an extra attack still
    # represents a forcing teaching moment ("king has to respond").
    # Lower than check_extra so a check + fork goes to category=tactic_played.
    # Gated on _tactic_ok: don't celebrate a plain check on a blunder.
    # Fix #5 cont'd.
    if _tactic_ok and facts.get("is_check"):
        return {
            "category": "check_plain",
            "ref_field": "is_check",
            "priority_level": 4,
        }

    # Priority 5: forced recapture (factual, no praise).
    # Same cp_loss gate as tactic/threat — "only move, takes back the
    # piece" is celebratory framing that misleads on a losing recapture
    # (e.g. d7ce40cf #7 Nxd5 330 cp blunder where declining was better).
    if _tactic_ok and facts.get("is_forced_recapture"):
        return {
            "category": "forced_recapture",
            "ref_field": "captured_piece_type",
            "priority_level": 5,
        }

    # Priority 6: material — gated by eval-swing accounting
    # Also gated on _tactic_ok: don't celebrate a capture on a blunder.
    # Fix #5 cont'd.
    if _tactic_ok and _material_explains_eval(facts):
        return {
            "category": "material",
            "ref_field": "material_delta_played_cp",
            "priority_level": 6,
        }

    # Priority 7: king safety. Gated by _tactic_ok — celebrating
    # "King is safe; rook joins the game" on a castling blunder
    # (fb_f35ee12cdd51 O-O-O cpl=698 left a piece hanging;
    #  fb_5efd285edc07 O-O cpl=112) buries the actual problem. When
    # the engine flags this castle as a mistake or worse, fall through
    # to the blunder/mistake category so R12 renders the real cost.
    if _tactic_ok and facts.get("is_castling"):
        return {
            "category": "king_safety",
            "ref_field": "is_castling",
            "priority_level": 7,
        }

    # Priority 7: defense — defends a higher-value attacked piece.
    # Phase 1 implementation: any piece in pieces_now_undefended which
    # is NOT now-hanging counts as "successfully defended elsewhere."
    # Stronger detection arrives when we add an explicit
    # `pieces_now_defended` field in a later phase.

    # Priority 8: threat creation (non-tactic threats; same gate as
    # tactics — threats are only worth celebrating on non-mistake moves
    # AND the threat must clear MIN_THREAT_SEE_CP so this category
    # matches the R10 trigger. From d7ce40cf v2 review: #3 Bb7, #4 Nf6,
    # #15 Nc6 each created weak see=100 threats; primary_reason picked
    # "threat" but R10 needs see ≥ 200, so no rule fired and a clean
    # development move went silent.
    threats = facts.get("threats_created") or []
    if _tactic_ok and any(t.get("see_cp", 0) >= MIN_THREAT_SEE_CP for t in threats):
        return {
            "category": "threat",
            "ref_field": "threats_created",
            "priority_level": 8,
        }

    # Priority 9: opening central pawn — first 1–2 full moves where a
    # pawn lands on a central square (d4/d5/e4/e5). Covers the silent
    # #1 e4 / #1 d5 case from the d7ce40cf review. Gated on cp_loss
    # like other celebratory categories.
    if (
        _tactic_ok
        and facts.get("phase") == "opening"
        and facts.get("is_pawn_move")
        and (facts.get("full_move_number") or 0) <= 2
        and facts.get("target_square") in ("d4", "d5", "e4", "e5")
    ):
        return {
            "category": "opening_central_pawn",
            "ref_field": "target_square",
            "priority_level": 9,
        }

    # Priority 9: pawn structure (Phase 1 minimal — explicit fact)
    # Reserved for when concept facts arrive.

    # Priority 10: development — opening + develops minor + has next-step.
    # v76 (2026-05-23) — Mohit + Parth: tightened cp_loss gate from
    # <100 to <30. A developing move with cp_loss 30-99 is a small
    # INACCURACY, not a clean development move; routing it to
    # category="development" makes R11 (silenced) eat the move and
    # blocks R12 from firing the now-wired opp-narration. Parth
    # surfaced this on m4 Be6 (cp_loss=88) and m9 Be7 (cp_loss=72) —
    # both opp inaccuracies that should fall through to "blunder"
    # category so R12 produces "Opponent's Be6 is a mistake. You
    # can play X to punish it."
    _dev_ok = _move_cpl < 30
    # Parth yellow-bucket (cp_loss 1-29 near-best gap): when the move is
    # a USER move with cp_loss < 30, route it to "good_move" so R15 can
    # produce a specific caption (develop / capture / central_break /
    # bishop_pair_trade) or fall through silent. The previous _is_user_best
    # gate (cp_loss==0 + played_is_best) covered only exact-best moves;
    # this extends positive-reinforcement coverage to near-best moves
    # (Nf6 cpl=6, c6 cpl=2, Qa5 cpl=5, Qd8 cpl=27 all fell into the
    # silent gap before — fb_deed013c3f35 / fb_b250249f7724 / fb_dc63587ede08
    # / fb_fa464cae3b84).
    if (
        _dev_ok
        and facts.get("phase") == "opening"
        and facts.get("moving_piece_type") in ("knight", "bishop")
        and facts.get("mover_is_user") is not True
    ):
        # Opp minor-piece development in opening with cpl < 30 -> R11 silent.
        # User moves with cpl < 30 fall through to good_move below.
        return {
            "category": "development",
            "ref_field": "moving_piece_type",
            "priority_level": 10,
        }

    # Priority 11: blunder — last-resort category that fills the silence
    # for any move whose engine evaluation calls it a mistake or worse.
    # All celebratory categories above are gated on cp_loss < the
    # MAX_CP_LOSS_FOR_TACTIC_CELEBRATION threshold, so anything that
    # reaches this point with cp_loss above that threshold is a real
    # blunder/mistake with no redeeming tactical or developmental story.
    # From d7ce40cf corpus this fills silences on:
    #   user side : #6 d3, #7 Nxd5, #9 Bg5, #17 a3, #19 Re7
    #   opp side  : #19 Rd8, #21 Rd8
    #
    # CORNER: when played_is_best == True and cp_loss is high, the
    # position was already lost and the player chose the best damage
    # control. Calling that a "blunder" lies. Forced-best category
    # below catches it BEFORE the blunder fallback fires.
    # v76 (2026-05-23): blunder category gate lowered 100 → 30 in
    # concert with R12_blunder.json's trigger gate lowering. The
    # forced_best CORNER (where the played move IS engine's #1 despite
    # high cp_loss — damage-control) keeps its higher threshold (100)
    # because it only makes sense when the player had no good option.
    if _move_cpl >= MAX_CP_LOSS_FOR_TACTIC_CELEBRATION:
        if facts.get("played_is_best"):
            return {
                "category": "forced_best",
                "ref_field": "played_is_best",
                "priority_level": 10,
            }
    if _move_cpl >= 30:
        return {
            "category": "blunder",
            "ref_field": "cp_loss",
            "priority_level": 11,
        }

    # Priority 12: good_move — user played a NEAR-BEST move in a
    # not-already-lost position. Originally gated tight (played_is_best
    # AND cp_loss==0 AND mover_is_user) — Mohit 2026-05-19. Yellow-
    # bucket re-probe 2026-05-28 found user moves with cp_loss 1-29 fell
    # in a silent gap (good_move requires ==0; blunder requires >=30).
    # Loosened to cp_loss < 30 + mover_is_user so R15 can fire its
    # SPECIFIC variants (develop / capture / central_break /
    # bishop_pair_trade) on near-best moves; R15's default "strongest
    # move here" still only renders when cp_loss == 0 (no overclaim on
    # non-exact-best). Per Parth fb_deed013c3f35 / fb_b250249f7724 /
    # fb_dc63587ede08 / fb_fa464cae3b84.
    if (
        _tactic_ok
        and (_move_cpl < 30)
        and facts.get("mover_is_user") is True
    ):
        return {
            "category": "good_move",
            "ref_field": "cp_loss",
            "priority_level": 12,
        }

    return None


def _queen_sortie_evidence(
    board_before: chess.Board,
    played_move: chess.Move,
    move_history_san: List[str],
    full_move_number: int,
) -> Optional[Dict[str, Any]]:
    """Evidence dict for early queen sorties — when a queen moves out
    in the opening before sufficient minor-piece development.

    Returns None when the move isn't a queen move, or when the position
    is past the opening phase (move_number > 10), or when adequate
    minor pieces are already developed.

    Per user feedback (2026-05-11): emit EVIDENCE, not a boolean
    judgment. Numbers the renderer can use to decide phrasing.
    """
    moving_piece = board_before.piece_at(played_move.from_square)
    if not moving_piece or moving_piece.piece_type != chess.QUEEN:
        return None
    if full_move_number > 10:
        return None

    queen_color = moving_piece.color
    # Count minor pieces (knight + bishop) of this color OFF their starting squares.
    # python-chess starting bitboards:
    if queen_color == chess.WHITE:
        starting_knights = {chess.B1, chess.G1}
        starting_bishops = {chess.C1, chess.F1}
    else:
        starting_knights = {chess.B8, chess.G8}
        starting_bishops = {chess.C8, chess.F8}

    developed_minor = 0
    for sq in board_before.pieces(chess.KNIGHT, queen_color):
        if sq not in starting_knights:
            developed_minor += 1
    for sq in board_before.pieces(chess.BISHOP, queen_color):
        if sq not in starting_bishops:
            developed_minor += 1

    # Count how many queen moves of this color have happened in history.
    queen_moves_so_far = 0
    for idx, san in enumerate(move_history_san):
        # White moves are even-indexed (0, 2, 4...), black are odd-indexed.
        is_white_move = (idx % 2 == 0)
        if is_white_move != (queen_color == chess.WHITE):
            continue
        if san.startswith("Q"):
            queen_moves_so_far += 1
    # The current move counts as the next queen move (about to be played).
    queen_move_index = queen_moves_so_far + 1

    return {
        "piece_color": "white" if queen_color == chess.WHITE else "black",
        "from_square": chess.square_name(played_move.from_square),
        "to_square": chess.square_name(played_move.to_square),
        "full_move_number": full_move_number,
        "minor_pieces_developed": developed_minor,
        "queen_move_index_in_opening": queen_move_index,
    }


def _is_forced_recapture(board_before: chess.Board, played_move: chess.Move) -> bool:
    """A move is a 'forced recapture' if and only if:
      - The previous move was a capture into prev.to_square
      - The played move captures on that same square
      - There is LITERALLY ONLY ONE legal move in the pre-move position
        (the strict definition where R07's "only move" caption is true).

    Pre-2026-05-13 implementation used a soft criterion ("did we
    recapture on the same square?") which fired "only move" on
    positions with many legal alternatives. User-flagged bugs:
      fb_0bc718b251da (Qxc4) — "not the only move"
      fb_ee278d250e5c (dxe5) — alternatives like f6-fork avoidance
      fb_f49d896177d8 (exd5) — "this is not the only move. White can
                                capture on d5 or play e5 or just ignore"
    Tightened to len(legal_moves)==1 so the caption is accurate.

    This silences R07 on most recaptures (since chess positions rarely
    have only one legal move). Those fall through to R08 (material gain)
    or R12 (mistake/blunder) which frame correctly.
    """
    if not played_move or not board_before.move_stack:
        return False
    prev = board_before.peek()
    if not prev or prev.to_square is None:
        return False
    landing_piece = board_before.piece_at(prev.to_square)
    if not landing_piece:
        return False
    if landing_piece.color == board_before.turn:
        return False
    if played_move.to_square != prev.to_square or not board_before.is_capture(played_move):
        return False
    # Strict "only move" check — what the R07 caption actually claims.
    return board_before.legal_moves.count() == 1


# ────────────────────────────────────────────────────────────────────
# Principle detectors (the teaching layer)
#
# Each detector is a pure function of (facts, board_before) that returns
# an evidence dict if the principle matches, or None otherwise. Detectors
# are NEVER aware of game state ("has this fired before this game?") —
# that's the V5 wiring layer's job. They just answer "would this
# principle fire on THIS move in THIS position?"
#
# Per memory rule feedback_design_clean_code_leaky.md:
#   - Detectors ship ONE AT A TIME, each with a corpus audit before the next
#   - Edge cases enumerated at the top of every detector docstring
#   - Real-corpus tests (not synthetic) before commit
#
# Catalog is in services/caption_principles.py — every principle_id
# returned here must exist in that file.
# ────────────────────────────────────────────────────────────────────


def _principle_engine_endorsement(
    aligned_moves: List[str],
    best_move_san: Optional[str],
) -> str:
    """Compare engine's #1 to the principle-aligned move set.

    Returns:
      "best"    — engine's #1 IS one of the aligned moves (strong claim)
      "absent"  — engine prefers a non-aligned move (long-term principle)

    Note: tier "top_n" (aligned move in engine top-3 PV) is documented in
    caption_principles.py for future multi-PV support. V5 currently
    ships single-line PV only, so this function returns binary
    best/absent. Once multi-PV lands, add a top_n branch here without
    touching detectors.
    """
    if not best_move_san or not aligned_moves:
        return "absent"
    best_norm = _normalize_san(best_move_san)
    for am in aligned_moves:
        if _normalize_san(am) == best_norm:
            return "best"
    return "absent"


def _developing_minor_moves(
    board_before: chess.Board,
    color: chess.Color,
) -> List[str]:
    """All legal moves that develop a knight or bishop from its starting
    square. Used by opening principles whose aligned_moves spec is
    "any minor-piece development."

    Edge cases handled:
      - Already-developed minors are skipped (only starting-square pieces)
      - Returns SAN strings, normalised (no annotation suffixes)
      - Returns [] if no developing moves are legal in this position
    """
    if color == chess.WHITE:
        starting_knights = {chess.B1, chess.G1}
        starting_bishops = {chess.C1, chess.F1}
    else:
        starting_knights = {chess.B8, chess.G8}
        starting_bishops = {chess.C8, chess.F8}

    out: List[str] = []
    for move in board_before.legal_moves:
        piece = board_before.piece_at(move.from_square)
        if not piece or piece.color != color:
            continue
        if piece.piece_type == chess.KNIGHT and move.from_square in starting_knights:
            out.append(_normalize_san(board_before.san(move)))
        elif piece.piece_type == chess.BISHOP and move.from_square in starting_bishops:
            out.append(_normalize_san(board_before.san(move)))
    return out


# ── Detector #1: OP_QUEEN_OUT_EARLY ─────────────────────────────────
#
# Edge cases enumerated:
#   1. Queen recaptures (e.g. Qxe2+) — `queen_sortie_evidence` returns
#      None because we're past move 10 in most of these cases; if not,
#      cp_loss_strict filters (recaptures rarely cost ≥30 cp).
#   2. Queen check-blocks (Qe2 to block check) — same as above; the
#      cp_loss filter catches these because forced moves have cp_loss ~0.
#   3. Move 1-2 queen moves (e.g. 1.Qh5 or 2.Qf3) — fire correctly;
#      these are textbook queen-sortie cases.
#   4. Position with castling rights already lost — still fires; the
#      principle is about development order, not castling specifically.
#   5. Endgame queen moves — phase_in_scope gates to opening only;
#      queen_sortie_evidence also caps at full_move_number ≤ 10.
#   6. Aligned-moves empty (no minor pieces left to develop) — endorsement
#      becomes "absent" automatically; principle still fires with the
#      cue_absent tone.
def _p_op_queen_out_early(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Detector for OP_QUEEN_OUT_EARLY.

    Fires when:
      - Played move is a queen move
      - Position is in opening phase (full_move_number ≤ 10)
      - queen_sortie_evidence is populated (already enforces #1, #2 above)
      - cp_loss ≥ 30 (engine confirms the move is suboptimal)

    Returns evidence dict or None.
    """
    if facts.get("moving_piece_type") != "queen":
        return None
    sortie = facts.get("queen_sortie_evidence")
    if not sortie:
        return None
    if facts.get("phase") != "opening":
        return None
    # gate_policy from caption_principles.py:
    #   "endorsement_preferred + cp_loss_strict"
    # cp_loss_strict applies regardless of endorsement.
    if (facts.get("cp_loss") or 0) < 30:
        return None

    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    # v91 (2026-05-25): mirror the v81 OP_FINISH_DEVELOPMENT fix.
    # Parth flagged Qd8 m5 (queen RETREAT from d5 back to d8 after
    # being chased) firing this principle with the cue "Bringing the
    # queen out early — develop a minor piece first. Queens out early
    # get chased and lose tempo." That's exactly backwards on a
    # retreat — the queen is going BACK to home, not coming out.
    # Per [[fix-framing-not-detection]], silence the principle for
    # retreats rather than rewriting the cue (the cue is correct for
    # genuine sorties). queen_sortie_evidence is computed for ANY
    # queen move in the opening; gate the principle on the queen
    # actually LEAVING her home square.
    home_square = "d1" if own_color == chess.WHITE else "d8"
    if sortie.get("from_square") != home_square:
        return None
    aligned = _developing_minor_moves(board_before, own_color)
    endorsement = _principle_engine_endorsement(aligned, facts.get("best_move_san"))

    return {
        "principle_id": "OP_QUEEN_OUT_EARLY",
        "evidence": {
            "queen_from": sortie.get("from_square"),
            "queen_to": sortie.get("to_square"),
            "queen_move_index_in_opening": sortie.get("queen_move_index_in_opening"),
            "minor_pieces_developed": sortie.get("minor_pieces_developed"),
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": aligned[:5],
    }


# ── Detector #2: TAC_FORK_PATTERN ───────────────────────────────────
#
# Edge cases enumerated:
#   1. Multi-target shape evidence already filters pawn-only forks
#      into a different render template at the rule layer, but here
#      we surface the principle if ANY multi_target shape exists with
#      at least one target valued ≥ knight (300 cp). Pure pawn-pawn
#      forks don't fire (catches "Rc7 attacks two pawns" cases).
#   2. cp_loss gate: principle fires on a TACTIC the user found, so
#      cp_loss is expected to be LOW (engine endorses). gate_policy
#      "endorsement_required" enforces this implicitly.
#   3. Mover_is_user — fork principles fire for either side; the cue
#      branches at render time on perspective. Detector is symmetric.
def _fork_is_unanswerable(
    board_before: chess.Board,
    played_san: str,
    shape: Dict[str, Any],
) -> Optional[bool]:
    """Can the opponent rescue every forked target with a single move?

    A fork caption promises the student something specific and checkable:
    you are attacking two things at once, and they cannot save both. That
    promise is a fact about the board, not a matter of judgement, so it is
    worth testing before we say it. Play the move, then try every legal
    reply. If any single reply leaves nothing winnable, the fork did not
    deliver what the caption claims and we should say something else.

    A target counts as rescued when it has moved, been captured, or become
    defended well enough that taking it loses material. SEE is used rather
    than a raw attacker count because it uses the cheapest LEGAL attacker,
    so a pinned attacker cannot fake a threat.

    The enemy king is excluded from the winnable count: it is a forced
    target, never material. A royal fork still passes here on the strength
    of its other target, which is exactly why it works -- the king must
    move, and the other piece is still hanging afterwards.

    Returns None when the shape cannot be evaluated.
    """
    all_targets = shape.get("attacked_targets") or []
    if len(all_targets) < 2:
        return None
    winnable = [t for t in all_targets if not t.get("is_forced")]
    if not winnable:
        return None
    try:
        after_fork = board_before.copy()
        after_fork.push(after_fork.parse_san(played_san))
    except Exception:  # noqa: BLE001
        return None

    forker = not after_fork.turn  # the side that just moved
    squares = []
    for t in winnable:
        try:
            squares.append(chess.parse_square(str(t.get("square"))))
        except (ValueError, TypeError):
            return None

    for reply in after_fork.legal_moves:
        probe = after_fork.copy()
        probe.push(reply)
        # Material the forker can take immediately, anywhere on the board --
        # NOT only on the two squares the fork started on. Checking just those
        # squares scores a rescue whenever a target steps away, including when
        # it steps somewhere worse. The case that exposed it: Be6+ forking the
        # king and the queen, met by Qxe6. The queen has left f5, so a
        # squares-only check calls it saved; in fact Qb3xe6 recaptures down the
        # diagonal the bishop just vacated and wins the queen for a bishop.
        best_gain = 0
        for follow in probe.legal_moves:
            if not probe.is_capture(follow):
                continue
            gain = static_exchange_eval(probe, follow.to_square, forker)
            if gain > best_gain:
                best_gain = gain
        if best_gain <= 0:
            return False  # this one reply left nothing to win
    return True


def _p_tac_fork_pattern(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when the played move creates a multi-target attack with at
    least one target valued ≥ knight, AND the engine endorses the move,
    AND the opponent cannot rescue every target with one reply."""
    # Promotion policy comes from the shared predicate — this used to inline its
    # own `any(value_cp >= 300)`, a second copy of the threshold that could drift
    # from is_named_fork(). Falls back to filtering the raw list so the helper
    # still works when handed a facts dict built before the view existed.
    shapes = facts.get("named_fork_evidence")
    if shapes is None:
        shapes = named_fork_shapes(facts.get("multi_target_attack_evidence"))
    if not shapes:
        return None
    shape = shapes[0]
    # endorsement_required: only fire when engine endorses the move
    # itself. Since the played move IS what created the fork, the
    # engine's #1 should match played_san for the principle to apply.
    played = _normalize_san(facts.get("played_san") or "")
    best = _normalize_san(facts.get("best_move_san") or "")
    endorsement = "best" if (played and best and played == best) else "absent"
    if endorsement == "absent":
        return None

    # The targets live on the shape as `attacked_targets`. This block read a
    # bare `targets` that was never assigned, so every fork raised NameError
    # and _principles_violated swallowed it -- a crash and a clean no-fire are
    # indistinguishable through a bare `except Exception`. Measured on the
    # corpus 2026-09-24: 60 of 60 positions where a named fork existed and the
    # engine endorsed the move raised, 0 returned None. The detector had never
    # produced a caption in its life.
    targets = shape.get("attacked_targets") or []

    # And do not promise what the board does not deliver: if one reply saves
    # every target, this is a double attack that goes nowhere, not a fork.
    if _fork_is_unanswerable(board_before, played, shape) is not True:
        return None

    return {
        "principle_id": "TAC_FORK_PATTERN",
        "evidence": {
            "attacker_square": shape.get("attacker_square"),
            "attacker_piece_type": shape.get("attacker_piece_type"),
            "targets": [
                {"square": t.get("square"), "piece_type": t.get("piece_type")}
                for t in targets[:2]
            ],
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": [played],
    }


# ── Detector #3: TAC_PIN_PATTERN ────────────────────────────────────
#
# Edge cases enumerated:
#   1. Pawn-front pins already filtered by aligned_pieces_evidence
#      (bend #8 — pawn pinned against queen is geometric but trivial,
#      excluded unless rear is king).
#   2. Rear must be at least rook value (already gated in
#      MIN_ALIGNED_REAR_VALUE_CP); also requires engine endorses move.
#   3. front_value_vs_rear "higher" reads as skewer at render time;
#      here both pin AND skewer fire under the same principle for the
#      teaching layer (the catalog uses TAC_PIN_PATTERN broadly).
def _p_tac_pin_pattern(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when the played move creates a pin/skewer alignment with a
    rear piece worth at least a rook AND the front piece is not a pawn
    (unless rear is king), AND the engine endorses the move."""
    shapes = facts.get("aligned_pieces_evidence") or []
    # Apply the filter, with rear-is-king exemption added 2026-05-18.
    # Previously this filter excluded king-rear shapes because the king's
    # PIECE_VALUE_CP is 0 (SEE-capped) and 0 < MIN_ALIGNED_REAR_VALUE_CP (500).
    # That excluded the MOST COMMON pin a 1200 ever sees — Ruy Lopez Bb5
    # pinning c6 knight to e8 king (the absolute pin, where the front
    # piece is LITERALLY illegal to move). Self-audit 2026-05-18 caught
    # this when coach-move teaching wouldn't fire on Bb5.
    # Symmetric with the R03 renderer fix (caption_rules.py 2349b2d2).
    relevant = []
    for s in shapes:
        is_king_rear = s.get("rear_is_king", False)
        if not is_king_rear and s.get("rear_piece_value_cp", 0) < 500:
            continue
        if s.get("front_piece_type") == "pawn" and not is_king_rear:
            continue
        relevant.append(s)
    if not relevant:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    best = _normalize_san(facts.get("best_move_san") or "")
    endorsement = "best" if (played and best and played == best) else "absent"
    if endorsement == "absent":
        return None
    shape = max(relevant, key=lambda s: s.get("rear_piece_value_cp", 0))
    return {
        "principle_id": "TAC_PIN_PATTERN",
        "evidence": {
            "attacker_square": shape.get("attacker_square"),
            "front_piece_type": shape.get("front_piece_type"),
            "front_square": shape.get("front_piece_square"),
            "rear_piece_type": shape.get("rear_piece_type"),
            "rear_square": shape.get("rear_piece_square"),
            "rear_is_king": shape.get("rear_is_king", False),
            "front_is_king": shape.get("front_is_king", False),
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": [played],
    }


# ── Detector #4: TAC_DISCOVERED_PATTERN ─────────────────────────────
#
# Edge cases enumerated:
#   1. Mutual-line discoveries already filtered by bend #4 SEE gate —
#      false discoveries where opp captures the slider first are gone.
#   2. Ray-before-from_sq must be clear (bend #4 fix from feedback
#      fb_a6f596afbba0) — blocked lines don't emit evidence.
#   3. Endorsement_required — only fire when engine's #1 IS the move
#      that uncovers.
def _p_tac_discovered_pattern(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when the played move uncovers a slider attack on an enemy
    piece AND the engine endorses the move."""
    evs = facts.get("discovered_attack_evidence") or []
    if not evs:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    best = _normalize_san(facts.get("best_move_san") or "")
    endorsement = "best" if (played and best and played == best) else "absent"
    if endorsement == "absent":
        return None
    # 2026-05-25: require the discovered target to be a non-pawn piece
    # (≥knight). Mohit caught m7 e5 (central pawn push, cp_loss=10) firing
    # this principle because the e7→e5 push uncovered the f8 bishop's
    # f8-a3 diagonal onto a3 (a white pawn). Geometrically a "discovered
    # attack," tactically meaningless — it's just a classical opening
    # pawn push, and the cue ("Play this immediately") talks like a
    # tactic was found. Mirrors the TAC_FORK_PATTERN gate that already
    # excludes pawn-only forks (target value_cp ≥ 300). For discovered
    # attacks the relevant target is a real piece the slider can win.
    evs_nonpawn = [e for e in evs if (e.get("target_piece_type") or "") != "pawn"]
    if not evs_nonpawn:
        return None
    ev0 = evs_nonpawn[0]
    return {
        "principle_id": "TAC_DISCOVERED_PATTERN",
        "evidence": {
            "slider_square": ev0.get("discovered_attacker_square"),
            "slider_piece_type": ev0.get("discovered_attacker_piece_type"),
            "moved_from": ev0.get("moved_piece_from_square"),
            "target_square": ev0.get("target_square"),
            "target_piece_type": ev0.get("target_piece_type"),
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": [played],
    }


# ── Detector #5: TAC_HANGING_PIECE ──────────────────────────────────
#
# Edge cases enumerated:
#   1. PRIMARY trigger: is_exchange_losing — the played move puts the
#      moving piece on a square where opponent's SEE is positive (more
#      attackers than defenders). Most common 600–1200 mistake.
#   2. SECONDARY trigger: pieces_now_undefended — the played move
#      removed a defender from another own piece, leaving it hanging.
#   3. Both gated by cp_loss ≥ 30 (engine confirms the move is bad).
#      Without this gate, intentional sacrifices and even trades fire.
#   4. endorsement_required: engine's #1 must DIFFER from played
#      (because the played move IS the hanging move; an aligned move
#      is any other safe move).
def _p_tac_hanging_piece(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when the played move hangs a piece — either the moving
    piece lands on a losing-exchange square OR the move strips a
    defender off another own piece, leaving it attacked with no
    defender. cp_loss ≥ 30 confirms engine disagreement.
    """
    if (facts.get("cp_loss") or 0) < 30:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    best = _normalize_san(facts.get("best_move_san") or "")
    # endorsement_required: engine's #1 must differ from played
    if not (best and played != best):
        return None

    # The hanging piece always belongs to the side that just moved.
    # Capture whether that side is the user (vs the opponent) so the
    # resolver detail + cue can render "your" vs "their" correctly.
    # Parth fb_b31dacc286bf (2026-05-17): the resolver_detail used
    # `owner == "user"` but evidence stored actual color ("black"),
    # so all captions read "their piece" even when the user hung
    # their own knight.
    mover_is_user = facts.get("mover_is_user")

    # PRIMARY: moving piece itself lands on losing-exchange square.
    if facts.get("is_exchange_losing"):
        loss = facts.get("exchange_loss_cp", 0) or 0
        return {
            "principle_id": "TAC_HANGING_PIECE",
            "evidence": {
                "hanging_piece_square": facts.get("target_square"),
                "hanging_piece_type": facts.get("moving_piece_type"),
                "piece_color": facts.get("moving_piece_color"),
                "mover_is_user": mover_is_user,
                "exchange_loss_cp": loss,
                "trigger": "moved_into_hanging_square",
            },
            "engine_endorsement": "best",
            "aligned_moves_offered": [best],
        }

    # SECONDARY: another own piece lost a defender and is now hanging.
    pieces = facts.get("pieces_now_undefended") or []
    hanging = [p for p in pieces if p.get("now_attacked") and p.get("is_now_hanging")]
    if not hanging:
        return None
    worst = max(
        hanging,
        key=lambda p: p.get("piece_value_cp", 0)
            if isinstance(p.get("piece_value_cp"), int) else 0
    )
    return {
        "principle_id": "TAC_HANGING_PIECE",
        "evidence": {
            "hanging_piece_square": worst.get("square"),
            "hanging_piece_type": worst.get("piece_type"),
            "piece_color": worst.get("piece_color"),
            "mover_is_user": mover_is_user,
            "trigger": "lost_defender",
            # The piece (and from-square) the played move took away from
            # defending. Surfaced so R12_blunder can compose the
            # "you moved your {piece} away from defending {square}" lead
            # clause that pairs with the better-move why_clause. Mohit
            # 2026-05-25: a 1200's mistake-of-the-move IS the act of
            # removing the defender — caption must say WHY the move was
            # wrong, not just what was better.
            "lost_defender_piece": worst.get("lost_defender_piece"),
            "lost_defender_square": worst.get("lost_defender_square"),
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best],
    }


def _lost_defender_lead(
    board_before: chess.Board,
    played_san: Optional[str],
    evidence: Dict[str, Any],
) -> str:
    """How the move played left a piece with nobody defending it.

    The piece that stopped defending is not always the piece that moved: a
    pawn pushed to d5 cuts the queen on a5 off from e5. That card used to say
    "d5 was a mistake - you moved your queen away from defending e5".
    """
    guard, target = evidence.get("lost_defender_square"), evidence.get("hanging_piece_square")
    name = evidence.get("lost_defender_piece")
    if not (guard and target and name):
        return ""
    try:
        move = board_before.parse_san(str(played_san))
    except ValueError:
        return ""
    if chess.parse_square(guard) == move.from_square or board_before.is_castling(move):
        return f"you moved your {name} away from defending {target}"
    if move.to_square in chess.SquareSet.between(
            chess.parse_square(guard), chess.parse_square(target)):
        return f"it blocks your {name} from defending {target}"
    return ""


# ── Detector #6: OP_KNIGHT_ON_RIM ───────────────────────────────────
#
# Edge cases enumerated:
#   1. Only triggers in opening phase.
#   2. Only triggers on a knight move TO an a- or h-file square.
#   3. Only when the knight came FROM a starting square (so this is the
#      knight's first developing move) — re-routing an already-developed
#      knight to the rim isn't a "developmental sin," it's a regrouping
#      choice.
#   4. cp_loss_strict (≥30): engine confirms the rim move is bad.
def _p_op_knight_on_rim(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when a knight develops to the a or h file in opening."""
    if facts.get("phase") != "opening":
        return None
    if facts.get("moving_piece_type") != "knight":
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    target = facts.get("target_square") or ""
    if not target or target[0] not in ("a", "h"):
        return None
    # Only fire when the knight came from a starting square (development,
    # not regrouping).
    from_sq = facts.get("from_square") or ""
    own_color_str = facts.get("moving_piece_color")
    starting = {"b1", "g1"} if own_color_str == "white" else {"b8", "g8"}
    if from_sq not in starting:
        return None
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    aligned = _developing_minor_moves(board_before, own_color)
    # Filter to non-rim targets
    aligned = [m for m in aligned if not (len(m) >= 2 and m[-2] in ("a", "h"))]
    endorsement = _principle_engine_endorsement(aligned, facts.get("best_move_san"))
    return {
        "principle_id": "OP_KNIGHT_ON_RIM",
        "evidence": {
            "knight_from": from_sq,
            "knight_to": target,
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": aligned[:5],
    }


# ── Detector #7: OP_SAME_PIECE_TWICE ────────────────────────────────
#
# Edge cases enumerated:
#   1. Captures don't count (capture buys back a tempo by winning
#      something — we don't penalise the second move of a piece if it
#      captures).
#   2. Checks don't count (forcing moves serve a different purpose).
#   3. Only triggers when there's a previously-moved own piece of
#      the SAME piece type. Tracked by walking move_history_san.
#   4. cp_loss_strict (≥30).
_HOME_SQUARES = {
    chess.WHITE: ((chess.B1, chess.KNIGHT), (chess.G1, chess.KNIGHT),
                  (chess.C1, chess.BISHOP), (chess.F1, chess.BISHOP),
                  (chess.A1, chess.ROOK), (chess.H1, chess.ROOK),
                  (chess.D1, chess.QUEEN)),
    chess.BLACK: ((chess.B8, chess.KNIGHT), (chess.G8, chess.KNIGHT),
                  (chess.C8, chess.BISHOP), (chess.F8, chess.BISHOP),
                  (chess.A8, chess.ROOK), (chess.H8, chess.ROOK),
                  (chess.D8, chess.QUEEN)),
}


def pieces_still_at_home(board: chess.Board, colour: chess.Color) -> int:
    """How many of this side's pieces have never left their starting square.

    The literal subject of the OP_SAME_PIECE_TWICE caption: "Multiple pieces
    are still on their starting squares." Pawns are excluded -- a pawn on its
    start square is normal, not undeveloped.
    """
    return sum(1 for sq, pt in _HOME_SQUARES[colour]
               if (board.piece_at(sq) is not None
                   and board.piece_at(sq).color == colour
                   and board.piece_at(sq).piece_type == pt))


# ── Promise checks ──────────────────────────────────────────────────
#
# Each of these answers one caption's literal claim as a fact about the
# board, so a principle can be stopped from saying something the position
# does not support. Measured 2026-09-24 over 393 games replayed from PGN.
# Every check was also run against every position in the corpus, not only
# the fires, because a check that cannot return False scores a perfect
# record and means nothing -- that is how an earlier "loose piece exists
# somewhere" check passed at 0% false while being true almost everywhere.


def count_attacked_pieces(board: chess.Board, colour: chess.Color) -> int:
    """How many of this side's PIECES (never pawns) an enemy attacks.

    The subject of "Multiple pieces attacked - handle the worst one first".
    """
    n = 0
    for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        for sq in board.pieces(pt, colour):
            if board.attackers(not colour, sq):
                n += 1
    return n


def move_shuts_in_own_bishop(board: chess.Board, move: chess.Move) -> bool:
    """Does this pawn move reduce one of the mover's own bishops' scope?

    Per bishop, never summed. d2-d3 shuts in a bishop on c4 while freeing the
    one on c1, so a total across both bishops can RISE on exactly the move the
    caption is complaining about.
    """
    if board.piece_type_at(move.from_square) != chess.PAWN:
        return False
    colour = board.turn
    after = board.copy()
    after.push(move)
    for bsq in board.pieces(chess.BISHOP, colour):
        if after.piece_at(bsq) is None:
            continue
        if len(after.attacks(bsq)) < len(board.attacks(bsq)):
            return True
    return False


def pawn_move_contacts_enemy_pawns(board: chess.Board, move: chess.Move) -> bool:
    """Is this pawn advance a real break -- does it touch their pawn chain?

    A break is met by a pawn capture or attacks a pawn. An advance into empty
    space gains room but opens no line, so "the pawn break opens the line" is
    not true of it.
    """
    if board.piece_type_at(move.from_square) != chess.PAWN:
        return False
    if board.is_capture(move):
        return True
    them = not board.turn
    probe = board.copy()
    probe.push(move)
    for reply in probe.legal_moves:
        if (reply.to_square == move.to_square
                and probe.piece_type_at(reply.from_square) == chess.PAWN):
            return True
    for sq in board.attacks(move.to_square):
        p = board.piece_at(sq)
        if p is not None and p.piece_type == chess.PAWN and p.color == them:
            return True
    return False


def _king_steps_toward_centre(move: chess.Move) -> bool:
    """Does this king move actually get closer to the middle of the board?

    Distance to the centre point (between d4/e4/d5/e5), so a move is judged
    by where it ends up rather than by which rank it left.
    """
    def _d(sq: int) -> float:
        return (abs(chess.square_file(sq) - 3.5)
                + abs(chess.square_rank(sq) - 3.5))

    return _d(move.to_square) < _d(move.from_square)


def pawn_push_near_uncastled_king(board: chess.Board, move: chess.Move) -> bool:
    """'Pushing pawns near your king BEFORE CASTLING.'

    A king that has already castled, or lost its rights, cannot act on that
    advice -- the premise of the sentence is false. Same shape as the
    DEF_WALK_KING bug: a gate satisfied by the good outcome as well as the bad.
    """
    colour = board.turn
    if not board.has_castling_rights(colour):
        return False
    if board.piece_type_at(move.from_square) != chess.PAWN:
        return False
    ksq = board.king(colour)
    if ksq is None:
        return False
    return abs(chess.square_file(move.from_square) - chess.square_file(ksq)) <= 2


def _p_op_same_piece_twice(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when the player moves a piece type they already moved in
    the opening — not a capture, not a check, and engine confirms
    suboptimal."""
    if facts.get("phase") != "opening":
        return None
    if facts.get("is_capture") or facts.get("is_check"):
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    moving_piece_type = facts.get("moving_piece_type")
    if not moving_piece_type:
        return None
    # Don't count pawn moves toward "same piece twice" — that's
    # covered by OP_PAWN_HEAVY.
    if moving_piece_type == "pawn":
        return None
    own_color_str = facts.get("moving_piece_color")
    own_is_white = (own_color_str == "white")
    # Walk own moves in history (own moves are at even/odd ply by color).
    history = facts.get("pv_after_played")  # not what we want
    # Actually pull move_history from facts. We stored move_index;
    # rebuild own history from board_before.move_stack.
    own_moves_history: List[chess.Move] = []
    for i, m in enumerate(board_before.move_stack):
        # First move (i=0) is white; even i = white moves, odd = black
        move_color = chess.WHITE if (i % 2 == 0) else chess.BLACK
        if move_color == (chess.WHITE if own_is_white else chess.BLACK):
            own_moves_history.append(m)
    # Look for a prior own move with the same piece type to a square
    # other than this one's from_square.
    moved_piece_chess_type = {
        "pawn": chess.PAWN, "knight": chess.KNIGHT, "bishop": chess.BISHOP,
        "rook": chess.ROOK, "queen": chess.QUEEN, "king": chess.KING,
    }.get(moving_piece_type)
    if moved_piece_chess_type is None:
        return None
    # Track every destination square that an own piece of this type
    # has reached. The principle fires only when the played move's
    # from_square is one of those destinations — meaning we're moving
    # an already-moved piece again (the SAME piece, even after
    # transposition). Walking the full move stack handles cases like
    # "knight moved a3 to c2 to d4" where the most-recent destination
    # changes; we want the union of all known destinations for this
    # piece type.
    prior_destinations: set = set()
    replay = chess.Board()
    for orig_idx, m in enumerate(board_before.move_stack):
        piece_at_from = replay.piece_at(m.from_square)
        piece_type_moved = piece_at_from.piece_type if piece_at_from else None
        replay.push(m)
        move_color = chess.WHITE if (orig_idx % 2 == 0) else chess.BLACK
        own_match = move_color == (chess.WHITE if own_is_white else chess.BLACK)
        if own_match and piece_type_moved == moved_piece_chess_type:
            # Remove the source from tracking — that square is no longer
            # this piece's location. Add the destination.
            prior_destinations.discard(m.from_square)
            prior_destinations.add(m.to_square)
    # v91 (2026-05-25) — Parth fb_441026e27b10. Previously this detector
    # fired on "any same-type-twice case" (the v1 comment), which caught
    # Bd7 (c8-bishop's FIRST move) as the second-bishop move while the
    # c5-bishop had already moved. Result: principle fired with the cue
    # "This move solves a specific threat. As a default..." on a clean
    # first-bishop-move. Tighten: require played_move's from_square to
    # be one of the prior destinations — i.e., we're moving an
    # already-moved piece, not a fresh same-type piece.
    played_from_san = facts.get("from_square")
    if played_from_san:
        try:
            played_from_sq = chess.parse_square(played_from_san)
        except Exception:
            played_from_sq = None
    else:
        played_from_sq = None
    if played_from_sq is None or played_from_sq not in prior_destinations:
        return None
    # Track for evidence (most-recent destination = where this piece
    # was about to be re-moved from).
    prior_same_type_to: Optional[int] = played_from_sq
    own_color = chess.WHITE if own_is_white else chess.BLACK
    aligned = _developing_minor_moves(board_before, own_color)
    # Filter: aligned moves should be of OTHER piece types (not the
    # type we already moved).
    aligned_other_types = []
    for san in aligned:
        # Quick check: knight SAN starts with N, bishop with B.
        if moving_piece_type == "knight" and san.startswith("N"):
            continue
        if moving_piece_type == "bishop" and san.startswith("B"):
            continue
        aligned_other_types.append(san)
    endorsement = _principle_engine_endorsement(aligned_other_types, facts.get("best_move_san"))
    # The caption says "Multiple pieces are still on their starting squares",
    # so require that to be true. Measured over 490 replayed games: 13.4% of
    # fires had fewer than two pieces at home (8.8% had exactly one, 4.6%
    # none), i.e. the player had in fact developed and the stated reason was
    # false. Re-moving a piece may still cost tempo there, but that is a
    # different lesson and needs different words.
    #
    # Distribution of pieces-at-home across all fires, before this cut:
    #   0:4.6%  1:8.8%  2:19.4%  3:23.3%  4:25.0%  5:13.2%  6:5.7%
    if pieces_still_at_home(board_before, board_before.turn) < 2:
        return None

    return {
        "principle_id": "OP_SAME_PIECE_TWICE",
        "evidence": {
            "piece_type": moving_piece_type,
            "first_move_to_square": chess.square_name(prior_same_type_to),
            "this_move_from": facts.get("from_square"),
            "this_move_to": facts.get("target_square"),
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": aligned_other_types[:5],
    }


# ── Detector #8: OP_NOT_CASTLED ─────────────────────────────────────
#
# Edge cases enumerated:
#   1. State-entry match: only fires the first move that full_move ≥ 13
#      AND king on starting square AND castling rights still held AND
#      played move isn't castling. Suppression (once_per_state_entry)
#      handled at V5 wiring layer; detector fires every match.
#   2. No castling rights: principle moot, don't fire.
#   3. King already moved (off starting square): principle moot.
#   4. gate_policy endorsement_preferred — fires with cue_absent when
#      engine prefers something other than castling.
def _p_op_not_castled(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when full_move ≥ 13, king is still on its starting square,
    castling rights still held, played move isn't castling."""
    full_move = facts.get("full_move_number") or 0
    if full_move < 13:
        return None
    if facts.get("is_castling"):
        return None
    own_color_str = facts.get("moving_piece_color")
    own_is_white = (own_color_str == "white")
    own_color = chess.WHITE if own_is_white else chess.BLACK
    king_start = chess.E1 if own_is_white else chess.E8
    king_square = board_before.king(own_color)
    if king_square != king_start:
        return None
    if not (board_before.has_kingside_castling_rights(own_color)
            or board_before.has_queenside_castling_rights(own_color)):
        return None
    # Compute legal castling moves as aligned moves.
    aligned: List[str] = []
    for move in board_before.legal_moves:
        if board_before.is_castling(move):
            aligned.append(_normalize_san(board_before.san(move)))
    endorsement = _principle_engine_endorsement(aligned, facts.get("best_move_san"))
    return {
        "principle_id": "OP_NOT_CASTLED",
        "evidence": {
            "king_square": chess.square_name(king_start),
            "full_move_number": full_move,
            "has_kingside_rights": board_before.has_kingside_castling_rights(own_color),
            "has_queenside_rights": board_before.has_queenside_castling_rights(own_color),
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": aligned,
    }


# ── Detector #9: OP_PAWN_HEAVY ──────────────────────────────────────
#
# Edge cases enumerated:
#   1. Only triggers in opening phase.
#   2. Only triggers on pawn moves (this move adds to pawn count).
#   3. Threshold: ≥3 OWN pawn moves in the first 6 own moves means
#      the player has spent too much opening time pushing pawns
#      (typical 600–1200 misallocation).
#   4. Captures count as pawn moves (they spend a tempo too).
#   5. cp_loss_strict (≥30).
def _p_op_pawn_heavy(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when player has played ≥3 pawn moves in their first 6
    own opening moves (including this one) AND engine disagrees."""
    if facts.get("phase") != "opening":
        return None
    if facts.get("moving_piece_type") != "pawn":
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    own_color_str = facts.get("moving_piece_color")
    own_is_white = (own_color_str == "white")
    # Count own pawn moves in history INCLUDING this move.
    replay = chess.Board()
    own_move_count = 0
    own_pawn_count = 0
    for i, m in enumerate(board_before.move_stack):
        move_color = chess.WHITE if (i % 2 == 0) else chess.BLACK
        if move_color == (chess.WHITE if own_is_white else chess.BLACK):
            own_move_count += 1
            piece = replay.piece_at(m.from_square)
            if piece and piece.piece_type == chess.PAWN:
                own_pawn_count += 1
        replay.push(m)
    own_move_count += 1  # the current move
    own_pawn_count += 1  # the current move is a pawn move (per guard above)
    if own_move_count > 6:
        return None  # only the early opening window matters
    if own_pawn_count < 3:
        return None
    own_color = chess.WHITE if own_is_white else chess.BLACK
    aligned = _developing_minor_moves(board_before, own_color)
    endorsement = _principle_engine_endorsement(aligned, facts.get("best_move_san"))
    return {
        "principle_id": "OP_PAWN_HEAVY",
        "evidence": {
            "own_pawn_moves_so_far": own_pawn_count,
            "own_moves_so_far": own_move_count,
            "this_move_from": facts.get("from_square"),
            "this_move_to": facts.get("target_square"),
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": aligned[:5],
    }


# ── Detector #10: OP_CLAIM_CENTER ───────────────────────────────────
#
# Edge cases enumerated:
#   1. Counterfactual match: fires when engine's best is a central
#      pawn push AND played move is something else. Captures the
#      "should have grabbed the centre" teaching moment.
#   2. Only in opening (full_move ≤ 6 is the tightest window where
#      central pawn is unambiguously the right choice).
#   3. Aligned central pawn pushes are e4 / d4 / e5 / d5.
#   4. gate_policy endorsement_preferred — fires with cue_absent when
#      the player's move WAS reasonable but engine still preferred the
#      central pawn (the "long-term habit" case).
def _p_op_claim_center(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when engine's #1 move is a central pawn push (e4/d4/e5/d5)
    AND the player played something else in the first 6 full moves
    AND the player's choice is actually suboptimal (cp_loss ≥ 20).

    The cp_loss gate was added in audit pass #1: without it, this
    fired on 1...c5 (Sicilian, cp_loss=0) saying "engine wanted e5"
    — technically true but misleading because the Sicilian is fine.
    Now only fires when the engine flags the player's choice as
    a real loss vs the central pawn.
    """
    if facts.get("phase") != "opening":
        return None
    full_move = facts.get("full_move_number") or 0
    if full_move > 6:
        return None
    if (facts.get("cp_loss") or 0) < 20:
        return None
    best = _normalize_san(facts.get("best_move_san") or "")
    if not best:
        return None
    # Aligned moves: e4/d4/e5/d5 pawn pushes legal in this position.
    own_color_str = facts.get("moving_piece_color")
    own_is_white = (own_color_str == "white")
    central_squares = {chess.D4, chess.E4} if own_is_white else {chess.D5, chess.E5}
    aligned: List[str] = []
    for move in board_before.legal_moves:
        piece = board_before.piece_at(move.from_square)
        if piece and piece.piece_type == chess.PAWN and move.to_square in central_squares:
            aligned.append(_normalize_san(board_before.san(move)))
    if not aligned:
        return None
    # Best move must be one of the aligned moves (counterfactual:
    # engine wanted the centre).
    if best not in aligned:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    if played in aligned:
        return None  # player DID claim the centre — no violation
    return {
        "principle_id": "OP_CLAIM_CENTER",
        "evidence": {
            "played": played,
            "engine_central_choice": best,
        },
        "engine_endorsement": "best",  # engine endorsed an aligned move
        "aligned_moves_offered": aligned,
    }


# ── Detector #11: TAC_DEFENDER_COUNT ────────────────────────────────
#
# Edge cases enumerated:
#   1. Trigger: is_exchange_losing — played move drops material in an
#      attacker-vs-defender mismatch. Same primary trigger as
#      TAC_HANGING_PIECE; priority resolution at render time picks
#      between them.
#   2. cp_loss_strict (≥30) — same gate.
#   3. endorsement_required — engine's #1 must differ from played.
#
# Overlap note: this fires alongside TAC_HANGING_PIECE on the same
# move records. Same firing event, different teaching emphasis
# ("count attackers/defenders" vs "loose piece"). Renderer priority
# (11 vs 12) lets HANGING_PIECE win when both fire.
def _p_tac_defender_count(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when a move loses material in an attacker-vs-defender
    count mismatch. Engine-endorsed (cp_loss ≥ 30 + best differs)."""
    if not facts.get("is_exchange_losing"):
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    best = _normalize_san(facts.get("best_move_san") or "")
    if not (best and played != best):
        return None
    # The caption says "Two attackers, one defender - the piece falls", so the
    # square had better actually have more attackers than defenders. Measured
    # over 490 replayed games, attackers minus defenders across all fires:
    #
    #   -3:0.6%  -2:0.2%  -1:1.2%  0:13.0%  +1:68.7%  +2:13.0%  +3:3.0%  +4:0.2%
    #
    # 15.0% sat at zero or below. Those are moves that lose material for some
    # other reason -- a pin, a fork, a deflection -- and telling the student to
    # count attackers and defenders sends them to look at a square where the
    # count is level and the real cause is somewhere else entirely.
    if int(facts.get("attacker_count") or 0) <= int(facts.get("defender_count") or 0):
        return None

    return {
        "principle_id": "TAC_DEFENDER_COUNT",
        "evidence": {
            "target_square": facts.get("target_square"),
            "moving_piece_type": facts.get("moving_piece_type"),
            "exchange_loss_cp": facts.get("exchange_loss_cp", 0),
            "attackers": facts.get("attacker_count", 0),
            "defenders": facts.get("defender_count", 0),
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best],
    }


# ── Detector #12: DEF_MOST_ATTACKED ─────────────────────────────────
#
# Edge cases enumerated:
#   1. Fires when 2+ own pieces are attacked simultaneously AND the
#      played move addressed the WRONG one. Encoded as: pieces_now_
#      undefended has ≥2 entries with now_attacked=True, AND the
#      played move didn't address the highest-value one.
#   2. For v1, the "most attacked" definition is highest piece_value_cp.
#   3. cp_loss_strict (≥30): engine confirms suboptimal.
def _p_def_most_attacked(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when multiple own pieces are attacked but the played move
    addressed the wrong one (or no one)."""
    if (facts.get("cp_loss") or 0) < 30:
        return None
    pieces = facts.get("pieces_now_undefended") or []
    attacked = [p for p in pieces if p.get("now_attacked")]
    if len(attacked) < 2:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    best = _normalize_san(facts.get("best_move_san") or "")
    if not (best and played != best):
        return None
    # Pick the most-attacked / highest-value piece.
    worst = max(
        attacked,
        key=lambda p: p.get("piece_value_cp", 0)
            if isinstance(p.get("piece_value_cp"), int) else 0
    )
    # "Multiple pieces attacked - handle the worst one first." Require that
    # more than one actually is. Measured over 393 replayed games: 62.7% of
    # fires (79 of 126) had fewer than two pieces under attack, so the caption
    # told the student to triage a list with one item on it. The check fails on
    # 90.4% of all corpus positions, so passing it means something.
    if count_attacked_pieces(board_before, board_before.turn) < 2:
        return None

    return {
        "principle_id": "DEF_MOST_ATTACKED",
        "evidence": {
            "most_attacked_square": worst.get("square"),
            "most_attacked_piece_type": worst.get("piece_type"),
            "attacked_pieces_count": len(attacked),
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best],
    }


# ── Detector #13: END_PASSED_PAWN ───────────────────────────────────
#
# Edge cases enumerated:
#   1. Fires in endgame or late middlegame when own player has a
#      passed pawn that wasn't pushed this move. Counterfactual match:
#      engine's #1 must be advancing the passed pawn.
#   2. A "passed pawn" is a pawn with no enemy pawn on its file or
#      adjacent files in front of it.
#   3. Side-on-move only (we only check the player who just moved).
#   4. cp_loss_strict (≥30) gate so we don't accuse correct moves of
#      "missing the push."
def _own_passed_pawns(board: chess.Board, color: chess.Color) -> List[int]:
    """Return squares of own passed pawns. Pure geometry helper."""
    out = []
    for sq in board.pieces(chess.PAWN, color):
        file_ = chess.square_file(sq)
        rank_ = chess.square_rank(sq)
        # Enemy pawns blocking: any enemy pawn on file or adjacent
        # files at a rank "ahead" of this pawn (depending on color).
        files_to_check = {file_, file_ - 1, file_ + 1} & set(range(8))
        if color == chess.WHITE:
            ranks_ahead = range(rank_ + 1, 8)
        else:
            ranks_ahead = range(0, rank_)
        blocked = False
        for f in files_to_check:
            for r in ranks_ahead:
                p = board.piece_at(chess.square(f, r))
                if p and p.piece_type == chess.PAWN and p.color != color:
                    blocked = True
                    break
            if blocked:
                break
        if not blocked:
            out.append(sq)
    return out


def _p_end_passed_pawn(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when own player has a passed pawn AND engine's #1 is to
    push it AND the player played something else."""
    phase = facts.get("phase")
    if phase not in ("endgame", "middlegame"):
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    best = _normalize_san(facts.get("best_move_san") or "")
    if not best:
        return None
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    passed = _own_passed_pawns(board_before, own_color)
    if not passed:
        return None
    # Aligned moves = legal pawn pushes of any passed pawn forward 1 square.
    aligned: List[str] = []
    for sq in passed:
        # Find legal moves whose from_square is this passed pawn.
        for move in board_before.legal_moves:
            if move.from_square == sq:
                aligned.append(_normalize_san(board_before.san(move)))
    # Best move must be one of the aligned passed-pawn pushes.
    if best not in aligned:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    if played in aligned:
        return None  # player DID push a passed pawn
    return {
        "principle_id": "END_PASSED_PAWN",
        "evidence": {
            "passed_pawn_squares": [chess.square_name(s) for s in passed],
            "engine_chose_push": best,
            "player_chose": played,
        },
        "state_key": _freeze_state_key({
            "principle_id":     "END_PASSED_PAWN",
            "phase":            phase or "endgame",
            "intent_type":      "promotion_push",
            "focal_squares":    tuple(sorted(chess.square_name(s) for s in passed)),
            "involved_piece":   "pawn",
            "best_move_family": "pawn_push",
        }),
        "engine_endorsement": "best",
        "aligned_moves_offered": aligned[:5],
    }


import re


def _move_target_from_san(san: str) -> Optional[str]:
    """Extract destination square from a SAN string like Re8+, Qxe7,
    Nf3. Strips +/# and promotion suffix. Returns 'e8' / 'e7' / 'f3'
    or None if no square found."""
    s = (san or "").rstrip("+#!?")
    m = re.search(r"([a-h][1-8])(?:=[QRBN])?$", s)
    return m.group(1) if m else None


# ── Detector #14: OP_LOOSE_KING_PAWNS ───────────────────────────────
#
# Edge cases enumerated:
#   1. Only fires in opening, on pawn moves, before castling.
#   2. Target on f/g/h file (kingside) or a/b/c file (queenside) —
#      both apply (the player might have been intending q-side castle).
#      Simpler: only check kingside-pawn loosening since 90%+ of 600-
#      1400 castles are kingside.
#   3. King still on starting square AND kingside castling rights held.
#   4. cp_loss_strict (≥30).
def _p_op_loose_king_pawns(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when pawn pushes to f/g/h file before castling, with
    king on starting square and kingside castling rights held."""
    if facts.get("phase") != "opening":
        return None
    if facts.get("moving_piece_type") != "pawn":
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    target = facts.get("target_square") or ""
    if not target or target[0] not in ("f", "g", "h"):
        return None
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    king_start = chess.E1 if own_color == chess.WHITE else chess.E8
    if board_before.king(own_color) != king_start:
        return None
    if not board_before.has_kingside_castling_rights(own_color):
        return None
    aligned = _developing_minor_moves(board_before, own_color)
    endorsement = _principle_engine_endorsement(aligned, facts.get("best_move_san"))
    # "Pushing pawns near your king BEFORE CASTLING ... castle first." A king
    # that has already castled cannot take that advice. 25.2% of fires (28 of
    # 111) had no castling rights left or were not a pawn push near the king.
    # Check fails on 89.9% of all positions.
    try:
        _mv = board_before.parse_san(str(facts.get("played_san") or ""))
    except Exception:  # noqa: BLE001
        return None
    if not pawn_push_near_uncastled_king(board_before, _mv):
        return None

    return {
        "principle_id": "OP_LOOSE_KING_PAWNS",
        "evidence": {
            "loosened_pawn_to": target,
            "king_still_on": chess.square_name(king_start),
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": aligned[:5],
    }


# ── Detector #15: OP_BISHOP_BLOCKED ─────────────────────────────────
#
# Edge cases enumerated:
#   1. Only fires on pawn moves in opening/early middlegame.
#   2. The pawn lands on a diagonal of own bishop WITH a clear path
#      from bishop to target_sq in board_before (i.e., the bishop
#      ACTUALLY sees the target square; otherwise the move isn't
#      "blocking" anything).
#   3. cp_loss_strict (≥30).
def _bishop_sees_square(board: chess.Board, bsq: int, target_sq: int) -> bool:
    """True iff bishop on bsq has clear diagonal line of sight to
    target_sq in `board` (nothing blocking)."""
    bf, br = chess.square_file(bsq), chess.square_rank(bsq)
    tf, tr = chess.square_file(target_sq), chess.square_rank(target_sq)
    if abs(bf - tf) != abs(br - tr) or bf == tf:
        return False
    df = 1 if tf > bf else -1
    dr = 1 if tr > br else -1
    f, r = bf + df, br + dr
    while (f, r) != (tf, tr):
        if board.piece_at(chess.square(f, r)) is not None:
            return False
        f += df
        r += dr
    return True


def _p_op_bishop_blocked(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when a pawn move lands on a square that an own bishop
    currently sees on the diagonal — locking the bishop in."""
    if facts.get("phase") not in ("opening", "middlegame"):
        return None
    if facts.get("moving_piece_type") != "pawn":
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    target_name = facts.get("target_square")
    if not target_name:
        return None
    target_sq = chess.parse_square(target_name)
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    blocked_bishop = None
    for bsq in board_before.pieces(chess.BISHOP, own_color):
        if _bishop_sees_square(board_before, bsq, target_sq):
            blocked_bishop = bsq
            break
    if blocked_bishop is None:
        return None
    # Aligned: any non-blocking pawn move
    aligned: List[str] = []
    bishops = list(board_before.pieces(chess.BISHOP, own_color))
    for move in board_before.legal_moves:
        piece = board_before.piece_at(move.from_square)
        if not piece or piece.color != own_color or piece.piece_type != chess.PAWN:
            continue
        if any(_bishop_sees_square(board_before, bsq, move.to_square) for bsq in bishops):
            continue
        aligned.append(_normalize_san(board_before.san(move)))
    endorsement = _principle_engine_endorsement(aligned, facts.get("best_move_san"))
    # "This pawn move blocks your bishop's diagonal." Require a bishop of the
    # mover's to actually lose scope. 23.4% of fires (39 of 167) did not shut
    # any bishop in. Check fails on 97.8% of all positions.
    try:
        _mv = board_before.parse_san(str(facts.get("played_san") or ""))
    except Exception:  # noqa: BLE001
        return None
    if not move_shuts_in_own_bishop(board_before, _mv):
        return None

    return {
        "principle_id": "OP_BISHOP_BLOCKED",
        "evidence": {
            "bishop_square": chess.square_name(blocked_bishop),
            "blocking_pawn_to": target_name,
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": aligned[:5],
    }


# ── Detector #16: OP_FINISH_DEVELOPMENT ─────────────────────────────
#
# Edge cases enumerated:
#   1. Played move creates a threat (threats_created non-empty) — the
#      "attacking move" trigger.
#   2. Own side has ≥2 undeveloped minor pieces (knights / bishops on
#      starting squares).
#   3. cp_loss_strict (≥30) — engine confirms the attack is premature.
def _p_op_finish_development(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when player attacks (creates a threat OR makes an early
    queen sortie) with 2+ minor pieces still on starting squares.

    Trigger broadening: threats_created uses SEE > 0, which misses
    Scholar's-Mate-style attacks (queen aims at f7 but loses material
    in SEE because king defends). So we also accept queen_sortie_
    evidence as an "attacking signal" — that catches Qh5/Qf3 attempts
    by 600–1200 players regardless of SEE.
    """
    if facts.get("phase") not in ("opening", "middlegame"):
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    threats = facts.get("threats_created") or []
    has_threat_attack = bool(threats)
    has_queen_sortie = bool(facts.get("queen_sortie_evidence"))
    if not (has_threat_attack or has_queen_sortie):
        return None
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    # The queen_sortie trigger is meant to catch FORWARD aggression
    # (Qh5/Qf3-style attempts that aim at f7/f2). A queen retreating or
    # making a second move after already leaving home is the OPPOSITE —
    # there's no "premature attack" to teach against. Without this guard
    # FD fires on Qd5→Qd8 retreats with the off-topic cue "this position
    # rewards attacking, but most positions don't" on what's actually a
    # tempo loss / same-piece-twice case. Require the queen to be LEAVING
    # her starting square for queen_sortie to count as the attack signal.
    if has_queen_sortie and not has_threat_attack:
        sortie = facts.get("queen_sortie_evidence") or {}
        home_square = "d1" if own_color == chess.WHITE else "d8"
        if sortie.get("from_square") != home_square:
            return None
    if own_color == chess.WHITE:
        starting_n = {chess.B1, chess.G1}
        starting_b = {chess.C1, chess.F1}
    else:
        starting_n = {chess.B8, chess.G8}
        starting_b = {chess.C8, chess.F8}
    undeveloped = 0
    for sq in board_before.pieces(chess.KNIGHT, own_color):
        if sq in starting_n:
            undeveloped += 1
    for sq in board_before.pieces(chess.BISHOP, own_color):
        if sq in starting_b:
            undeveloped += 1
    if undeveloped < 2:
        return None
    aligned = _developing_minor_moves(board_before, own_color)
    endorsement = _principle_engine_endorsement(aligned, facts.get("best_move_san"))
    premature_target = threats[0].get("target_square") if threats else None
    trigger_kind = "threat_created" if has_threat_attack else "queen_sortie"
    return {
        "principle_id": "OP_FINISH_DEVELOPMENT",
        "evidence": {
            "undeveloped_minor_count": undeveloped,
            "premature_attack_target": premature_target,
            "trigger_kind": trigger_kind,
        },
        "engine_endorsement": endorsement,
        "aligned_moves_offered": aligned[:5],
    }


# ── Detector #35: OP_MATERIAL_EDGE_UNDEVELOPED ─────────────
#
# Mohit's lesson, 2026-10-12, on
#   rnbqkb1r/pp3ppp/8/2pp4/3Np4/2N5/PPPP1PPP/R1BQKB1R w (26.Nb3):
#
#   "White is a whole knight up for a pawn. The extra piece is worth
#    nothing while five of your pieces are still at home. So the lesson
#    isn't 'don't get chased'. It's: when you're a piece up but
#    undeveloped, the extra piece does nothing until your pieces are out.
#    Use checks and threats to develop with tempo."
#
# I had first offered him the surface reading of that move (the knight
# gets chased, tempo) and he corrected it. The material edge is the
# subject; the undevelopment is why it is worth nothing.
#
# Written as four board conditions so it is a pattern and never that
# position, per [[feedback_design_the_pattern_never_the_position]]:
#
#   1. the mover is materially AHEAD by a piece      the wasted edge
#   2. four+ of the mover's pieces are home          why it is wasted
#   3. the PLAYED move develops nothing              what went wrong
#   4. the ENGINE's move does develop                what to do instead
#
# 3-vs-4 is the comparison rule. Without it this fires on every move of
# every won game, which is a base rate and not a lesson -- exactly the
# failure the MID_BAD_BISHOP note at the bottom of _principles_violated
# describes. Because the two conditions are about the CHOICE rather than
# about the position, this detector is an error detector by construction.
#
# Fire rate measured BEFORE building, on 2,227 flagged user moves:
#   edge>=200 home>=4   2  (0.1%)      <- shipped
#   edge>=200 home>=3   5  (0.2%)
#   edge>=100 home>=4  12  (0.5%)
# edge>=100 was rejected: a pawn up is not "the extra piece does
# nothing", so loosening it would print a claim the lesson can't carry.
_MATERIAL_EDGE_CP = 200   # a piece for a pawn, which is Mohit's case
_MIN_PIECES_AT_HOME = 4   # the majority of a seven-piece back rank

# No new home-square table and no new piece-value table: _HOME_SQUARES
# (a tuple of (square, piece_type) pairs) and PIECE_VALUE_CP both
# already live in this module. Adding a second _HOME_SQUARES here as a
# dict silently shadowed the original and broke pieces_still_at_home(),
# which backs OP_SAME_PIECE_TWICE -- it went quiet rather than crashing,
# because every detector call is wrapped in `except Exception`.
# [[feedback_single_source_of_truth]]


def _pieces_at_home(
    board: chess.Board,
    colour: bool,
    exclude_queen: bool = False,
) -> List[str]:
    """Squares where this side's original piece has never moved.

    exclude_queen drops the queen from the count. It is needed for the
    "did this move develop something" test but NOT for the "how much of
    the army is still home" test: Mohit counted d1 among the five pieces
    still at home in his own example, and she is genuinely sitting there.
    She just cannot be the piece whose emergence we praise -- see
    OP_QUEEN_OUT_EARLY, priority 30, in the same catalog.
    """
    out: List[str] = []
    for sq, ptype in _HOME_SQUARES[colour]:
        if exclude_queen and ptype == chess.QUEEN:
            continue
        piece = board.piece_at(sq)
        if (piece is not None and piece.color == colour
                and piece.piece_type == ptype):
            out.append(chess.square_name(sq))
    return sorted(out)


def _material_edge_cp(board: chess.Board, colour: bool) -> int:
    """Counted on the board handed in. Callers must hand in the board
    BEFORE the played move: counting after it turns an even recapture
    into a loss, which is the bug _story_swing documents and which was
    reintroduced in new code on 2026-10-12 anyway.
    """
    return sum(PIECE_VALUE_CP.get(p.piece_type, 0)
               * (1 if p.color == colour else -1)
               for p in board.piece_map().values())


def _p_op_material_edge_undeveloped(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when a side a piece up spends a move without developing,
    while the engine's move does develop one."""
    if facts.get("phase") not in ("opening", "middlegame"):
        return None
    cp_loss = facts.get("cp_loss") or 0
    if cp_loss < 30:
        return None
    # cp_loss is 6000+ on delivered checkmates (sign flip on terminal
    # positions). One of the two cards this detector first fired on was
    # Nxf7+ at 9330cp: whatever that move is, "finish developing" is not
    # its lesson.
    if cp_loss > 1000:
        return None
    # A card whose real lesson is "you dropped a piece" must not be
    # taught as "finish developing". These are the same two facts
    # TAC_HANGING_PIECE reads, so the two principles cannot disagree
    # about whether material is hanging -- one source, two readers
    # ([[feedback_single_source_of_truth]]).
    if facts.get("is_exchange_losing"):
        return None
    for _p in (facts.get("pieces_now_undefended") or []):
        if _p.get("now_attacked") and _p.get("is_now_hanging"):
            return None
    own_color = (chess.WHITE if facts.get("moving_piece_color") == "white"
                 else chess.BLACK)
    # 1. the edge that is being wasted
    edge = _material_edge_cp(board_before, own_color)
    if edge < _MATERIAL_EDGE_CP:
        return None
    # 2. the reason it is wasted
    home_before = _pieces_at_home(board_before, own_color)
    if len(home_before) < _MIN_PIECES_AT_HOME:
        return None
    played_san = _normalize_san(facts.get("played_san") or "")
    best_san = _normalize_san(facts.get("best_move_san") or "")
    if not played_san or not best_san or played_san == best_san:
        return None
    try:
        after_played = board_before.copy()
        after_played.push(board_before.parse_san(played_san))
        after_best = board_before.copy()
        after_best.push(board_before.parse_san(best_san))
    except Exception:
        return None
    # Conditions 3 and 4 compare non-queen pieces only, so that a queen
    # sortie never reads as development.
    minors_before = _pieces_at_home(board_before, own_color,
                                    exclude_queen=True)
    # 3. the played move developed nothing
    if len(_pieces_at_home(after_played, own_color,
                           exclude_queen=True)) < len(minors_before):
        return None
    # 4. the engine's move does
    home_best = _pieces_at_home(after_best, own_color, exclude_queen=True)
    if len(home_best) >= len(minors_before):
        return None
    freed = [s for s in minors_before if s not in home_best]
    # The caption must be true of THIS board. "A piece up" is false on
    # 38.9% of fires (edge 400cp+) and "use checks and threats" points
    # away from the engine's move on 93.9% (it is quiet), so neither
    # goes in a fixed string. why_text is preferred by the pipeline over
    # the static cue.
    _lead = ("You are a piece up"
             if edge < 400 else
             "You are well ahead on material")
    if after_best.is_check():
        _method = ("Bringing a piece out with check is the fastest way "
                   "— your opponent has to answer, so you develop "
                   "for free.")
    else:
        _method = "Bring them out before you do anything else."
    why_text = (
        f"{_lead}, but most of your pieces have never moved. "
        f"Extra material does nothing until your pieces are out. "
        f"{_method}"
    )
    # The engine endorses this principle by definition of condition 4 --
    # its own move is the aligned move. Offer it rather than asking
    # _principle_engine_endorsement to rediscover the fact.
    return {
        "principle_id": "OP_MATERIAL_EDGE_UNDEVELOPED",
        "evidence": {
            "material_edge_cp": edge,
            "pieces_at_home": home_before,
            "developed_by_best": freed,
            "best_move_gives_check": after_best.is_check(),
            "why_text": why_text,
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_san],
    }


# ── Detector #17: TAC_CHECKS_CAPTURES_THREATS ───────────────────────
#
# Edge cases enumerated:
#   1. Engine's #1 (best_move_san) is a check (+/# suffix) OR capture
#      (x in SAN). "Threat" detection is harder without simulating the
#      best move; deferred for v1.
#   2. Played move is NOT a check and NOT a capture (player chose
#      quiet over forcing).
#   3. cp_loss_strict (≥30).
def _p_tac_checks_captures_threats(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when engine's #1 is a forcing move (check or capture)
    and the player played a quiet move instead."""
    if (facts.get("cp_loss") or 0) < 30:
        return None
    best_raw = facts.get("best_move_san") or ""
    played = _normalize_san(facts.get("played_san") or "")
    if not best_raw:
        return None
    best_is_check = best_raw.endswith("+") or best_raw.endswith("#")
    best_is_capture = "x" in best_raw
    if not (best_is_check or best_is_capture):
        return None
    played_raw = facts.get("played_san") or ""
    played_is_check = played_raw.endswith("+") or played_raw.endswith("#")
    played_is_capture = bool(facts.get("is_capture"))
    if played_is_check or played_is_capture:
        return None
    best_norm = _normalize_san(best_raw)
    if played == best_norm:
        return None
    return {
        "principle_id": "TAC_CHECKS_CAPTURES_THREATS",
        "evidence": {
            "best_move": best_raw,
            "best_kind": "check" if best_is_check else "capture",
            "played": played,
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_norm],
    }


# ── Detector #18: TAC_BACK_RANK ─────────────────────────────────────
#
# Edge cases enumerated:
#   1. Engine's #1 ends with '#' (delivers mate).
#   2. Target square of the mating move is on enemy's back rank
#      (rank 8 for white attackers, rank 1 for black attackers).
#   3. Played move ≠ the mating move.
def _p_tac_back_rank(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when the engine's #1 is a back-rank checkmate and player
    played something else.

    Bug fix 2026-05-12: per-fire audit caught this firing on positions
    where the enemy king was NOT on its back rank — best move ended in
    '#' with target on rank 8, but the king was on rank 2/6/7. That's
    not a back-rank mate. Now also require enemy_king on its back rank
    in fen_before.
    """
    if (facts.get("cp_loss") or 0) < 30:
        return None
    best_raw = facts.get("best_move_san") or ""
    if not best_raw.endswith("#"):
        return None
    target = _move_target_from_san(best_raw)
    if not target:
        return None
    own_color_str = facts.get("moving_piece_color")
    enemy_back_rank = "8" if own_color_str == "white" else "1"
    if target[1] != enemy_back_rank:
        return None
    # Enemy king must currently sit on its back rank for this to be a
    # true back-rank mate pattern. Without this gate the detector fires
    # on accidental mate-on-rank-8 cases (e.g. mate after king is
    # forced to retreat) which read pedagogically as confusing.
    enemy_color = chess.BLACK if own_color_str == "white" else chess.WHITE
    enemy_king_sq = board_before.king(enemy_color)
    if enemy_king_sq is None:
        return None
    expected_king_rank = 7 if enemy_color == chess.BLACK else 0
    if chess.square_rank(enemy_king_sq) != expected_king_rank:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    best_norm = _normalize_san(best_raw)
    if played == best_norm:
        return None
    return {
        "principle_id": "TAC_BACK_RANK",
        "evidence": {
            "mating_move": best_raw,
            "mating_square": target,
            "enemy_king_square": chess.square_name(enemy_king_sq),
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_norm],
    }


# ── Detector #19: TAC_CHANGED_AFTER_MOVE ────────────────────────────
#
# Edge cases enumerated:
#   1. Broad fallback: fires when cp_loss ≥ 100 and the player's own
#      move created a consequence (exchange-losing OR pieces_now_
#      undefended). Catches "missed what my move does."
#   2. Priority 18 means specific tactical principles (hanging,
#      defender_count) win when they also fire.
#   3. Engine endorsement: best_move ≠ played (true by definition for
#      high cp_loss).
def _p_tac_changed_after_move(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Catch-all: fires when the played move had unseen consequences —
    high cp_loss + own side's exposure changed."""
    if (facts.get("cp_loss") or 0) < 100:
        return None
    has_loss = facts.get("is_exchange_losing")
    undef = facts.get("pieces_now_undefended") or []
    has_undef = bool(undef)
    if not (has_loss or has_undef):
        return None
    best = _normalize_san(facts.get("best_move_san") or "")
    played = _normalize_san(facts.get("played_san") or "")
    if not (best and best != played):
        return None
    return {
        "principle_id": "TAC_CHANGED_AFTER_MOVE",
        "evidence": {
            "played": played,
            "cp_loss": facts.get("cp_loss"),
            "is_exchange_losing": bool(has_loss),
            "pieces_lost_defender_count": len(undef),
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best],
    }


# ── Detector #20: DEF_WALK_KING ─────────────────────────────────────
#
# Edge cases enumerated:
#   1. Own king has lost castling rights (can't castle anymore).
#   2. Engine's #1 move is a king move (SAN starts with 'K').
#   3. Played move was NOT a king move.
#   4. cp_loss_strict (≥30).
def _king_pawn_shelter(board: chess.Board, colour: chess.Color) -> int:
    """Own pawns on the king's file and its neighbours, on the two ranks
    IN FRONT of it. The thing "walk the king toward pawn cover" promises.
    """
    ks = board.king(colour)
    if ks is None:
        return 0
    kf, kr = chess.square_file(ks), chess.square_rank(ks)
    step = 1 if colour == chess.WHITE else -1
    n = 0
    for f in (kf - 1, kf, kf + 1):
        if not 0 <= f <= 7:
            continue
        for d in (1, 2):
            r = kr + step * d
            if not 0 <= r <= 7:
                continue
            piece = board.piece_at(chess.square(f, r))
            if piece and piece.piece_type == chess.PAWN and piece.color == colour:
                n += 1
    return n


def _p_def_walk_king(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when engine wants a king walk to safety but player did
    something else, with no castling rights remaining."""
    if (facts.get("cp_loss") or 0) < 30:
        return None
    best_raw = facts.get("best_move_san") or ""
    if not best_raw.startswith("K"):
        return None
    # Exclude castling — that's its own principle
    if best_raw in ("O-O", "O-O-O", "0-0", "0-0-0"):
        return None
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    if (board_before.has_kingside_castling_rights(own_color)
            or board_before.has_queenside_castling_rights(own_color)):
        return None
    if facts.get("moving_piece_type") == "king":
        return None  # player WAS walking the king (just not the engine's choice)
    played = _normalize_san(facts.get("played_san") or "")
    best_norm = _normalize_san(best_raw)
    if played == best_norm:
        return None
    # The rights test alone cannot tell "never castled, stuck in the open"
    # from "castled on move 6 and perfectly safe" -- a castled king has no
    # rights either. Mohit's card: Black king on g8 behind f7/g7/h7, told to
    # "walk toward pawn cover" it was already standing in.
    #
    # So check the promise instead of the proxy: does the engine's king move
    # actually gain cover? Measured over 1,685 real fires, it does NOT on
    # 81.5% of them (shelter change -3..0). The sentence was false four times
    # out of five. Suppressing those leaves the 18.5% where it is literally
    # true. The rest are king moves for other reasons -- centralisation,
    # stepping off a line -- and want their own principle, not this one's
    # words.
    own_king = board_before.king(own_color)
    if own_king is None:
        return None
    try:
        probe = board_before.copy(stack=False)
        probe.push(probe.parse_san(best_raw))
    except Exception:  # noqa: BLE001
        return None
    if _king_pawn_shelter(probe, own_color) <= _king_pawn_shelter(
            board_before, own_color):
        return None
    return {
        "principle_id": "DEF_WALK_KING",
        "evidence": {
            "engine_king_move": best_raw,
            "played": played,
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_norm],
    }


# ── Detector #21: MID_ROOK_OPEN_FILE ────────────────────────────────
#
# Edge cases enumerated:
#   1. Engine's #1 is a rook move (SAN starts with 'R').
#   2. The destination file is open (no own pawns on it) OR half-open
#      (own pawns on it but no enemy pawns).
#   3. Player didn't play that move.
#   4. cp_loss_strict (≥30).
def _file_is_open_for(board: chess.Board, file_idx: int, own_color: chess.Color) -> bool:
    """True if there are no OWN pawns on this file. Half-open from
    own perspective. (For 'fully open' both sides need to be checked;
    half-open is fine for rook-belongs-here teaching.)"""
    for rank in range(8):
        p = board.piece_at(chess.square(file_idx, rank))
        if p and p.piece_type == chess.PAWN and p.color == own_color:
            return False
    return True


def _p_mid_rook_open_file(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when engine's #1 is a rook move to a half-open or open
    file AND the player played something else."""
    if facts.get("phase") not in ("middlegame", "endgame"):
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    best_raw = facts.get("best_move_san") or ""
    if not best_raw.startswith("R"):
        return None
    target = _move_target_from_san(best_raw)
    if not target:
        return None
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    target_sq = chess.parse_square(target)
    file_idx = chess.square_file(target_sq)
    if not _file_is_open_for(board_before, file_idx, own_color):
        return None
    played = _normalize_san(facts.get("played_san") or "")
    best_norm = _normalize_san(best_raw)
    if played == best_norm:
        return None
    return {
        "principle_id": "MID_ROOK_OPEN_FILE",
        "evidence": {
            "rook_target_file": target[0],
            "rook_target_square": target,
            "engine_chose": best_raw,
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_norm],
    }


# ── Detector #22: MID_PAWN_BREAK ────────────────────────────────────
#
# Edge cases enumerated:
#   1. Middlegame phase only.
#   2. Engine's #1 is a pawn move (no piece-letter prefix, just file/
#      square like "e5" or "exd5").
#   3. Played wasn't that pawn move.
#   4. cp_loss_strict (≥30).
def _p_mid_pawn_break(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when engine's #1 is a pawn move in middlegame and player
    played something else. Catches missed pawn-break attacks.

    cp_loss threshold raised 30 → 80 after audit pass #1: at 30, this
    fired on quiet positions where the engine's pawn-move preference
    is small (e.g. cpl=62 sample). 80+ tightens to genuinely-missed
    pawn-break opportunities where the engine sees a meaningful
    advantage in the break.
    """
    if facts.get("phase") != "middlegame":
        return None
    if (facts.get("cp_loss") or 0) < 80:
        return None
    best_raw = facts.get("best_move_san") or ""
    if not best_raw:
        return None
    # Pawn moves in SAN start with a file letter (a-h) — no piece prefix
    if not (best_raw and best_raw[0] in "abcdefgh"):
        return None
    # Castling is "O-O" — already excluded.
    played = _normalize_san(facts.get("played_san") or "")
    best_norm = _normalize_san(best_raw)
    if played == best_norm:
        return None
    target = _move_target_from_san(best_raw)
    # "The pawn break opens the line." Require the recommended push to touch
    # their pawn chain; an advance into empty space gains space but opens
    # nothing. 60.4% of fires (81 of 134) recommended a move that was not a
    # break by that definition. Check fails on 90.5% of all positions.
    try:
        _bm = board_before.parse_san(str(facts.get("best_move_san") or ""))
    except Exception:  # noqa: BLE001
        return None
    if not pawn_move_contacts_enemy_pawns(board_before, _bm):
        return None

    return {
        "principle_id": "MID_PAWN_BREAK",
        "evidence": {
            "pawn_break_move": best_raw,
            "pawn_break_target": target,
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_norm],
    }


# ────────────────────────────────────────────────────────────────────
# Shared endgame helpers (added 2026-05-16, Mohit signoff)
# ────────────────────────────────────────────────────────────────────


def _is_clean_king_and_pawn_endgame(board: chess.Board) -> bool:
    """Pedagogical purity gate for Rule of the Square.

    Returns True only for positions where Rule-of-the-Square is the
    actual relevant teaching: no queens or rooks for either side, and
    at most one minor piece (knight or bishop) per side. With heavier
    pieces present, OTHER dynamics dominate — rook activity, tactical
    threats — and Rule of the Square fires correctly by geometry but
    teaches the wrong lesson.

    Audit on 2026-05-17 (Mohit verification of 135 fires across the
    corpus): ~75% of fires were positions with rooks/queens where
    Rule of the Square was technically correct but pedagogically
    irrelevant. This gate eliminates those.
    """
    for color in (chess.WHITE, chess.BLACK):
        if board.pieces(chess.QUEEN, color):
            return False
        if board.pieces(chess.ROOK, color):
            return False
        minors = (
            len(board.pieces(chess.KNIGHT, color))
            + len(board.pieces(chess.BISHOP, color))
        )
        if minors > 1:
            return False
    return True


def _p_end_rule_of_square(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Caption adapter over the canonical legal pawn-race truth."""
    if facts.get("phase") != "endgame":
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None

    eval_before_white_pov = facts.get("eval_before_cp")
    if eval_before_white_pov is not None:
        side_white = facts.get("moving_piece_color") == "white"
        stm_eval = (
            eval_before_white_pov
            if side_white
            else -eval_before_white_pov
        )
        if stm_eval > 300:
            return None

    from services.concept_detectors.rule_of_the_square import (
        analyze_rule_of_square,
        detect_rule_of_the_square_application,
    )

    canonical = analyze_rule_of_square(board_before)
    if canonical is None or board_before.turn != canonical.defender_color:
        return None

    best_san = _normalize_san(facts.get("best_move_san") or "")
    played_san = _normalize_san(facts.get("played_san") or "")
    if not best_san or not played_san or best_san == played_san:
        return None
    try:
        best_move = board_before.parse_san(best_san)
        played_move = board_before.parse_san(played_san)
    except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
        return None

    us = board_before.turn
    best_piece = board_before.piece_at(best_move.from_square)
    if (
        best_piece is None
        or best_piece.color != us
        or best_piece.piece_type != chess.KING
    ):
        return None

    best_grade = detect_rule_of_the_square_application(
        board_before, best_move, us
    )
    played_grade = detect_rule_of_the_square_application(
        board_before, played_move, us
    )
    if best_grade != "applied" or played_grade != "missed":
        return None

    board_after_best = board_before.copy(stack=False)
    board_after_best.push(best_move)
    after_best = analyze_rule_of_square(board_after_best)
    best_captured_pawn = (
        board_before.is_capture(best_move)
        and best_move.to_square == canonical.pawn_square
    )
    if after_best is None and not best_captured_pawn:
        return None
    if after_best is not None and not after_best.catchable:
        return None

    evidence = canonical.evidence()
    evidence.update({
        "pawn_distance": canonical.pawn_pushes_to_promote,
        "king_square_played": chess.square_name(
            canonical.defending_king_square
        ),
        "king_distance_before": chess.square_distance(
            canonical.defending_king_square,
            canonical.promotion_square,
        ),
        "king_should_move_to": chess.square_name(best_move.to_square),
        "king_distance_after_best": chess.square_distance(
            best_move.to_square,
            canonical.promotion_square,
        ),
        "catchable_before": canonical.catchable,
        "catchable_after_best": (
            True if best_captured_pawn else after_best.catchable
        ),
        "played_san": facts.get("played_san") or "",
        "best_san": facts.get("best_move_san") or "",
    })
    return {
        "principle_id": "END_RULE_OF_SQUARE",
        "evidence": evidence,
        "state_key": _freeze_state_key({
            "principle_id": "END_RULE_OF_SQUARE",
            "phase": "endgame",
            "intent_type": "defensive_geometry",
            "focal_squares": (
                chess.square_name(canonical.pawn_square),
                chess.square_name(best_move.to_square),
            ),
            "involved_piece": "king",
            "best_move_family": "K_move",
        }),
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_san],
    }


def _kings_in_opposition(king1_sq: int, king2_sq: int) -> Optional[str]:
    """Returns "direct" / "distant" / "diagonal" if the two king squares
    sit in an opposition shape, else None.

    Does NOT check whose turn it is — that's the caller's job. The
    pattern is purely geometric.
    """
    f1, r1 = chess.square_file(king1_sq), chess.square_rank(king1_sq)
    f2, r2 = chess.square_file(king2_sq), chess.square_rank(king2_sq)
    df = abs(f1 - f2)
    dr = abs(r1 - r2)
    # Same file: rank diff 2 = direct; 4 or 6 = distant
    if df == 0 and dr in (2, 4, 6):
        return "direct" if dr == 2 else "distant"
    # Same rank: file diff 2 = direct; 4 or 6 = distant
    if dr == 0 and df in (2, 4, 6):
        return "direct" if df == 2 else "distant"
    # Same diagonal with 1 square between (Chebyshev 2)
    if df == dr == 2:
        return "diagonal"
    return None


# ── Detector #25: END_OPPOSITION ────────────────────────────────────
#
# Fires when:
#   1. Phase is endgame.
#   2. cp_loss >= 30 — engine confirms the move was suboptimal.
#   3. Clean K+P endgame (≤1 minor per side, no rooks/queens) —
#      pedagogical-purity gate inherited from END_RULE_OF_SQUARE.
#   4. STM eval <= +300cp — drop already-winning positions (Pass-4
#      style asymmetric filter; losing positions kept because the
#      Opposition concept is teachable even when the game is lost).
#   5. King_move_required (Mohit signoff 2026-05-16 locked refinement):
#      engine's best (best_move_san) MUST be a king move. Without this
#      gate, technically-true opposition fires on positions where
#      triangulation / breakthrough is the actual lesson.
#   6. After the engine's best king move, your king is in DIRECT
#      (or distant / diagonal) opposition with the enemy king.
#   7. You did NOT ALREADY have opposition before the played move
#      (kings on opposition shape with YOU to move — that's the
#      "you've lost it" lesson, different from "missed taking it").
#   8. The played move did NOT also take opposition.
#
# Edge cases enumerated:
#   A. Multiple king moves could create opposition — fire on engine's #1.
#   B. Kings already in opposition with us to move — DON'T fire.
#   C. Diagonal opposition included for completeness; rare but valid.
#   D. SAN parse failures — return None safely.
#   E. Eval data missing — fall back to geometric only.
def _p_end_opposition(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """The Opposition — your king should have moved to face the enemy
    king on the same line, leaving them to move with no good square."""
    if facts.get("phase") != "endgame":
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None

    # Pedagogical purity gate #1 — clean K+P endgame.
    if not _is_clean_king_and_pawn_endgame(board_before):
        return None

    # Pedagogical purity gate #2 — eval bracket. Asymmetric: keep
    # losing positions (named-pattern teaching value > position saving),
    # drop already-winning (caption would frame a non-issue as a miss).
    eval_before_white_pov = facts.get("eval_before_cp")
    if eval_before_white_pov is not None:
        side_white = facts.get("moving_piece_color") == "white"
        stm_eval = eval_before_white_pov if side_white else -eval_before_white_pov
        if stm_eval > 300:
            return None

    best_san = _normalize_san(facts.get("best_move_san") or "")
    played_san = _normalize_san(facts.get("played_san") or "")
    if not best_san:
        return None

    us = board_before.turn
    them = not us

    # king_move_required gate — engine's #1 must be a king move.
    try:
        best_move = board_before.parse_san(best_san)
    except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
        return None
    best_piece = board_before.piece_at(best_move.from_square)
    if not best_piece or best_piece.piece_type != chess.KING or best_piece.color != us:
        return None
    best_king_dest = best_move.to_square

    our_king_sq = board_before.king(us)
    their_king_sq = board_before.king(them)
    if our_king_sq is None or their_king_sq is None:
        return None

    # Case B: we ALREADY have opposition with us to move — we've actually
    # lost it (the side NOT to move has opposition). Different lesson;
    # don't fire here.
    if _kings_in_opposition(our_king_sq, their_king_sq):
        return None

    # After best king move, do we create opposition?
    opposition_kind = _kings_in_opposition(best_king_dest, their_king_sq)
    if not opposition_kind:
        return None

    # Case E: played move ALSO takes opposition (a different king move
    # that happens to land on a valid opposition square) — no fire.
    try:
        played_move = board_before.parse_san(played_san)
        played_piece = board_before.piece_at(played_move.from_square)
        if (played_piece
                and played_piece.piece_type == chess.KING
                and played_piece.color == us
                and _kings_in_opposition(played_move.to_square, their_king_sq)):
            return None
    except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
        pass

    return {
        "principle_id": "END_OPPOSITION",
        "evidence": {
            "your_king_square":          chess.square_name(our_king_sq),
            "their_king_square":         chess.square_name(their_king_sq),
            "your_king_should_move_to":  chess.square_name(best_king_dest),
            "opposition_kind":           opposition_kind,
            "played_san":                facts.get("played_san") or "",
            "best_san":                  facts.get("best_move_san") or "",
        },
        "state_key": _freeze_state_key({
            "principle_id":     "END_OPPOSITION",
            "phase":            "endgame",
            "intent_type":      "positional_squeeze",
            "focal_squares":    (chess.square_name(best_king_dest), chess.square_name(their_king_sq)),
            "opposition_kind":  opposition_kind,
            "involved_piece":   "king",
            "best_move_family": "K_move",
        }),
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_san],
    }


# ── Helper: squares behind a passed pawn ────────────────────────────
#
# Tarrasch's rule: rook belongs BEHIND the passed pawn — defined
# relative to the pawn's origin side (its own back rank). So for a
# WHITE passer, "behind" = lower ranks (toward rank 1). For a BLACK
# passer, "behind" = higher ranks (toward rank 8).
def _passed_pawn_behind_squares(pawn_sq: int, pawn_color: chess.Color) -> List[int]:
    """Return all squares on the same file as pawn_sq that are 'behind'
    it from the pawn's origin perspective (excluding the pawn square
    itself).
    """
    pf = chess.square_file(pawn_sq)
    pr = chess.square_rank(pawn_sq)
    behind: List[int] = []
    if pawn_color == chess.WHITE:
        for r in range(pr - 1, -1, -1):
            behind.append(chess.square(pf, r))
    else:
        for r in range(pr + 1, 8):
            behind.append(chess.square(pf, r))
    return behind


# ── Detector #26: END_ROOK_BEHIND_PASSER ────────────────────────────
#
# Tarrasch's rule — rook belongs behind the passed pawn, yours or
# theirs. Mohit signoff 2026-05-16 locked refinement: single-passer-
# only in v1. Multi-passer positions deferred to v2 once the simple
# case audit is clean.
#
# Fires when:
#   1. Phase in (middlegame, endgame).
#   2. cp_loss >= 30 — engine confirms the move was suboptimal.
#   3. Exactly ONE passed pawn on the board (either color).
#   4. Eval bracket: drop STM > +300cp (already-winning case where
#      Tarrasch isn't the load-bearing lesson). Losing positions
#      KEPT per Mohit's directive ("fire with lost positions too").
#   5. Engine's best (best_move_san) is a rook move by OUR rook.
#   6. That rook move lands on the same file as the passed pawn,
#      on the side BEHIND the pawn (the pawn-color's origin side).
#   7. Played move was NOT this rook lift.
#
# Edge cases enumerated:
#   A. Multiple passers — skip (single-passer-only v1).
#   B. Best move is not a rook move — skip.
#   C. Rook lands on the pawn's file but in front (between pawn
#      and promotion) — skip (that's "rook in front", not Tarrasch).
#   D. SAN parse failures — return None.
#   E. Eval data missing — fall back to geometric only.
#   F. Our own rook is already behind the passer — engine's best
#      is something else; principle doesn't fire (correctly).
def _rook_reachable_count(board: chess.Board, rook_sq: int, color: chess.Color) -> int:
    """How many squares the rook on rook_sq could legally reach if it were
    `color`'s turn (turn-independent mobility — see the kiandraa10 trap)."""
    b = board.copy()
    b.turn = color
    return sum(1 for m in b.legal_moves if m.from_square == rook_sq)


def _p_end_pawn_traps_own_rook(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """A pawn push that TRAPS your own rook — the rook's mobility collapses because
    the just-pushed pawn now blocks its rank or file. The CAUSE (rook went dead),
    not the downstream effect ("pawn got captured"). Board-derived, any phase.
    Diagnosed by Mohit on the kiandraa10 endgame: 52.g7 entombed Rh7 (8 squares → 1),
    so the win evaporated. 2026-06-22."""
    if (facts.get("cp_loss") or 0) < 150:        # only when it actually cost something
        return None
    best_san = _normalize_san(facts.get("best_move_san") or "")
    played_san = _normalize_san(facts.get("played_san") or "")
    if not best_san or not played_san or best_san == played_san:
        return None
    try:
        played_move = board_before.parse_san(played_san)
    except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
        return None
    pc = board_before.piece_at(played_move.from_square)
    if not pc or pc.piece_type != chess.PAWN or board_before.is_capture(played_move):
        return None  # must be a pawn PUSH
    us = board_before.turn
    pushed_to = played_move.to_square
    push_rank, push_file = chess.square_rank(pushed_to), chess.square_file(pushed_to)
    post = board_before.copy()
    post.push(played_move)

    # Find a friendly rook the pushed pawn entombs: it sits on the rook's rank or
    # file, and the rook's mobility collapses from active (>=5) to trapped (<=2).
    trap = None
    for rook_sq in board_before.pieces(chess.ROOK, us):
        on_line = (chess.square_rank(rook_sq) == push_rank
                   or chess.square_file(rook_sq) == push_file)
        if not on_line:
            continue
        before_n = _rook_reachable_count(board_before, rook_sq, us)
        after_n = _rook_reachable_count(post, rook_sq, us)
        if before_n >= 5 and after_n <= 2 and (before_n - after_n) >= 4:
            trap = (rook_sq, before_n, after_n)
            break
    if trap is None:
        return None
    rook_sq, before_n, after_n = trap

    # Opponent's punishing plan: name their best reply, and (when the engine line
    # shows it) that it goes on to win the now-undefendable pushed pawn. Verified
    # by tracking the pushed pawn through the PV.
    pv = facts.get("pv_after_played") or []
    opp_reply = _normalize_san(pv[0]) if pv else ""
    opp_is_king = False
    if opp_reply:
        try:
            _om = post.parse_san(opp_reply)
            _op = post.piece_at(_om.from_square)
            opp_is_king = bool(_op and _op.piece_type == chess.KING)
        except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
            opp_reply = ""
    track_sq = pushed_to
    pawn_lost = False
    b2 = post.copy()
    for san in pv[:12]:
        try:
            mv = b2.parse_san(_normalize_san(san))
        except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
            break
        if b2.turn != us and b2.is_capture(mv) and mv.to_square == track_sq:
            pawn_lost = True
            break
        if b2.turn == us and mv.from_square == track_sq:
            track_sq = mv.to_square
        b2.push(mv)

    rook_name = chess.square_name(rook_sq)
    pushed_name = chess.square_name(pushed_to)
    only_sq = None
    if after_n == 1:
        b3 = post.copy(); b3.turn = us
        only_sq = next((chess.square_name(m.to_square) for m in b3.legal_moves
                        if m.from_square == rook_sq), None)

    # The R12 shell already states "{played} is a blunder. {best} was better." —
    # so the why_text must NOT restate the move or the recommendation (no dupes).
    why = f"It traps your own rook on {rook_name}"
    why += f" — the rook can only reach {only_sq} now." if only_sq else f" — its mobility drops from {before_n} squares to {after_n}."
    if opp_reply and pawn_lost:
        mover = "their king steps up" if opp_is_king else "they reply"
        why += f" With the rook stuck, {mover} ({opp_reply}) to win the {pushed_name} pawn it can no longer hold."
    why += " Keep your rook active."

    return {
        "principle_id": "PAWN_PUSH_TRAPS_OWN_ROOK",
        "engine_endorsement": "best",
        "evidence": {
            "trapped_rook_square": rook_name,
            "rook_squares_before": before_n,
            "rook_squares_after": after_n,
            "pushed_pawn_square": pushed_name,
            "opp_reply_san": pv[0] if pv else "",
            "pawn_lost_in_line": pawn_lost,
            "played_san": facts.get("played_san") or "",
            "best_san": facts.get("best_move_san") or "",
            "why_text": why,
        },
        "state_key": _freeze_state_key({
            "principle_id": "PAWN_PUSH_TRAPS_OWN_ROOK",
            "rook_sq": rook_name,
            "pushed_to": pushed_name,
        }),
    }


def _p_end_rook_behind_passer(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Tarrasch's rule — your rook should have gone to the square
    behind the single passed pawn on the board."""
    if facts.get("phase") not in ("endgame", "middlegame"):
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None

    # Eval bracket — asymmetric, drop already-winning per Mohit 2026-05-17.
    eval_before_white_pov = facts.get("eval_before_cp")
    if eval_before_white_pov is not None:
        side_white = facts.get("moving_piece_color") == "white"
        stm_eval = eval_before_white_pov if side_white else -eval_before_white_pov
        if stm_eval > 300:
            return None

    # Single-passer-only restriction.
    all_passers: List[Tuple[int, chess.Color]] = []
    for color in (chess.WHITE, chess.BLACK):
        for sq in _own_passed_pawns(board_before, color):
            all_passers.append((sq, color))
    if len(all_passers) != 1:
        return None
    passer_sq, passer_color = all_passers[0]

    best_san = _normalize_san(facts.get("best_move_san") or "")
    played_san = _normalize_san(facts.get("played_san") or "")
    if not best_san or best_san == played_san:
        return None

    us = board_before.turn

    # Engine's best must be a rook move by us.
    try:
        best_move = board_before.parse_san(best_san)
    except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
        return None
    best_piece = board_before.piece_at(best_move.from_square)
    if not best_piece or best_piece.piece_type != chess.ROOK or best_piece.color != us:
        return None

    # Target must be on the passer's file AND on the "behind" side
    # of the pawn (passer's origin-side).
    behind_squares = _passed_pawn_behind_squares(passer_sq, passer_color)
    if best_move.to_square not in behind_squares:
        return None

    is_own_passer = (passer_color == us)
    perspective = "supporting" if is_own_passer else "restraining"

    return {
        "principle_id": "END_ROOK_BEHIND_PASSER",
        "evidence": {
            "passer_square":       chess.square_name(passer_sq),
            "passer_color":        "white" if passer_color == chess.WHITE else "black",
            "rook_square_played":  chess.square_name(best_move.from_square),
            "rook_target_square":  chess.square_name(best_move.to_square),
            "perspective":         perspective,
            "played_san":          facts.get("played_san") or "",
            "best_san":            facts.get("best_move_san") or "",
        },
        "state_key": _freeze_state_key({
            "principle_id":     "END_ROOK_BEHIND_PASSER",
            "phase":            facts.get("phase") or "endgame",
            "intent_type":      "tarrasch_rule",
            "focal_squares":    (chess.square_name(passer_sq), chess.square_name(best_move.to_square)),
            "perspective":      perspective,
            "involved_piece":   "rook",
            "best_move_family": "rook_move",
        }),
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_san],
    }


# ── Helper: count pawns on a file for a color ──────────────────────
def _pawns_on_file(board: chess.Board, file_: int, color: chess.Color) -> int:
    """Count own pawns on a given file. Used by OP_BISHOP_TRADE_DOUBLES_PAWN
    to detect when a recapture would create (or extend) doubled pawns."""
    count = 0
    for rank in range(8):
        sq = chess.square(file_, rank)
        p = board.piece_at(sq)
        if p and p.piece_type == chess.PAWN and p.color == color:
            count += 1
    return count


# ── Detector #27: OP_BISHOP_TRADE_DOUBLES_PAWN ──────────────────────
#
# The classic English / Nimzo-Indian / Vienna structural concession:
# Bxc3 → bxc3 (or Bxf6 → gxf6), where the player trades their bishop
# for an enemy minor piece and forces the opponent to recapture with
# a pawn that creates doubled pawns on that file. Long-term target.
#
# Fires when:
#   1. Phase in (opening, middlegame). Cross-opening pattern, but the
#      teaching value is highest while pawn structures are still fluid.
#   2. Played move is a CAPTURE.
#   3. Mover's piece is a BISHOP.
#   4. Captured piece is an enemy MINOR (knight or bishop).
#   5. After the played move, the opponent's CHEAPEST legal recapture
#      onto the capture square is a PAWN (i.e., the SEE recapture sequence
#      starts with a pawn). This is the "forced recapture" definition.
#   6. The pawn that would recapture comes from a DIFFERENT file than
#      the capture square (so the recapture is a diagonal pawn move
#      that CREATES doubled pawns on the capture-square's file).
#   7. After the hypothetical recapture, the capture-square's file
#      contains ≥2 enemy pawns (the doubled-pawn outcome).
#   8. The capture square is not already on a file with multiple enemy
#      pawns BEFORE the trade — otherwise we'd fire on a position that
#      was already doubled (no teaching value).
#
# Edge cases enumerated:
#   A. Captured piece is the queen / rook — different lesson (material gain).
#      Filter to minor pieces only.
#   B. The recapture COULD be a non-pawn (e.g., bishop trade where a
#      queen, rook, or other minor can also recapture). We only fire
#      when the pawn IS the engine's preferred recapture or the only
#      legal recapture. For v1: fire when ALL pawn-recaptures from
#      adjacent files would double, AND there are no non-pawn
#      recaptures of equal or higher value (pawn recapture would be
#      the rational choice).
#   C. The bishop is captured back by something other than a pawn
#      (e.g., the opponent has a rook on c-file ready to recapture
#      with Rxc3). Don't fire — the pawn isn't forced.
#   D. The trade is SEE-losing for the mover (e.g., they sacrificed
#      a bishop for a pawn). Don't fire — different lesson.
#   E. Eval bracket — drop already-winning positions per existing
#      pedagogical-purity pattern.
#   F. SAN parse failures — return None.
#   G. Same-file pawn recapture (rare, possible with en passant
#      mechanics?) — would NOT double pawns, don't fire.
def _p_op_bishop_trade_doubles_pawn(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when the player's bishop takes an enemy minor on a square
    whose forced pawn recapture doubles the opponent's pawns on that
    file. The Bxc3 / Bxf6 structural-concession pattern."""
    if facts.get("phase") not in ("opening", "middlegame"):
        return None

    # Played move must be a capture by a bishop.
    if not facts.get("is_capture"):
        return None
    if facts.get("moving_piece_type") != "bishop":
        return None

    # Captured piece must be a minor (knight or bishop).
    captured = facts.get("captured_piece_type")
    if captured not in ("knight", "bishop"):
        return None

    played_san = _normalize_san(facts.get("played_san") or "")
    if not played_san:
        return None

    # Eval bracket — drop already-winning per existing pattern.
    eval_before_white_pov = facts.get("eval_before_cp")
    if eval_before_white_pov is not None:
        side_white = facts.get("moving_piece_color") == "white"
        stm_eval = eval_before_white_pov if side_white else -eval_before_white_pov
        if stm_eval > 300:
            return None

    try:
        played_move = board_before.parse_san(played_san)
    except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
        return None

    target_sq = played_move.to_square
    from_sq = played_move.from_square
    us = board_before.turn
    them = not us
    target_file = chess.square_file(target_sq)

    # Edge case D — the trade must not be SEE-losing (i.e., bishop for
    # less than equivalent material). If the bishop is captured back
    # cleanly with material loss, that's a different lesson.
    played_see = _see_for_played_move(board_before, played_move)
    if played_see is not None and played_see < -50:
        # Bishop-for-pawn-style sacrifice — different lesson.
        return None

    # Edge case H — opponent's pawns on target_file BEFORE the trade
    # must NOT already include multiple pawns. Otherwise we'd fire on
    # an already-doubled file, removing the "you CREATED doubling"
    # teaching. Note we count BEFORE the move because the captured
    # piece on target_sq is a knight/bishop, not a pawn — but we still
    # want to compare apples-to-apples.
    enemy_pawns_on_target_file_before = _pawns_on_file(board_before, target_file, them)
    if enemy_pawns_on_target_file_before >= 2:
        return None

    # Now simulate the played move on a copy of the board and look at
    # what the OPPONENT's cheapest legal recapture onto target_sq is.
    board_after = board_before.copy()
    board_after.push(played_move)

    # Enumerate opponent's legal recaptures onto target_sq.
    pawn_recapturers: List[int] = []
    non_pawn_recapturers: List[int] = []
    for move in board_after.legal_moves:
        if move.to_square != target_sq:
            continue
        if not board_after.is_capture(move):
            continue
        piece = board_after.piece_at(move.from_square)
        if not piece or piece.color != them:
            continue
        if piece.piece_type == chess.PAWN:
            pawn_recapturers.append(move.from_square)
        else:
            non_pawn_recapturers.append(move.from_square)

    # Edge case C — must have at least one pawn recapture available.
    if not pawn_recapturers:
        return None

    # Edge case B — if a NON-pawn recapture is available AND its piece
    # value is comparable to or cheaper than a pawn (impossible since
    # pawn is the cheapest piece), pawn is preferred. But if a non-pawn
    # is also legal, we need a tie-breaker. For v1: still fire (because
    # in practice the engine still often chooses bxc3 to keep pieces
    # active, AND the doubled-pawn LESSON is the same). However, if
    # the engine's BEST move (what opponent would actually play) is a
    # non-pawn recapture, the doubled-pawn structure never materialises
    # in the played game — drop those cases.
    #
    # Simpler v1 gate: fire when the pawn recapture is from a
    # DIFFERENT FILE than the target (so it would create doubled
    # pawns). If multiple pawn recapturers exist, pick the one from
    # an adjacent file (the one that creates doubling).
    doubling_recapturers: List[int] = []
    for pawn_sq in pawn_recapturers:
        if chess.square_file(pawn_sq) != target_file:
            doubling_recapturers.append(pawn_sq)

    # Edge case G — same-file pawn recapture would NOT double pawns.
    # If only same-file recaptures exist, skip.
    if not doubling_recapturers:
        return None

    # Verify the post-recapture state would have ≥2 enemy pawns on
    # target_file. Simulate one of the doubling recaptures.
    sample_pawn_sq = doubling_recapturers[0]
    board_check = board_after.copy()
    # Find the matching legal move and push it.
    sim_move = None
    for move in board_check.legal_moves:
        if move.from_square == sample_pawn_sq and move.to_square == target_sq:
            sim_move = move
            break
    if sim_move is None:
        return None
    board_check.push(sim_move)
    enemy_pawns_after = _pawns_on_file(board_check, target_file, them)
    if enemy_pawns_after < 2:
        return None

    # Compute engine endorsement — was this trade engine-preferred?
    best_san_raw = _normalize_san(facts.get("best_move_san") or "")
    if best_san_raw and best_san_raw == played_san:
        endorsement = "best"
    else:
        # Even if not engine-best, the structural lesson still fires
        # (educationally — "here's what this trade DOES to their
        # pawns"). Use top_n bucket so cue_top_n voice runs.
        endorsement = "top_n"

    recapture_file_letter = chess.FILE_NAMES[target_file]

    return {
        "principle_id": "OP_BISHOP_TRADE_DOUBLES_PAWN",
        "evidence": {
            "bishop_from_square":   chess.square_name(from_sq),
            "capture_square":       chess.square_name(target_sq),
            "captured_piece_type":  captured,
            "recapture_pawn_from":  chess.square_name(sample_pawn_sq),
            "doubled_pawn_file":    recapture_file_letter,
            "enemy_pawns_after_on_file": enemy_pawns_after,
            "perspective":          "creating" if facts.get("mover_is_user") else "conceding",
            "played_san":           facts.get("played_san") or "",
            "best_san":             facts.get("best_move_san") or "",
        },
        "state_key": _freeze_state_key({
            "principle_id":     "OP_BISHOP_TRADE_DOUBLES_PAWN",
            "phase":            facts.get("phase") or "opening",
            "intent_type":      "structural_concession",
            "focal_squares":    (chess.square_name(target_sq), recapture_file_letter),
            "involved_piece":   "bishop",
            "best_move_family": "BxN",
        }),
        "engine_endorsement": endorsement,
        "aligned_moves_offered": [played_san],
    }


# ── Detector #28: OP_F2_F7_STRIKE ───────────────────────────────────
#
# The classic Fried-Liver / Légal-trap / Scholar's-mate-defense theme:
# capture on f7 (white attacker) or f2 (black attacker) — the square
# is defended only by the king in the starting position, and many
# opening blunders leave it that way through the first 10–15 moves.
#
# Fires when:
#   1. Phase in (opening, middlegame).
#   2. Played move is a CAPTURE.
#   3. Capture square is f7 (when mover is white) OR f2 (when mover
#      is black). Geometric definition of "the weak square."
#   4. Before the played move, the ONLY defender of the capture
#      square was the enemy king. (If a knight / bishop / rook also
#      defends, the strike is no longer thematic — it's a standard
#      trade.)
#   5. The played move's SEE is non-negative (the strike actually
#      wins material — sacrifices that fail SEE are a different
#      pattern, e.g., Greek Gift, and need their own detector).
#   6. Eval bracket — drop already-winning STM > +300cp.
#
# Edge cases enumerated:
#   A. The capture is a pure piece exchange (e.g., Nxf7 by a knight
#      that's also defended adequately) — caught by SEE >= 0.
#   B. f7/f2 has another defender (a knight on c6 defends f7 in some
#      positions; bxc6 first might be needed). Don't fire.
#   C. SAN parse failures — return None safely.
#   D. Mover_is_user not relevant here — the lesson applies symmetrically.
#      But the resolver detail flips voice (you struck / they struck).
#   E. Endgame phase — exclude. f7/f2 weakness vanishes once king
#      castles + middlegame trades complete.
#   F. The captured piece is a pawn (e.g., exf7 from e6) — fire.
#      The thematic teaching IS about the f-square, not what's on it.
#      But if there's another piece on f7 (a pawn that was pushed
#      there from f6, say), we still fire — same square, same lesson.
#   G. f7 / f2 attacked but not captured (e.g., Bc4 eyes f7) — don't
#      fire. v1 covers captures only; threat-only is a future v2.
def _p_op_f2_f7_strike(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when the player captures on f7 (white) or f2 (black) and
    the strike square was defended only by the enemy king."""
    if facts.get("phase") not in ("opening", "middlegame"):
        return None
    if not facts.get("is_capture"):
        return None

    own_color_str = facts.get("moving_piece_color")
    if own_color_str not in ("white", "black"):
        return None
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    enemy_color = not own_color

    # f7 if mover is white, f2 if mover is black.
    strike_sq_name = "f7" if own_color == chess.WHITE else "f2"
    target = facts.get("target_square") or ""
    if target != strike_sq_name:
        return None

    played_san = _normalize_san(facts.get("played_san") or "")
    if not played_san:
        return None

    # Eval bracket — drop already-winning per existing pattern.
    eval_before_white_pov = facts.get("eval_before_cp")
    if eval_before_white_pov is not None:
        side_white = (own_color == chess.WHITE)
        stm_eval = eval_before_white_pov if side_white else -eval_before_white_pov
        if stm_eval > 300:
            return None

    try:
        played_move = board_before.parse_san(played_san)
    except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
        return None

    strike_sq = chess.parse_square(strike_sq_name)

    # Edge case B — defenders BEFORE the move must be only the king.
    defenders = board_before.attackers(enemy_color, strike_sq)
    non_king_defenders = []
    has_king_defender = False
    for sq in defenders:
        p = board_before.piece_at(sq)
        if not p:
            continue
        if p.piece_type == chess.KING:
            has_king_defender = True
        else:
            non_king_defenders.append(sq)
    if non_king_defenders:
        return None
    if not has_king_defender:
        # The king doesn't even defend the strike square — likely the
        # king already moved off its starting rank. The thematic lesson
        # ("the only defender is the king") doesn't apply. Skip.
        return None

    # Edge case A — SEE must be non-negative (the strike wins material).
    played_see = _see_for_played_move(board_before, played_move)
    if played_see is None:
        # Not a capture (shouldn't reach here since is_capture is set),
        # bail.
        return None
    if played_see < 0:
        # Sacrifice that fails SEE — different lesson (Greek Gift etc).
        return None

    enemy_king_sq = board_before.king(enemy_color)
    if enemy_king_sq is None:
        return None

    # Engine endorsement — if the played move IS the engine's best,
    # full endorsement. Otherwise the lesson is still teachable
    # (top_n) — the capture exists, the geometric pattern holds.
    best_san_raw = _normalize_san(facts.get("best_move_san") or "")
    if best_san_raw and best_san_raw == played_san:
        endorsement = "best"
    elif played_see > 0:
        # Material-winning strike — even if not engine #1, the lesson
        # is real. Voice will use cue_top_n.
        endorsement = "top_n"
    else:
        # Even-trade strike (SEE == 0). Less material-claim teaching.
        endorsement = "absent"

    moving_piece_sq = played_move.from_square

    return {
        "principle_id": "OP_F2_F7_STRIKE",
        "evidence": {
            "strike_square":          strike_sq_name,
            "attacker_from_square":   chess.square_name(moving_piece_sq),
            "attacker_piece_type":    facts.get("moving_piece_type") or "",
            "captured_piece_type":    facts.get("captured_piece_type") or "",
            "enemy_king_square":      chess.square_name(enemy_king_sq),
            "see_cp":                 played_see,
            "perspective":            "attacker" if facts.get("mover_is_user") else "defender",
            "played_san":             facts.get("played_san") or "",
            "best_san":               facts.get("best_move_san") or "",
        },
        "state_key": _freeze_state_key({
            "principle_id":     "OP_F2_F7_STRIKE",
            "phase":            facts.get("phase") or "opening",
            "intent_type":      "tactical_attack",
            "focal_squares":    (strike_sq_name, chess.square_name(enemy_king_sq)),
            "involved_piece":   facts.get("moving_piece_type") or "",
            "best_move_family": "capture_on_weak_square",
        }),
        "engine_endorsement": endorsement,
        "aligned_moves_offered": [played_san],
    }


# ── Helper: is a square "safe" for a piece of given color? ──────────
def _square_is_safe_for_piece(
    board: chess.Board,
    target_sq: int,
    piece_color: chess.Color,
    piece_value_cp: int,
) -> bool:
    """True if a piece of `piece_color` and `piece_value_cp` could
    occupy `target_sq` without losing material.

    Implementation: simulate the piece on target_sq (assume it's there
    after a move) and check whether the OPPONENT'S SEE on target_sq
    wins more than 0. If they can win material, square is unsafe.

    Note: this assumes the piece is ALREADY on target_sq (i.e., we've
    moved it there). For knight-move-safety we set up a hypothetical
    board with the knight on target_sq and ask: can the opponent capture
    it for material?
    """
    enemy_color = not piece_color
    # Compute SEE on target_sq with enemy as initiator.
    see = static_exchange_eval(board, target_sq, enemy_color)
    # SEE is from initiator's POV — positive means enemy wins material.
    # The piece itself sitting on target_sq IS the material at stake.
    # If enemy SEE > 0 (they net material), the square is unsafe.
    # Threshold of 50cp matches EXCHANGE_LOSS_THRESHOLD_CP for
    # consistency with other detectors.
    return see <= 50


# ── Detector #29: OP_TRAPPED_KNIGHT ─────────────────────────────────
#
# A knight is "trapped" when EVERY legal destination square either
# (a) is attacked by an enemy piece with insufficient defense, OR
# (b) would lose material on SEE. Combined: every escape is unsafe.
#
# This is distinct from OP_KNIGHT_ON_RIM (which fires on opening-
# development-to-rim regardless of mobility). TRAPPED_KNIGHT is
# about LOSS OF MOBILITY caused by the opponent's structure — a
# Nh5 attacked by g4-g5 with no safe retreat, or a Na5 cornered
# by b4-c3-d4 with no return path.
#
# Fires when:
#   1. Phase in (opening, middlegame). Endgames have different knight
#      patterns (e.g., shepherd / blockader) so excluded.
#   2. Player has at least one knight whose every legal-move
#      destination is unsafe.
#   3. The knight isn't already captured (obviously).
#   4. The knight has at least one pseudo-legal destination (a knight
#      with NO legal moves at all is either pinned — different lesson —
#      or boxed by own pieces, also different). If literally zero
#      legal moves: skip; this is a state-entry detector for the
#      "every option is unsafe" case.
#   5. eval bracket: drop already-winning (STM > +300cp) per pedagogy.
#
# match_kind = state_entry: the trapped state can hold for several
# moves before the knight is lost. State_key (knight_square + phase)
# dedupes — same trapped knight, one lesson.
#
# Edge cases enumerated:
#   A. Knight has NO legal moves at all (pinned, blocked by own
#      pieces only). Different lesson. Skip.
#   B. Knight could be defended ENOUGH that SEE-safe on every square
#      (e.g., own queen + bishop + rook covering its destinations).
#      Don't fire — it's not really trapped.
#   C. Knight could be CAPTURED-then-replaced safely (defended on its
#      current square). Doesn't matter — the question is whether it
#      can MOVE. We don't fire on "your knight is defended but stuck"
#      because that's still a lesson; the cue text covers it.
#   D. Two knights — fire on the first one detected. State_key keys on
#      the knight's square so a second trapped knight in the same
#      game re-fires.
#   E. The "trapped" claim must include enemy attackers on the
#      knight's CURRENT square too — if the knight is currently
#      hanging AND has no safe move, it's about to be won. Don't
#      special-case this; the trapped condition holds.
#   F. SAN-parse-required: NO. The detector doesn't need to parse
#      the played move; it inspects the board state.
#   G. mover_is_user perspective: fire when the user's OWN knight
#      is trapped (cue_best path), OR when the OPPONENT'S knight is
#      trapped (a winnable position — different voice but same
#      pattern). For v1: fire only on the side-to-move's own knight.
#      The mover is the side whose knight just got cornered, OR the
#      side whose previous move trapped the opponent. We use
#      board.turn = side-to-move. If side-to-move has a trapped
#      knight, fire (they need to rescue it). If opponent has a
#      trapped knight, the mover could win it — that's a different
#      teaching surface and would conflict with TAC_HANGING_PIECE.
#      Keep v1 focused: own-knight-trapped only.
def _p_op_trapped_knight(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when the side-to-move has a knight whose every legal
    destination is unsafe — the knight has no safe square."""
    if facts.get("phase") not in ("opening", "middlegame"):
        return None

    # Eval bracket — drop already-winning per pedagogy.
    eval_before_white_pov = facts.get("eval_before_cp")
    if eval_before_white_pov is not None:
        own_color_str = facts.get("moving_piece_color")
        side_white = (own_color_str == "white")
        stm_eval = eval_before_white_pov if side_white else -eval_before_white_pov
        if stm_eval > 300:
            return None

    us = board_before.turn

    knight_value_cp = PIECE_VALUE_CP[chess.KNIGHT]
    # Find every own knight.
    own_knight_squares = list(board_before.pieces(chess.KNIGHT, us))
    if not own_knight_squares:
        return None

    # For each knight, compute its legal destinations and check safety.
    for knight_sq in own_knight_squares:
        # Enumerate legal moves originating from knight_sq.
        legal_destinations = []
        for move in board_before.legal_moves:
            if move.from_square != knight_sq:
                continue
            # Sanity — should be a knight move (board.legal_moves
            # already filters by piece on from_square).
            legal_destinations.append(move.to_square)

        # Edge case A — knight has zero legal moves. Pinned or blocked
        # by own pieces. Different lesson; skip.
        if not legal_destinations:
            continue

        # Check safety of each destination. A destination is "safe" if
        # the knight could land there without losing material to a
        # forced recapture.
        any_safe = False
        unsafe_destinations: List[int] = []
        for dest_sq in legal_destinations:
            # Simulate: push the candidate move and check whether the
            # opponent's SEE on dest_sq wins material on the knight.
            # We find the matching legal Move object for this dest.
            sim_move = None
            for move in board_before.legal_moves:
                if move.from_square == knight_sq and move.to_square == dest_sq:
                    sim_move = move
                    break
            if sim_move is None:
                continue
            board_after_sim = board_before.copy()
            board_after_sim.push(sim_move)
            # Now opponent is to move. Their SEE on dest_sq tells us
            # if they win material.
            opp_see = static_exchange_eval(board_after_sim, dest_sq, not us)
            if opp_see <= 50:
                # This destination is safe — they don't win meaningful
                # material. Knight has an escape.
                any_safe = True
                break
            else:
                unsafe_destinations.append(dest_sq)

        if any_safe:
            continue

        # Every legal destination is unsafe — knight is trapped.
        # Also confirm at least one ENEMY attacker on the knight's
        # current square (otherwise the knight isn't actually under
        # threat — the "trapped but unattacked" case is less urgent
        # and is covered by other pattern detectors). This guards
        # against false fires on closed positions where the knight
        # has no good square but no enemy threat either.
        enemy_attackers_on_knight = list(board_before.attackers(not us, knight_sq))
        if not enemy_attackers_on_knight:
            continue

        # Found a trapped knight. Build evidence.
        # Aligned moves: any move that resolves the trap. Hard to
        # enumerate concretely — skip the aligned_moves list (use
        # the gate_policy=endorsement_preferred path).
        endorsement_word = "absent"  # default — engine prefers something
        best_san_raw = _normalize_san(facts.get("best_move_san") or "")
        if best_san_raw:
            # If engine's best move ORIGINATES from the trapped knight,
            # the engine sees a rescue — mark as best.
            try:
                best_move = board_before.parse_san(best_san_raw)
                if best_move.from_square == knight_sq:
                    endorsement_word = "best"
            except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError):
                pass

        # List enemy attackers for evidence (helps resolver detail
        # surface "they're hit by the pawn on g4" etc).
        enemy_attacker_squares = [chess.square_name(s) for s in enemy_attackers_on_knight]

        return {
            "principle_id": "OP_TRAPPED_KNIGHT",
            "evidence": {
                "trapped_knight_square":   chess.square_name(knight_sq),
                "knight_color":            "white" if us == chess.WHITE else "black",
                "legal_destination_count": len(legal_destinations),
                "enemy_attacker_squares":  enemy_attacker_squares,
                "best_san":                facts.get("best_move_san") or "",
            },
            "state_key": _freeze_state_key({
                "principle_id":     "OP_TRAPPED_KNIGHT",
                "phase":            facts.get("phase") or "opening",
                "intent_type":      "piece_safety",
                "focal_squares":    (chess.square_name(knight_sq),),
                "involved_piece":   "knight",
                "best_move_family": "rescue_or_trade",
            }),
            "engine_endorsement": endorsement_word,
            "aligned_moves_offered": [best_san_raw] if best_san_raw and endorsement_word == "best" else [],
        }

    return None


# ── Detector #23: END_KING_ACTIVE ───────────────────────────────────
#
# Edge cases enumerated:
#   1. Endgame phase only.
#   2. Own king is on back rank (rank 1 for white, rank 8 for black) —
#      passive position.
#   3. State-entry match: fires the first move this state holds
#      (V5 wiring suppresses subsequent fires per once_per_state_entry).
def _p_end_king_active(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires in endgame when own king is still on its back rank.

    Gated to ACTUAL king moves (2026-06-23): the cue is rendered as
    "{played_san}. Activate the king …", so firing on a non-king move
    produced misleading captions like "h6. Activate the king." — as if
    the pawn push activated the king. The once-per-game king-activation
    lesson lands correctly when it accompanies the king step itself.
    """
    if facts.get("phase") != "endgame":
        return None
    if facts.get("moving_piece_type") != "king":
        return None
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    king_sq = board_before.king(own_color)
    if king_sq is None:
        return None
    king_rank = chess.square_rank(king_sq)
    back_rank = 0 if own_color == chess.WHITE else 7
    if king_rank != back_rank:
        return None
    # The played king move must actually go TOWARD the centre, so the cue
    # ("Activate the king — the centre is where it fights") matches the move.
    # Without this, Kh1->h2 (off the back rank but toward the rim) earned the
    # centre cue. Chebyshev distance to the central 4x4 (file/rank 3.5). 2026-06-23.
    try:
        _pm = board_before.parse_san(facts.get("played_san") or "")
        _from_d = max(abs(chess.square_file(king_sq) - 3.5),
                      abs(chess.square_rank(king_sq) - 3.5))
        _to_d = max(abs(chess.square_file(_pm.to_square) - 3.5),
                    abs(chess.square_rank(_pm.to_square) - 3.5))
        if _to_d >= _from_d:
            return None
    except Exception:
        pass
    # Aligned moves: king moves that LEAVE the back rank (must step off).
    aligned: List[str] = []
    for move in board_before.legal_moves:
        piece = board_before.piece_at(move.from_square)
        if not piece or piece.piece_type != chess.KING or piece.color != own_color:
            continue
        # "Activate the king - the centre is where it fights." Leaving the
        # back rank is not the same thing: Kg1-h2 is off the back rank and
        # further from the middle than it started. Offering it as the aligned
        # move made the engine look like it endorsed centralisation when it
        # had endorsed a sideways shuffle -- 21.7% of this principle's
        # best-endorsed fires recommended a move that did not centralise.
        if _king_steps_toward_centre(move):
            aligned.append(_normalize_san(board_before.san(move)))
    endorsement = _principle_engine_endorsement(aligned, facts.get("best_move_san"))
    return {
        "principle_id": "END_KING_ACTIVE",
        "evidence": {
            "king_square": chess.square_name(king_sq),
        },
        # END_KING_ACTIVE is a one-time-per-game lesson (catalog declares
        # once_per_game). state_key is included for consistency but the
        # suppression layer keys on principle_id when policy is
        # once_per_game.
        "state_key": _freeze_state_key({
            "principle_id":     "END_KING_ACTIVE",
            "phase":            "endgame",
            "intent_type":      "king_activation",
            "focal_squares":    (chess.square_name(king_sq),),
            "involved_piece":   "king",
            "best_move_family": "K_move",
        }),
        "engine_endorsement": endorsement,
        "aligned_moves_offered": aligned[:5],
    }


# ── Detector #24: MID_KING_SAFETY ───────────────────────────────────
#
# Edge cases enumerated:
#   1. Middlegame phase only.
#   2. Own king is castled — on g1/h1/c1/b1 (white) or g8/h8/c8/b8 (black).
#   3. At least one pawn in front of king (1-square ahead, in the
#      king's file + adjacent files) is MISSING from the player's
#      pawns. Captures the "loose king pawns" structural weakness.
#   4. State-entry match: fires once per state-entry per game.
def _p_mid_king_safety(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires in middlegame when own castled king has missing front
    pawns (a structural weakness — opponent can attack through gaps)."""
    if facts.get("phase") != "middlegame":
        return None
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    king_sq = board_before.king(own_color)
    if king_sq is None:
        return None
    castled_squares = (
        {chess.G1, chess.C1, chess.H1, chess.B1, chess.F1}
        if own_color == chess.WHITE
        else {chess.G8, chess.C8, chess.H8, chess.B8, chess.F8}
    )
    if king_sq not in castled_squares:
        return None
    king_file = chess.square_file(king_sq)
    pawn_rank = 1 if own_color == chess.WHITE else 6
    files_to_check = [f for f in (king_file - 1, king_file, king_file + 1) if 0 <= f < 8]
    pawn_missing = 0
    for f in files_to_check:
        sq = chess.square(f, pawn_rank)
        p = board_before.piece_at(sq)
        if not (p and p.piece_type == chess.PAWN and p.color == own_color):
            pawn_missing += 1
    if pawn_missing == 0:
        return None
    # gate_policy endorsement_preferred — we don't compute aligned moves
    # precisely (would require defensive-move classification). Use
    # binary endorsement based on whether engine prefers any move at all.
    return {
        "principle_id": "MID_KING_SAFETY",
        "evidence": {
            "king_square": chess.square_name(king_sq),
            "front_pawns_missing": pawn_missing,
        },
        "engine_endorsement": "absent",  # always uses cue_absent voice
        "aligned_moves_offered": [],
    }


# ── Detector #25: MID_KEEP_ATTACKERS ────────────────────────────────
#
# Edge cases enumerated:
#   1. Played move is a capture (must trade something).
#   2. The trade results in is_exchange_losing OR cp_loss >= 50.
#   3. The captured piece in board_before was NOT attacking any own
#      piece (so the player traded a "non-attacker" — likely traded
#      their own attacker for a defender, or worse).
#   4. cp_loss_strict implicit via gate above.
#
# v1 LIMITATION: precise "attacker" / "defender" identification
# requires intent analysis. This is a simple proxy that should fire
# on obvious cases and miss subtle ones; corpus audit will tune.
def _p_mid_keep_attackers(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires on a losing capture trade where the player traded their
    own attacker rather than the opponent's. v1 proxy: any capture
    move with cp_loss ≥ 50 AND engine prefers something else."""
    if facts.get("phase") != "middlegame":
        return None
    if not facts.get("is_capture"):
        return None
    if (facts.get("cp_loss") or 0) < 50:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    best = _normalize_san(facts.get("best_move_san") or "")
    if not (best and best != played):
        return None
    return {
        "principle_id": "MID_KEEP_ATTACKERS",
        "evidence": {
            "trade_made": played,
            "engine_alternative": best,
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best],
    }


# ── Detector #26: DEF_TRADE_ATTACKERS ───────────────────────────────
#
# Edge cases enumerated:
#   1. Engine's #1 is a capture (player should have traded).
#   2. The captured piece (best_move's target) was attacking own
#      side in board_before — i.e., trading it removes an attacker.
#   3. Player played a non-capture / different capture.
#   4. cp_loss_strict (≥30).
def _p_def_trade_attackers(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when engine's #1 is to capture an enemy piece that's
    currently attacking own side, and player played something else."""
    if facts.get("phase") != "middlegame":
        return None
    if (facts.get("cp_loss") or 0) < 30:
        return None
    best_raw = facts.get("best_move_san") or ""
    if "x" not in best_raw:
        return None  # best move is not a capture
    target = _move_target_from_san(best_raw)
    if not target:
        return None
    target_sq = chess.parse_square(target)
    captured_piece = board_before.piece_at(target_sq)
    if not captured_piece:
        return None
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    if captured_piece.color == own_color:
        return None  # not an enemy piece (shouldn't happen)
    # Does the captured enemy piece attack any own piece in board_before?
    attacks = board_before.attacks(target_sq)
    attacker_squares = [s for s in attacks
                        if board_before.piece_at(s) and
                        board_before.piece_at(s).color == own_color]
    if not attacker_squares:
        return None  # captured piece wasn't attacking anything of ours
    played = _normalize_san(facts.get("played_san") or "")
    best_norm = _normalize_san(best_raw)
    if played == best_norm:
        return None
    return {
        "principle_id": "DEF_TRADE_ATTACKERS",
        "evidence": {
            "engine_capture": best_raw,
            "attacker_square": target,
            "attacker_piece": PIECE_TYPE_NAMES.get(captured_piece.piece_type, "piece"),
            "attacks_own_pieces_at": [chess.square_name(s) for s in attacker_squares],
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_norm],
    }


# ── Detector #27: TAC_SKEWER_PATTERN ────────────────────────────────
#
# Edge cases enumerated:
#   1. Engine's #1 is a check (+ suffix, not # — that's TAC_BACK_RANK).
#   2. The checking piece lands on a line (rank/file/diagonal) that
#      includes the enemy king and extends past it to an enemy piece.
#   3. The enemy piece behind the king is valuable (≥ rook).
#   4. Player played something else.
#   5. cp_loss_strict (≥30).
def _p_tac_skewer_pattern(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires when engine's #1 is a check that exposes a piece behind
    the king on the same line — classic skewer."""
    if (facts.get("cp_loss") or 0) < 30:
        return None
    best_raw = facts.get("best_move_san") or ""
    if not (best_raw.endswith("+") and not best_raw.endswith("#")):
        return None
    target = _move_target_from_san(best_raw)
    if not target:
        return None
    target_sq = chess.parse_square(target)
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    enemy_color = not own_color
    enemy_king_sq = board_before.king(enemy_color)
    if enemy_king_sq is None:
        return None
    # Is target_sq on the same line as enemy king (rank/file/diagonal)?
    tf, tr = chess.square_file(target_sq), chess.square_rank(target_sq)
    kf, kr = chess.square_file(enemy_king_sq), chess.square_rank(enemy_king_sq)
    df = kf - tf
    dr = kr - tr
    # Determine direction unit vector
    if df == 0 and dr == 0:
        return None
    if df == 0:
        step_f, step_r = 0, (1 if dr > 0 else -1)
    elif dr == 0:
        step_f, step_r = (1 if df > 0 else -1), 0
    elif abs(df) == abs(dr):
        step_f = 1 if df > 0 else -1
        step_r = 1 if dr > 0 else -1
    else:
        return None  # not on a line
    # Walk past king in the same direction; find first piece
    behind_f, behind_r = kf + step_f, kr + step_r
    behind_piece = None
    behind_sq = None
    while 0 <= behind_f < 8 and 0 <= behind_r < 8:
        sq = chess.square(behind_f, behind_r)
        p = board_before.piece_at(sq)
        if p:
            if p.color == enemy_color and p.piece_type in (chess.ROOK, chess.QUEEN):
                behind_piece = p
                behind_sq = sq
            break
        behind_f += step_f
        behind_r += step_r
    if behind_piece is None:
        return None
    played = _normalize_san(facts.get("played_san") or "")
    best_norm = _normalize_san(best_raw)
    if played == best_norm:
        return None
    return {
        "principle_id": "TAC_SKEWER_PATTERN",
        "evidence": {
            "checking_move": best_raw,
            "enemy_king_square": chess.square_name(enemy_king_sq),
            "behind_piece_square": chess.square_name(behind_sq),
            "behind_piece_type": PIECE_TYPE_NAMES.get(behind_piece.piece_type, "piece"),
        },
        "engine_endorsement": "best",
        "aligned_moves_offered": [best_norm],
    }


# ── Detector #28: MID_BAD_BISHOP ────────────────────────────────────
#
# Edge cases enumerated:
#   1. State-entry match: any move in middlegame where own bishop is
#      "bad" — defined as ≥4 own pawns on the same color squares as
#      the bishop.
#   2. cp_loss gate not strict; this is a long-term principle.
#   3. endorsement_preferred — fires with cue_absent when engine
#      doesn't endorse rerouting the bishop this move.
def _p_mid_bad_bishop(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> Optional[Dict[str, Any]]:
    """Fires in middlegame when own bishop is blocked by ≥4 same-
    color own pawns (a structural bad bishop)."""
    if facts.get("phase") != "middlegame":
        return None
    own_color_str = facts.get("moving_piece_color")
    own_color = chess.WHITE if own_color_str == "white" else chess.BLACK
    bad_bishop_sq = None
    pawn_count = 0
    # A bad bishop must be DEVELOPED but trapped — not still on its home square.
    # Audit (2026-06-20): 69/100 firings were the undeveloped home-square bishop
    # (e.g. f8 with 7 same-colour pawns) — that's "develop it", not "bad bishop".
    _home_bishop_sq = {chess.C1, chess.F1} if own_color == chess.WHITE else {chess.C8, chess.F8}
    for bsq in board_before.pieces(chess.BISHOP, own_color):
        if bsq in _home_bishop_sq:
            continue
        bishop_sq_color = (chess.square_file(bsq) + chess.square_rank(bsq)) % 2
        same_color_pawns = 0
        for psq in board_before.pieces(chess.PAWN, own_color):
            if (chess.square_file(psq) + chess.square_rank(psq)) % 2 == bishop_sq_color:
                same_color_pawns += 1
        # Threshold raised 4 → 5 after audit pass #1: 4 same-color
        # pawns fires even on starting positions where no pawns
        # have been traded (every side starts with 4 on each colour).
        # 5+ catches the genuinely-locked-in cases.
        if same_color_pawns >= 5:
            # v91 (2026-05-25) — Parth fb_164108af2618. Previously this
            # detector fired on "5+ same-color pawns" alone, which
            # misfired on positions where the bishop is ALREADY active
            # outside the pawn chain (e.g. white Bishop on e5 in Parth's
            # case: 5 dark-square pawns total, but e5 is in the centre
            # with ~7 attack squares). A genuinely "bad" bishop is
            # locked BEHIND its own pawns — meaning its mobility is
            # restricted. Mobility check: count squares the bishop can
            # actually reach (including captures). Active bishops with
            # ≥4 legal squares are NOT bad — their teaching surface
            # would mislead a 1200 ("the bishop on e5 needs to reroute"
            # when it's already well-placed).
            bishop_attacks = board_before.attacks(bsq)
            # Subtract squares occupied by OWN pieces (can't move there)
            own_pieces_bb = board_before.occupied_co[own_color]
            mobility = chess.popcount(int(bishop_attacks) & ~int(own_pieces_bb))
            if mobility >= 4:
                continue
            bad_bishop_sq = bsq
            pawn_count = same_color_pawns
            break
    if bad_bishop_sq is None:
        return None
    return {
        "principle_id": "MID_BAD_BISHOP",
        "evidence": {
            "bad_bishop_square": chess.square_name(bad_bishop_sq),
            "same_color_pawn_count": pawn_count,
        },
        "engine_endorsement": "absent",
        "aligned_moves_offered": [],
    }


def _principles_violated(
    facts: Dict[str, Any],
    board_before: chess.Board,
) -> List[Dict[str, Any]]:
    """Run every shipped principle detector against the facts dict.
    Returns a list of evidence dicts for every principle that matches.

    Suppression (once_per_move / once_per_state_entry / once_per_game)
    and priority resolution happen at the V5 wiring layer, NOT here.
    The extractor stays pure: same input → same output every time.

    Catalog progress: 28 / 28 detectors live. Corpus audit will
    surface false positives and threshold mis-calibrations per
    detector; tuning happens after data lands, not before.
    """
    out: List[Dict[str, Any]] = []
    for detector in (
        _p_op_queen_out_early,
        _p_tac_fork_pattern,
        _p_tac_pin_pattern,
        _p_tac_discovered_pattern,
        _p_tac_hanging_piece,
        _p_op_knight_on_rim,
        _p_op_same_piece_twice,
        _p_op_not_castled,
        _p_op_pawn_heavy,
        _p_op_claim_center,
        _p_tac_defender_count,
        _p_def_most_attacked,
        _p_end_passed_pawn,
        _p_op_loose_king_pawns,
        _p_op_bishop_blocked,
        _p_op_finish_development,
        _p_tac_checks_captures_threats,
        _p_tac_back_rank,
        _p_tac_changed_after_move,
        _p_def_walk_king,
        _p_mid_rook_open_file,
        _p_mid_pawn_break,
        _p_end_king_active,
        _p_end_rule_of_square,   # added 2026-05-16 (Mohit signoff)
        _p_end_opposition,       # added 2026-05-17 (Mohit signoff) — king_move_required gate
        _p_end_rook_behind_passer, # added 2026-05-18 (Phase 4) — Tarrasch's rule, single-passer-only
        _p_end_pawn_traps_own_rook,  # added 2026-06-22 — pawn push that entombs your own rook (mobility collapse)
        _p_op_f2_f7_strike,               # added 2026-05-18 (Phase 6) — weak-king-square strike
        _p_op_trapped_knight,             # added 2026-05-18 (Phase 6) — knight with zero safe squares
        _p_mid_king_safety,
        _p_mid_keep_attackers,
        _p_def_trade_attackers,
        _p_tac_skewer_pattern,
        _p_op_material_edge_undeveloped,  # added 2026-10-12 — a piece up and still at home
        # MID_BAD_BISHOP and OP_BISHOP_TRADE_DOUBLES_PAWN are deliberately
        # NOT in this tuple. This list answers "what did the player do
        # wrong on this move", and neither of them can. Measured over 800
        # games / 24,660 moves on 2026-09-23, against a base rate of 56.4%
        # of all user moves being engine-approved:
        #
        #   MID_BAD_BISHOP                53.2% agreement   z = -0.8
        #   OP_BISHOP_TRADE_DOUBLES_PAWN  56.2% agreement   z = -0.0
        #
        # They fire at chance with respect to move quality, i.e. they carry
        # no information about whether the move was a mistake. That is not a
        # bug in either predicate -- a bad bishop is a standing condition of
        # the position, and it persisted across 11 consecutive moves in one
        # game while the player did nothing wrong. They were filed in the
        # wrong drawer, not broken.
        #
        # Both concepts stay measured, as slow-moving numbers per position,
        # in services/positional_snapshot.py (`bad_bishop_pawns` and
        # `doubled_pawns`). That is where a state belongs. The predicates
        # below are kept and still importable so the measurement above can
        # be reproduced.
        #
        # For contrast, the ones that look similar but are real detection
        # and therefore stay: MID_KING_SAFETY (47.1%, z = -9.0) and
        # OP_NOT_CASTLED (47.0%, z = -6.6) fire far more often on mistakes
        # than chance. Do not move those without re-measuring.
    ):
        try:
            ev = detector(facts, board_before)
        except Exception:
            # Detector crashes never break extract_facts. Same defensive
            # posture as the rest of the extractor.
            ev = None
        if ev:
            out.append(ev)
    return out


# ────────────────────────────────────────────────────────────────────
# Move-principle classifier (P2b — plan-behind-a-good-move + missed-opportunity)
# ────────────────────────────────────────────────────────────────────

_CENTER_SQUARES = {chess.D4, chess.E4, chess.D5, chess.E5}


def _is_outpost(board: chess.Board, move: chess.Move) -> bool:
    """Outpost via the CANONICAL detector (single source: shape_detectors.
    simulate_knight_outpost) — central files c-f, defended by an own piece, not
    currently pawn-attacked. My earlier standalone version was a DUPLICATE and WRONG
    (allowed rim files, so it called Na4/Nh4 'outposts'). Reuse, don't re-derive."""
    try:
        from services.shape_detectors import simulate_knight_outpost
        if not simulate_knight_outpost(board.fen(), board.san(move)):
            return False
        # The words built on this say no pawn can chase the knight, so that has
        # to be true. The detector only asks whether a pawn attacks it NOW,
        # which made a plain Nf3 or Nc6 "a strong square the opponent can't
        # easily challenge" (34 of ~600 opening cards, 2026-12-10).
        us, to = board.turn, move.to_square
        if (chess.square_rank(to) if us == chess.WHITE else 7 - chess.square_rank(to)) < 3:
            return False
        for pawn in board.pieces(chess.PAWN, not us):
            if abs(chess.square_file(pawn) - chess.square_file(to)) != 1:
                continue
            ahead = chess.square_rank(pawn) - chess.square_rank(to)
            if (ahead if us == chess.WHITE else -ahead) >= 1:
                return False
        return True
    except Exception:
        return False


def _classify_move_principle(board: chess.Board, move: Optional[chess.Move]) -> Optional[str]:
    """The transferable PRINCIPLE a move embodies, board-verified. Used to name the
    idea behind a good move ("develops, fighting for the center") and the idea behind
    the engine's better move on a missed opportunity ("Nf3 was calmer, developing").
    Returns center / develop / castle / rook_open_file, or None when no clean
    principle applies (the caption then stays generic — right-or-silent)."""
    if move is None:
        return None
    try:
        if board.is_castling(move):
            return "castle"
        pc = board.piece_at(move.from_square)
        if pc is None:
            return None
        # outpost (a knight no pawn can chase) is more specific + valuable than "center"
        if _is_outpost(board, move):
            return "outpost"
        if move.to_square in _CENTER_SQUARES and pc.piece_type in (
            chess.PAWN, chess.KNIGHT, chess.BISHOP,
        ):
            return "center"
        if pc.piece_type in (chess.KNIGHT, chess.BISHOP):
            r = chess.square_rank(move.from_square)
            if (pc.color == chess.WHITE and r == 0) or (pc.color == chess.BLACK and r == 7):
                return "develop"
        if pc.piece_type == chess.ROOK:
            f = chess.square_file(move.to_square)
            own_pawn = any(
                board.piece_at(chess.square(f, rr)) == chess.Piece(chess.PAWN, pc.color)
                for rr in range(8)
            )
            if not own_pawn:
                return "rook_open_file"
    except Exception:
        return None
    return None


# Mohit 2026-09-20: "language is too fancy, can it be very very very easy
# english ... i have a knight sitting at corner, so that for caption becomes my
# inactive piece, because it has no control on the attack happening ... the
# board doesn't tell that for everybody."
#
# Each of these is the WHY clause on a recommended move: "Bd3 was better -- it
# {phrase}". The old wording named the rule ("develops a piece", "takes the
# center") instead of saying what the move DOES for the player. A 900 does not
# know what developing is; that is why they did not do it. So each phrase now
# states the effect on the board in small words.
#
# "outpost" was already flagged as banned jargon here; the same objection
# applies to develop, center and open file, which were left in.
_REC_PRINCIPLE_PHRASE = {
    # NOT "puts a pawn ..." -- _classify_move_principle returns "center" for a
    # PAWN, KNIGHT or BISHOP landing on a centre square, so naming the piece
    # type would be false two thirds of the time. "moves into the middle" is
    # true for all three and avoids calling a pawn a piece.
    # Possessives are TEMPLATED, never baked in: this table is read for
    # the mover's own move, and the mover is not always the reader. Four
    # of these five said "your"/"his" outright, which was invisible while
    # best_move_why only ever rendered on user cards. The moment it
    # rendered on opponent cards, 288 of 2,739 of them (10.5%) told the
    # reader that the OPPONENT's piece was theirs -- flagged live by
    # Mohit on "They missed Nc6 - it puts your knight on a square where
    # no pawn can chase it away."
    #   {own}  the mover's own pieces        your / their / the
    #   {own2} the same, before a noun       your own / their own / its own
    #   {opp}  the side NOT moving           their / your / the opponent's
    # Render through _rec_principle_phrase(), never by direct lookup.
    "center": "moves into the middle, where it takes squares away from {opp} pieces",
    "develop": "brings a new piece into the game",
    "castle": "tucks {own} king away from the middle",
    # NOT "a line with no pawns" -- the classifier only checks that none of the
    # player's OWN pawns sit on that file; enemy pawns may still be there.
    "rook_open_file": "puts {own} rook on a line where none of {own2} pawns are in the way",
    "outpost": "puts {own} knight on a square where no pawn can chase it away",
}


def _rec_principle_phrase(
    principle: Optional[str],
    mover_is_user: Optional[bool],
) -> Optional[str]:
    """Fill _REC_PRINCIPLE_PHRASE's possessives for whoever moved.

    When the caller does not know who moved, the phrasing goes neutral
    rather than guessing -- the same rule _recommended_move_why already
    applies to _own. A neutral phrase is never wrong.
    """
    template = _REC_PRINCIPLE_PHRASE.get(principle or "")
    if not template:
        return None
    if mover_is_user is True:
        own, own2, opp = "your", "your own", "their"
    elif mover_is_user is False:
        own, own2, opp = "their", "their own", "your"
    else:
        own, own2, opp = "the", "its own", "the opponent's"
    return template.format(own=own, own2=own2, opp=opp)


# Below this static-exchange value on the target square, a capture is not a
# "trade" in any sense the player would recognise -- it loses material there.
# Measured over 500 analysed games: of 1,376 recommended captures that get a
# why, 506 were described as a trade, and 128 of those (25.3%) had a SEE at or
# below -50, 110 of them below -100. One of them was the flagged
# "Play Nxb5 - it trades his pawn", where the SEE is -200.
TRADE_FLOOR_CP = -50

# How much has to fall for "taking back costs him X" to be worth saying.
_RECAPTURE_COST_FLOOR_CP = 150


def _recapture_costs_him(
    board: chess.Board, move: chess.Move
) -> Optional[Tuple[str, str]]:
    """Prove that recapturing this capture loses the opponent something bigger.

    A capture whose exchange value is negative is usually a tactic: the piece
    guarding the square cannot afford to take. The flagged case is the shape --
    Nxb5 looks like it drops a knight to axb5, but that pawn is also the only
    thing keeping the a-file shut in front of an undefended rook, so after
    axb5 Rxa8 wins it outright.

    EVERY recapture has to lose something, because the opponent picks which
    one; the smallest such loss is reported, so the claim holds whichever he
    plays. Returns (piece name, square) or None.

    Uses legally_hanging_pieces -- the same exchange-truth authority the
    loose-piece card trusts -- which, unlike static_exchange_eval, does count
    a king recapture. That matters: SEE skips kings by design, so a rook
    sacrifice on f2 in front of a castled king reads as -200 when the true
    value is +150 (engine-confirmed, game 1d591f35 move 7).
    """
    try:
        after = board.copy(stack=False)
        after.push(move)
        recaptures = [
            reply for reply in after.legal_moves
            if after.is_capture(reply) and reply.to_square == move.to_square
        ]
        if not recaptures:
            # Nothing can take back at all. That is a different (and simpler)
            # story than a deflection, and the branches below tell it better.
            return None
        smallest = None
        for reply in recaptures:
            probe = after.copy(stack=False)
            probe.push(reply)
            hanging = legally_hanging_pieces(
                probe, not board.turn, _RECAPTURE_COST_FLOOR_CP
            )
            if not hanging:
                # He has a recapture that costs him nothing, so there is no
                # claim to make.
                return None
            best = max(hanging, key=lambda h: int(h.get("material_loss_cp") or 0))
            loss = int(best.get("material_loss_cp") or 0)
            if smallest is None or loss < smallest[0]:
                smallest = (loss, str(best.get("piece_type") or "piece"),
                            str(best.get("square") or ""))
        if smallest is None or not smallest[2]:
            return None
        return smallest[1], smallest[2]
    except Exception:
        return None


def _recapture_cost_target_is_undefended(
    board: chess.Board,
    move: Optional[chess.Move],
) -> Optional[Dict[str, Any]]:
    """The piece that taking back would cost them -- and is it undefended?

    _recapture_costs_him already finds "if he takes back it costs him the rook
    on a8". Mohit (fb_f6050ba76406) pointed out the teachable half is missing:
    WHICH piece has no defender. That is the scan a 900 can repeat -- look down
    the file for something nobody is guarding.

    Right-or-silent: the square is read off the board, so "nothing is defending
    it" is only said when it is true. Measured 2026-09-14, _recapture_costs_him
    fires on 12.56% of opponent moves and the named piece is genuinely
    undefended in 28% of those.
    """
    if move is None:
        return None
    try:
        found = _recapture_costs_him(board, move)
    except Exception:
        return None
    if not found:
        return None
    name, square = found
    try:
        sq = chess.parse_square(square)
    except (ValueError, TypeError):
        return None
    victim = board.piece_at(sq)
    if victim is None:
        return None
    if board.attackers(victim.color, sq):
        return None            # it IS defended -- do not claim otherwise
    return {"piece": name, "square": square}


def _opp_check_answered_by_hitting_it(
    board_before: chess.Board,
    move: Optional[chess.Move],
) -> Optional[Dict[str, Any]]:
    """A check where every legal answer also attacks the checking piece.

    fb_ca8cc3ec9c5f: "Opponent's Qb1+ is a major blunder." with no why. The why
    is concrete -- White had three legal answers to that check and all three
    also hit the queen on b1, so the check only lost time.

    Board-verified by enumeration, no engine and no judgement: if even one
    answer leaves the checker alone, this stays silent.

    "Only loses time" also has to be all that happens. It was said of a queen
    given up for a knight (Qxe3+, dxe3), of a bishop given up for a pawn and
    of a pawn simply taken. So the check takes nothing, no answer takes the
    checker, and the checker wins nothing on its next move.
    """
    if move is None or board_before.is_capture(move):
        return None
    try:
        after = board_before.copy()
        after.push(move)
    except Exception:
        return None
    if not after.is_check():
        return None
    checker_square = move.to_square
    piece = after.piece_at(checker_square)
    if piece is None:
        return None
    answers = list(after.legal_moves)
    if not answers or len(answers) > 6:
        # A wide choice is a different lesson; this one is about a check that
        # every reply punishes.
        return None
    for answer in answers:
        if answer.to_square == checker_square:
            return None
        probe = after.copy()
        probe.push(answer)
        if not probe.is_attacked_by(not piece.color, checker_square):
            return None
        for take in probe.legal_moves:
            if take.from_square != checker_square or not probe.is_capture(take):
                continue
            taken = probe.piece_type_at(take.to_square) or chess.PAWN
            if (PIECE_VALUE_CP[taken] >= PIECE_VALUE_CP[piece.piece_type]
                    or not probe.is_attacked_by(not piece.color, take.to_square)):
                return None
    return {
        "piece": PIECE_TYPE_NAMES.get(piece.piece_type, "piece"),
        "square": chess.square_name(checker_square),
        "answer_count": len(answers),
    }


def _recommended_move_traps_piece(
    board: chess.Board,
    move: Optional[chess.Move],
) -> Optional[Dict[str, Any]]:
    """After the recommended reply, is an enemy piece left with no safe square?

    This answers a different question from _recommended_move_why. That one says
    why OUR move is good ("kicks their knight on a5"); this one says why THEIR
    move was a mistake -- the piece it hits now has nowhere to go. 91% of
    opponent-mistake captions never state that consequence, so the learner is
    told a verdict and a move but never the reason.

    Board-verified and right-or-silent: every legal destination is played out
    and scored with SEE, so "no safe square" is only ever asserted when it is
    true of this position. Returns None otherwise.
    """
    if move is None:
        return None
    try:
        after = board.copy()
        after.push(move)
    except Exception:
        return None

    victim_color = after.turn                 # the side that must now respond

    # A CHECK makes every piece look trapped. When the recommended move gives
    # check, the only legal replies are check evasions, so `legal_moves` for
    # any given piece collapses to nearly nothing and this detector reads that
    # as "no safe square". Game c7f3400f move 23 shipped as "their queen on d7
    # then has nowhere safe to go" after the recommended Rxc7+ — the queen in
    # fact had NINE squares in the real position (a4 b5 c6 d5 d6 e6 e7 e8 f5);
    # it had one only because Black was in check and Qxc7 was the sole legal
    # queen move. The recommendation itself was correct (Rxc7+ is the engine's
    # #1 at depth 18, +800) — the WHY attached to it was an artifact.
    #
    # Trapped-ness is a claim about a piece's own mobility, so it can only be
    # read on a board where the side to move is free to move anything.
    if after.is_check():
        return None

    attacked = [
        sq for sq in after.attacks(move.to_square)
        if (p := after.piece_at(sq)) is not None
        and p.color == victim_color
        and p.piece_type not in (chess.PAWN, chess.KING)
    ]
    if not attacked:
        return None

    for sq in attacked:
        piece = after.piece_at(sq)
        dests = [m for m in after.legal_moves if m.from_square == sq]
        if not dests:
            # Zero moves is a pin or a wall -- a different lesson; stay silent.
            continue
        safe = False
        # Per-square evidence, so the card can SHOW the trap instead of
        # asserting it: for every square the piece can still reach, which of
        # our pieces covers it. Mohit 2026-09-16 — "whenever a piece is
        # trapped I want arrows to print out all the positions that piece had
        # and all are attacked by my piece". The detector already played every
        # destination out; it was keeping only the count and discarding this.
        escape_evidence: List[Dict[str, Any]] = []
        for m in dests:
            probe = after.copy()
            probe.push(m)
            covered_by = sorted(
                chess.square_name(a)
                for a in after.attackers(not victim_color, m.to_square)
            )
            escape_evidence.append({
                "square": chess.square_name(m.to_square),
                "covered_by": covered_by,
            })
            # SEE alone is not enough: it skips KING recaptures by design, so
            # a piece fleeing to a square attacked only by the enemy king reads
            # as safe. Found on game dfa9eed3 move 15 -- after White's Qa4 the
            # black bishop on a3 has Bc5 (SEE 200), Bb4 (300), Bc1 (300) and
            # Bb2, which scores 0 because only the king on b1 attacks b2. Kxb2
            # simply wins the bishop, but that one false "safe" square made the
            # detector call the whole trap off, and the card fell back to a
            # generic prompt. Same defect the v154 note recorded about SEE and
            # king recaptures.
            see_ok = static_exchange_eval(
                probe, m.to_square, not victim_color) <= 50
            if see_ok:
                really_hanging = any(
                    item.get("square") == chess.square_name(m.to_square)
                    for item in legally_hanging_pieces(
                        probe, victim_color, 100)
                )
                if really_hanging:
                    see_ok = False
            if see_ok:
                safe = True
                break
        if safe:
            continue

        # Squares the piece cannot use because its OWN side is standing there.
        # Those are part of the picture too: on the O-O-O card b7 is blocked by
        # Black's own bishop, which is why the knight has three squares and not
        # four.
        blocked_by_own = sorted(
            chess.square_name(t)
            for t in after.attacks(sq)
            if (op := after.piece_at(t)) is not None and op.color == victim_color
        )

        name = PIECE_TYPE_NAMES.get(piece.piece_type, "piece")
        square = chess.square_name(sq)
        on_rim = chess.square_file(sq) in (0, 7) or chess.square_rank(sq) in (0, 7)
        if piece.piece_type == chess.KNIGHT and on_rim:
            lesson = (
                "a knight on the edge has only four squares to jump to"
            )
        elif piece.piece_type == chess.KNIGHT:
            lesson = (
                "count a knight's squares before you move it"
            )
        else:
            lesson = (
                f"check where a {name} can run to before it is attacked"
            )
        return {
            "piece": name,
            "square": square,
            "escape_count": len(dests),
            "on_rim": on_rim,
            "lesson": lesson,
            "escape_evidence": escape_evidence,
            "blocked_by_own": blocked_by_own,
            "attacker_square": chess.square_name(move.to_square),
        }
    return None



def clearance_reply_why(
    board_after_opp, reply_move, pv_after_reply, cp_loss=300
) -> Optional[str]:
    """Why a recommended reply is good, when the reason is a clearance.

    Mohit 2026-09-28, on "Opponent's Rae8 is a mistake - their bishop on d6
    has nothing defending it... Play Nf6+ - it forces a reply": "the caption
    becomes wrong then, because we are moving knight to check the king, so
    undefended bishop gets attacked by rook, right?"

    He had the mechanism exactly. The diagnosis was fine -- Rad8 would have
    defended d6 and Rae8 does not, which is verifiably why it is a mistake.
    The recommended-move WHY was the broken part. "It forces a reply" fits
    any check ever played, and _recommended_move_why offered
    "attacks the rook on e8", which is true and is not why the move is good.
    Nf6+ is good because White's own knight on d5 blocks White's rook on d1,
    and the check forces the knight off the file with tempo.

    build_clearance_proof already proves exactly this and returns the squares
    and pieces. It has been wired into the admin review queue since it was
    written and never into the caption path.

    Only speaks when the follow-up actually WINS something. The prover's own
    note records that 44.1% of follow-ups over 400 games are quiet moves
    achieving nothing visible -- the "Rxf2 ... Kf1" shape, where the lesson
    is "take the free knight", not a clearance. Naming a clearance there
    would be a true geometric statement about a move nobody should play for
    that reason.
    """
    try:
        from services.clearance_puzzle_proof import build_clearance_proof
    except Exception:
        return None
    if board_after_opp is None or reply_move is None:
        return None
    try:
        reply_san = board_after_opp.san(reply_move)
    except Exception:
        return None

    # The prover compares a played move against a better one. Here the reply
    # IS the better one, so any other legal move serves as the foil.
    foil = next(
        (m for m in board_after_opp.legal_moves if m != reply_move), None
    )
    if foil is None:
        return None
    try:
        bundle = build_clearance_proof(
            board_after_opp,
            board_after_opp.san(foil),
            reply_san,
            list(pv_after_reply or []),
            cp_loss,
        )
    except Exception:
        return None
    if not bundle:
        return None

    facts = (getattr(bundle.detector, "facts", None) or [None])[0]
    if not isinstance(facts, dict):
        return None
    if not (facts.get("follow_up_is_capture")
            or facts.get("follow_up_gives_check")
            or facts.get("follow_up_promotes")):
        return None

    # The follow-up has to be the move the reader can SEE coming -- our very
    # next one. _locate_clearance searches the whole line on purpose, and its
    # docstring is right to: for puzzle extraction the geometry is a clearance
    # however far away the payoff sits. A caption is a different contract. It
    # says "clears the way for X", and a reader checks that against the board
    # in front of them.
    #
    # Mohit 2026-10-17 on 4...Bd6, where the card read "Play Qh5+ -- it clears
    # the way for your queen to give check on f5." The line is
    #   Qh5+ g6 fxg6 Bg4 Nxg4 Qe7+ Be2 Kd7 Ne3 Nf6 Qf5+ Kc6
    # and Qf5+ is ELEVEN plies later. Right after Qh5+ there is no queen move
    # to f5 at all -- the square still has White's own pawn on it. The claim
    # traces to a real move in a real line and is unreadable as a reason.
    #
    # Measured over 4,008 opponent cards, the caption fires 33 times and 28 of
    # those (84.8%) already have the follow-up at ply 2, our next move. The
    # five that reach plies 4, 6 and 8 are the ones that read like this. So
    # gate the CAPTION at 2 and leave the prover alone; a dropped clause falls
    # through to _recommended_move_why, which stays true and local.
    _ply = facts.get("follow_up_ply_in_line")
    if not isinstance(_ply, int) or _ply > 2:
        return None

    follow_uci = str(facts.get("follow_up_move") or "")
    if len(follow_uci) < 4:
        return None
    target_square = follow_uci[2:4]
    after_reply = board_after_opp.copy()
    after_reply.push(reply_move)
    victim = after_reply.piece_at(chess.parse_square(target_square))
    mover = str(facts.get("follow_up_piece") or "piece")

    if facts.get("follow_up_is_capture") and victim is not None:
        taken = PIECE_TYPE_NAMES.get(victim.piece_type, "piece")
        return (
            f"clears the way for your {mover} to take the {taken} "
            f"on {target_square}"
        )
    if facts.get("follow_up_gives_check"):
        return f"clears the way for your {mover} to give check on {target_square}"
    return None


def _attack_outcome(
    board: chess.Board,
    move: chess.Move,
    target_square: int,
    line: Optional[Sequence[str]],
):
    """What the engine's line says an attack actually achieves.

    Returns one of:
      ("survives", None)            the reply leaves the piece there -- the
                                    attack really is the reason
      ("retreats", square_name)     they move it back; the retreat is the lesson
      ("trades", None)              they take instead
      ("material", None)            the line wins material later; the caller has
                                    a better reason than the attack
      ("nothing", None)             none of the above -- say nothing about it
      ("unknown", None)             no usable line; keep existing behaviour

    Mohit 2026-10-03, on "Qb5 was better -- it wins the knight on e8": "the
    question is what is the best move for opponent after Qb5, because that will
    solve the real caption of why Qb5, as knight can be moved right?" Then:
    "that's why stockfish lines matter so much in teaching captions, and you
    always miss those."

    He is right, and it is not a corner case. Measured over 400 games: of 1,432
    "attacks the X" reasons on recommended moves, 663 (46%) are answered in the
    stored line by simply moving X. Playing 60 of those out at depth 18 and
    judging them with the engine rather than a piece count:

        27%  the position is already decided (eval past +-400, move shifts <60cp)
        30%  nothing measurable -- the attack was never the point
        14%  the line wins material two or more moves later
        14%  they trade the piece off
        12%  they retreat it, and the retreat IS the lesson

    52 of 60 were still the engine's top move at depth 18, so these are good
    moves with a wrong explanation, not bad moves. On the card that prompted
    this -- Qb5 against `1k2n2r/p1p5/1p5p/8/3q4/1Q3B2/PP3PP1/4R1K1 w` -- every
    serious Black reply is answered by Qc6, the knight is scenery, and the real
    point is the queen reaching c6 with the bishop on f3 behind it.
    """
    if not line:
        return ("unknown", None)
    mover = board.turn
    after = board.copy()
    after.push(move)
    try:
        reply = after.parse_san(str(line[0]))
    except (ValueError, AssertionError):
        return ("unknown", None)
    if reply.from_square != target_square:
        return ("survives", None)

    if after.is_capture(reply):
        return ("trades", None)

    # Does the line win material later? Then that is the reason, not the attack.
    walk = after.copy()
    start = _material_for(board, mover)
    for san in line:
        try:
            walk.push(walk.parse_san(str(san)))
        except (ValueError, AssertionError):
            break
    if _material_for(walk, mover) - start >= 100:
        return ("material", None)

    # Driven backwards is a real gain: space, and a piece doing less.
    # The piece belongs to the OPPONENT, so "back" is toward THEIR side. The
    # first version measured it from the mover's side and called Bd2 a retreat
    # on `2kr3r/ppp1nppp/6b1/4P3/P1B3P1/2N1bN1P/1PP5/RK5R w`, where the black
    # bishop on e3 is in fact coming further in.
    rank_before = chess.square_rank(target_square)
    rank_after = chess.square_rank(reply.to_square)
    went_back = (rank_after > rank_before) if mover == chess.WHITE else (rank_after < rank_before)
    if went_back:
        return ("retreats", chess.square_name(reply.to_square))
    return ("nothing", None)


def _material_swing_pawns(board_after, line_san, us) -> Optional[int]:
    """What the whole engine line costs US, in pawns. None if it will not replay.

    Deliberately the SAME walker the reasoning framework uses rather than a
    second material counter -- a quantity computed in two places eventually
    gives two answers, and this one decides whether a card calls a move a
    drop or a trade.
    """
    from services.contrastive_reasoner import _material_swing
    try:
        return _material_swing(board_after, list(line_san or ()), us)
    except Exception:
        return None


def _material_for(board: chess.Board, side: chess.Color) -> int:
    total = 0
    for _square, piece in board.piece_map().items():
        value = PIECE_VALUE_CP.get(piece.piece_type, 0)
        total += value if piece.color == side else -value
    return total


def _supported_knight_fork(board: chess.Board, move: chess.Move):
    """The move BEFORE the fork: a knight hop we already cover, one ply ahead.

    Returns (fork_san, victim_name, victim_square, supporter_name,
    supporter_square, landing_square) or None.

    Mohit 2026-10-19: "a very used idea controlling c7 or f7 square with
    bishops for fork, so a good learning both sides is to learn it or avoid
    it" -- and then, rightly, "i have already shipped fork and lot other
    detectors right?"

    He has. Fork detection works, and this does NOT duplicate it. Checked on
    his position: after Nc7+ the shipped detector returns the whole shape --
    knight c7, targets rook a8 and king e8, includes_forced_king True. After
    Nb5 it correctly returns [], because no fork is on the board yet, and the
    card was left with no why at all.

    So the gap is not the fork. It is the move that SETS UP the fork, which
    nothing was looking for. This asks the shipped detector the same question
    one ply later: play our move, hand the turn back, and for each knight hop
    that gives check, let named_fork_shapes decide whether it is a teachable
    fork. Reusing it rather than re-deriving also inherits its king-defender
    filter and its FORK_MIN_NAMED_TARGET_CP bar -- a hand-rolled copy of this
    had neither.

    One condition is added, and it is what separates a plan from a sacrifice:
    the landing square must already be covered by another of our pieces. In
    Mohit's position that is the bishop on f4, and it is the whole idea.
    Without it the hop is a piece offer, so this stays silent.
    """
    try:
        after = board.copy()
        after.push(move)
    except (ValueError, AssertionError):
        return None
    mover = board.turn
    if after.king(not mover) is None:
        return None
    # Hand the turn back: the question is what we threaten if they do nothing.
    probe = after.copy()
    probe.turn = mover
    probe.ep_square = None
    if probe.is_check() or not probe.is_valid():
        return None

    best = None
    for hop in probe.legal_moves:
        piece = probe.piece_at(hop.from_square)
        if not piece or piece.piece_type != chess.KNIGHT or piece.color != mover:
            continue
        # Cheap gate first: only a checking hop can be the shape we teach, and
        # it keeps the shipped detector off every quiet knight move.
        landed = probe.copy()
        landed.push(hop)
        if not landed.is_check():
            continue
        supporters = [
            sq for sq in probe.attackers(mover, hop.to_square)
            if sq != hop.from_square and probe.piece_at(sq)
        ]
        if not supporters:
            continue
        try:
            san = probe.san(hop)
            shapes = named_fork_shapes(
                extract_facts(
                    fen_before=probe.fen(),
                    played_san=san,
                    best_move_san=san,
                    cp_loss=0,
                ).get("multi_target_attack_evidence")
            )
        except Exception:
            continue
        for shape in shapes:
            targets = [
                t for t in (shape.get("attacked_targets") or [])
                if str(t.get("piece_type")) != "king"
            ]
            if not targets:
                continue
            victim = max(targets, key=lambda t: t.get("value_cp") or 0)
            value = victim.get("value_cp") or 0
            if best is not None and value <= best[0]:
                continue
            sup_piece = probe.piece_at(supporters[0])
            best = (
                value,
                san,
                str(victim.get("piece_type") or "piece"),
                str(victim.get("square") or ""),
                PIECE_TYPE_NAMES.get(sup_piece.piece_type, "piece"),
                chess.square_name(supporters[0]),
                chess.square_name(hop.to_square),
            )
    return best[1:] if best else None



def _removes_the_only_guard(board: chess.Board, move: chess.Move):
    """The move takes the ONE piece holding an enemy piece, which then falls.

    Returns (guard_name, target_name, collector_name) or None.

    Mohit 2026-10-19, on a card reading "Rxe4 was better -- it sacrifices your
    rook to open up a strong attack": "this is a clear concept of attacking
    the defenders". On that board the knight on e4 was the only thing holding
    the rook on f2, and the KING collects after Rxe4 dxe4 Kxf2.

    No engine is consulted. Every clause is decided on the board:

      1. the move captures an enemy piece,
      2. that piece is the ONLY defender of some other enemy piece worth a
         knight or more,
      3. we already attack that piece -- otherwise taking its guard wins
         nothing and this is just a capture,
      4. after the capture, taking the target really wins material, judged by
         the king-AWARE evaluator because the collector is often the king and
         static_exchange_eval skips kings by convention.

    The word "only" in the sentence is clause 2 and nothing else. Drafting by
    hand I wrote "the only thing guarding" about a square with two guards;
    gating the claim on the count is what makes that impossible here.

    Returns None rather than a vaguer sentence when any clause fails. The
    two-guard family is real -- 43% of verified cases -- but it needs a
    different sentence, not this one loosened.
    """
    if not board.is_capture(move) or board.is_en_passant(move):
        return None
    us = board.turn
    them = not us
    guard_sq = move.to_square
    guard = board.piece_at(guard_sq)
    if guard is None or guard.color != them:
        return None

    after = board.copy()
    after.push(move)

    best = None
    for target_sq in chess.SQUARES:
        if target_sq == guard_sq:
            continue
        target = board.piece_at(target_sq)
        if target is None or target.color != them:
            continue
        if target.piece_type == chess.KING:
            continue
        if PIECE_VALUE_CP.get(target.piece_type, 0) < PIECE_VALUE_CP[chess.KNIGHT]:
            continue
        guards = [s for s in board.attackers(them, target_sq)
                  if board.piece_at(s)]
        if len(guards) != 1 or guards[0] != guard_sq:
            continue
        if not board.attackers(us, target_sq):
            continue
        probe = after.copy()
        probe.turn = us
        probe.ep_square = None
        if probe.is_check() or not probe.is_valid():
            continue
        takers = [m for m in probe.legal_moves if m.to_square == target_sq
                  and probe.is_capture(m)]
        if not takers:
            continue
        try:
            gain = legal_exchange_gain(probe, target_sq, us) or 0
        except (ValueError, TypeError, AssertionError):
            continue
        if gain < PIECE_VALUE_CP[chess.KNIGHT]:
            continue
        collector = probe.piece_at(takers[0].from_square)
        value = PIECE_VALUE_CP.get(target.piece_type, 0)
        if best is None or value > best[0]:
            best = (
                value,
                PIECE_TYPE_NAMES.get(guard.piece_type, "piece"),
                PIECE_TYPE_NAMES.get(target.piece_type, "piece"),
                PIECE_TYPE_NAMES.get(collector.piece_type, "piece")
                if collector else None,
            )
    return best[1:] if best else None


def _outnumbered_target(
    after: chess.Board, from_square: int, mover: chess.Color, enemy: chess.Color
):
    """The best enemy piece our move now hits that is outnumbered on its square.

    Returns (square, piece_type, sole_defender_type) or None. Exactly one
    defender, at least two of our attackers -- anything looser stops being a
    thing worth pointing at. Counts only, no forecast: see branch 2b.
    """
    best = None
    for sq in after.attacks(from_square):
        piece = after.piece_at(sq)
        if not piece or piece.color != enemy or piece.piece_type == chess.KING:
            continue
        defenders = [d for d in after.attackers(enemy, sq)
                     if after.piece_at(d) and after.piece_at(d).piece_type != chess.KING]
        if len(defenders) != 1:
            continue
        attackers = [x for x in after.attackers(mover, sq)]
        if len(attackers) < 2:
            continue
        value = PIECE_VALUE_CP.get(piece.piece_type, 0)
        if best is None or value > best[3]:
            defender = after.piece_at(defenders[0])
            best = (sq, piece.piece_type, defender.piece_type, value)
    return (best[0], best[1], best[2]) if best else None


# Measured, not chosen. Over 300 of Mohit's games the stored lines hold 263
# forks by the side the card is about, and the fork lands at ply 0 (the
# recommended move itself forks) 36 times and ply 2 (our next move) 39 times
# -- 78.1% of the forks that survive the two gates below. Ply 4 and 6 are 21
# cards between them, and each needs the opponent to keep playing engine
# moves for two or three more turns, which is not a reason a 1200 can act on.
FORK_PLY_LIMIT = 2


def forked_pair(board_after: chess.Board, square: int):
    """The two best enemy pieces the piece on `square` hits at once, or None.

    Returns ((name, square), (name, square)), most valuable first.

    One definition, three callers: the sentence a player reads, the why this
    move is good, and the ARROWS. The square comes back with the name
    because the picture and the words have to be the same fact -- Mohit, on
    a card that named a fork and drew nothing: "ik clearly asked you to
    build arrow, but you didn't do that". The side is taken from the piece
    standing there, so it serves a move by either player.

    Kings are left out -- a check is named by the check branch -- and a
    target has to be worth a knight or more, because "it hits the pawn and
    the pawn" is not a fork anyone is taught.
    """
    piece = board_after.piece_at(square)
    if piece is None:
        return None
    hits = []
    for target in board_after.attacks(square):
        found = board_after.piece_at(target)
        if found is None or found.color == piece.color:
            continue
        if found.piece_type == chess.KING:
            continue
        value = PIECE_VALUE_CP.get(found.piece_type, 0)
        if value < PIECE_VALUE_CP[chess.KNIGHT]:
            continue
        hits.append((value, PIECE_TYPE_NAMES.get(found.piece_type, "piece"),
                     chess.square_name(target)))
    if len(hits) < 2:
        return None
    hits.sort(key=lambda h: -h[0])
    return (hits[0][1], hits[0][2]), (hits[1][1], hits[1][2])


def everything_it_hits(board_after: chess.Board, square: int):
    """Every enemy piece the piece on `square` hits that a fork is about:
    the king, and anything worth a knight or more. [(name, square), ...],
    the king first, then the most valuable. None when fewer than two.

    forked_pair names two and leaves the king to the check, so a knight
    that checks the king on g1 and hits the queen on d4 and the rook on e1
    came out as "checks your king and attacks your rook" on the card and
    "forks the queen and the rook" on the step below it (tester,
    2026-12-14, 0c5081ef move 24). A player should read every piece once.
    """
    piece = board_after.piece_at(square)
    if piece is None:
        return None
    hits = []
    for target in board_after.attacks(square):
        found = board_after.piece_at(target)
        if found is None or found.color == piece.color:
            continue
        value = 10_000 if found.piece_type == chess.KING else PIECE_VALUE_CP.get(found.piece_type, 0)
        if value < PIECE_VALUE_CP[chess.KNIGHT]:
            continue
        hits.append((value, PIECE_TYPE_NAMES.get(found.piece_type, "piece"), chess.square_name(target)))
    if len(hits) < 2:
        return None
    hits.sort(key=lambda h: -h[0])
    return [(name, sq) for _, name, sq in hits]


def _line_fork_payoff(
    board: chess.Board, move: chess.Move, line: Optional[Sequence[str]]
):
    """A fork in the engine's line, close enough to teach and paid for.

    Returns (fork_san, first_name, second_name, ply) or None.

    Mohit 2026-10-28, on the card for his Nxe4 fork trick: "does it also
    show arrow?" The arrow was there and unreachable, and so was the lesson.
    describe_line_steps had already worked the whole thing out -- "d5. It
    forks the bishop and the knight." -- and stored it in line_steps.best on
    every card, where it renders only behind ?show_facts=1. The caption,
    which is what a player reads, said "dxe4 wins the knight on e4": the
    move that cashes the fork in, never the move that makes it. Memory:
    train the move that made the weakness, not the one that lost material.

    That text cannot simply be promoted, because the narrator's test is a
    double attack, not a win. Graded against the engine's own line over 300
    games, 263 forks by the card's side:

        the line nets >= 100cp for the mover     124 of 263 (47.1%)
        ...and the forking piece is not capturable   96 (28 forks win the
            material while the forking piece itself sits en prise, and a
            player told to fork with a piece that gets taken has learned
            the wrong move)
        ...and the fork lands by FORK_PLY_LIMIT      75 (78.1% of 96)

    So 139 of the 263 fork sentences we already compute would be a lesson
    the board refuses. This returns only the ones it backs.

    Material is counted over the whole stored line, from the mover's side,
    rather than read off the evaluation, which is clamped.
    """
    if not line:
        return None
    mover = board.turn

    def material(b: chess.Board) -> int:
        total = 0
        for _sq, piece in b.piece_map().items():
            value = PIECE_VALUE_CP.get(piece.piece_type, 0)
            total += value if piece.color == mover else -value
        return total

    start = material(board)
    walk = board.copy()
    try:
        first_san = walk.san(move)
    except (ValueError, AssertionError):
        return None
    walk.push(move)

    # Every fork OUR side reaches inside the teachable window, kept with the
    # board it happens on so the escape check below is asked of that board
    # and not of a later one.
    candidates = []
    if forked_pair(walk, move.to_square) is not None:
        candidates.append((0, first_san, move.to_square, walk.copy()))
    ply = 0
    for san in line:
        ply += 1
        try:
            step = walk.parse_san(str(san))
        except (ValueError, AssertionError):
            break
        ours = walk.turn == mover
        pushed_san = str(san)
        walk.push(step)
        if (ours and ply <= FORK_PLY_LIMIT
                and forked_pair(walk, step.to_square) is not None):
            candidates.append((ply, pushed_san, step.to_square, walk.copy()))

    if not candidates:
        return None
    # The line has to pay for it. "It forks the bishop and the knight" is
    # not a reason when the material never comes.
    if material(walk) - start < 100:
        return None

    for ply, san, square, after in candidates:
        pair = forked_pair(after, square)
        if pair is None:
            continue
        forker = after.piece_at(square)
        if forker is None:
            continue
        guards = after.attackers(mover, square)
        forker_value = PIECE_VALUE_CP.get(forker.piece_type, 0)
        survives = True
        for reply in after.legal_moves:
            if reply.to_square != square:
                continue
            taker = after.piece_at(reply.from_square)
            if taker is None:
                continue
            if (not guards
                    or PIECE_VALUE_CP.get(taker.piece_type, 0) < forker_value):
                survives = False
                break
        if not survives:
            continue
        return (san, pair[0][0], pair[1][0], ply)
    return None


def _line_payoff_after_sacrifice(
    board: chess.Board, move: chess.Move, line: Optional[Sequence[str]]
):
    """What the engine's line actually wins, when the capture itself loses.

    Returns (piece_name, square_name, enabling_san, net_cp) or None.

    Mohit 2026-10-02, on "Opponent's b5 is a serious mistake. Play Bxf7+ -- it
    wins a pawn": "no why again, also it showed me to sacrifice my bishop,
    should show me a complete line if theory that is real coaching."

    He is right on both counts. On
    rnbqkbnr/2p1pppp/p7/1p6/2BP4/2N5/PPP2PPP/R1BQK1NR w the f7 pawn is guarded
    only by the king on e8, so static_exchange_eval scored it +100 "free" and
    the caption called a bishop sacrifice a won pawn -- while
    legal_exchange_gain, which plays Kxf7 out, says -200. And the real point is
    two moves later: Bxf7+ Kxf7 Qf3+ forks the king and the UNDEFENDED rook on
    a8, so Qxa8 wins the exchange and the line nets +300.

    So when the capture loses material on its own square, the reason comes from
    the line instead: the biggest thing we take in it, and the move that sets it
    up. The caption then says what a coach would say.
    """
    if not line:
        return None
    mover = board.turn
    after = board.copy()
    after.push(move)

    def material(b: chess.Board) -> int:
        total = 0
        for _sq, piece in b.piece_map().items():
            value = PIECE_VALUE_CP.get(piece.piece_type, 0)
            total += value if piece.color == mover else -value
        return total

    start = material(board)
    walk = after.copy()
    best = None
    our_last_san = None       # the move WE make that sets the payoff up
    double_attack = None
    for san in line:
        try:
            step = walk.parse_san(str(san))
        except (ValueError, AssertionError):
            return None
        if walk.turn == mover:
            if walk.is_capture(step):
                victim = walk.piece_at(step.to_square)
                if victim is not None and victim.piece_type != chess.KING:
                    value = PIECE_VALUE_CP.get(victim.piece_type, 0)
                    if best is None or value > best[2]:
                        # The move that DOES the capturing, not the one before
                        # it: "Bxf5 wins the bishop on e4" named our previous
                        # move and read as though Bxf5 were the winning move.
                        best = (
                            PIECE_TYPE_NAMES.get(victim.piece_type, "piece"),
                            chess.square_name(step.to_square),
                            value,
                            walk.san(step),
                        )
            elif double_attack is None and walk.gives_check(step):
                # A check inside the line that ALSO hits something loose is the
                # point of most sacrifices, and it is visible even when the
                # stored line stops before the capture. Measured on the card
                # that prompted this: pv_after_played is four plies,
                # Bxf7+ Kxf7 Qf3+ Nf6, and ends one move before Qxa8 -- so the
                # payoff itself is off the end of the data while the fork that
                # earns it is inside it.
                probe = walk.copy()
                probe.push(step)
                for square in probe.attacks(step.to_square):
                    piece = probe.piece_at(square)
                    if (piece is None or piece.color == mover
                            or piece.piece_type == chess.KING):
                        continue
                    if probe.attackers(not mover, square):
                        continue        # defended, so not loose
                    if PIECE_VALUE_CP.get(piece.piece_type, 0) < 320:
                        continue
                    double_attack = (
                        PIECE_TYPE_NAMES.get(piece.piece_type, "piece"),
                        chess.square_name(square),
                        walk.san(step),
                    )
                    break
            our_last_san = walk.san(step)
        walk.push(step)

    if best is not None:
        net = material(walk) - start
        # Only worth saying when the line really does come out ahead; the
        # sacrifice has to be paid back, not merely followed by a capture.
        if net >= 100:
            return (best[0], best[1], best[3], net)
    if double_attack is not None:
        piece_name, square_name, checking_san = double_attack
        return (piece_name, square_name, checking_san, None)
    return None


def _contested_target(
    board_before: chess.Board,
    best_move: Optional[chess.Move],
) -> Optional[Dict[str, Any]]:
    """A point the engine's move attacks exactly as often as it is defended.

    Returns the square, the piece standing on it, both counts and a
    verdict of "wins" (attackers outnumber defenders) or "level" (equal,
    so one more attacker decides it). Returns None when the defenders
    outnumber the attackers, because "bring one more" is then wrong
    advice -- more than one is needed, and a card that cannot say the
    right thing should say nothing.

    Counts come from _exchange_participants (SEE order, pinned pieces
    filtered). Kings are excluded there by SEE convention, so a point
    guarded only by a king reads as undefended; that is the same
    convention the rest of this module already uses.
    """
    if best_move is None:
        return None
    try:
        mover = board_before.turn
        after = board_before.copy()
        after.push(best_move)
        landed = after.piece_at(best_move.to_square)
        if landed is None or landed.color != mover:
            return None
        best: Optional[Dict[str, Any]] = None
        # only squares the MOVED piece now bears on -- this has to be
        # about the move, not about the position in general
        for sq in after.attacks(best_move.to_square):
            victim = after.piece_at(sq)
            if victim is None or victim.color == mover:
                continue
            if victim.piece_type == chess.KING:
                continue
            attackers, defenders = _exchange_participants(after, sq, mover)
            n_att, n_def = len(attackers), len(defenders)
            # No defender means the target is hanging, not contested.
            # "You attack it once and they defend it zero times" is a
            # clumsy way to say it is free, and 1,480 cards would have
            # said exactly that.
            if n_att < 1 or n_def < 1:
                continue
            if n_att > n_def:
                verdict = "wins"      # more attackers than defenders
            elif n_att == n_def:
                verdict = "level"     # one more attacker decides it
            else:
                # "bring one more" would be wrong here: they hold it more
                # times than we hit it, so more than one is needed. Say
                # nothing rather than give advice that does not work.
                continue
            cand = {
                "square": chess.square_name(sq),
                "piece": PIECE_TYPE_NAMES.get(victim.piece_type, "piece"),
                "attackers": n_att,
                "defenders": n_def,
                "verdict": verdict,
                "piece_value_cp": PIECE_VALUE_CP.get(victim.piece_type, 0),
            }
            # the most valuable contested point is the one worth teaching
            if best is None or cand["piece_value_cp"] > best["piece_value_cp"]:
                best = cand
        return best
    except Exception:
        return None


def _check_first_facts(
    board_before: chess.Board,
    played_san: Optional[str],
    best_san: Optional[str],
    pv_after_played: Optional[Sequence[str]],
    pv_after_best: Optional[Sequence[str]],
    mover_is_user: Optional[bool],
) -> Dict[str, Any]:
    """Check first, take second, read off the two stored lines.

    The same family the Why button runs (services.reasoning.check_first):
    both moves take the same piece on the same square; after the played move
    the opponent's king takes back there; the better move's check moves the
    king first. Mohit 2026-11-06, 3628ebef m32, Rxe7 against Re6+, where the
    card said "it also hits the knight on e7 ... attacks more things".

    Returns {} unless the family fires, so every check_first_* fact is absent
    on every other card.
    """
    if not (played_san and best_san and pv_after_played and pv_after_best):
        return {}
    try:
        from services.reasoning.check_first import check_first_claim
        claim = check_first_claim(
            board_before,
            [str(played_san)] + [str(m) for m in pv_after_played],
            [str(best_san)] + [str(m) for m in pv_after_best],
            mover_is_user=(mover_is_user is not False))
    except Exception:
        return {}
    if not claim.get("fires"):
        return {}
    return {
        "square": claim["square"],
        "piece": claim["piece"],
        "capture_san": claim["capture_san"],
        "king_to": claim["king_to"],
        "king_last": bool(claim["king_last"]),
        "sacrificed": claim["sacrificed"],
    }


def _reply_gap(
    board_before: chess.Board,
    played_san: Optional[str],
    best_san: Optional[str],
    pv_after_played: Optional[Sequence[str]],
    pv_after_best: Optional[Sequence[str]],
    *,
    mover_cp_loss: Optional[int] = None,
    mover_is_user: Optional[bool] = True,
) -> Optional[Dict[str, Any]]:
    """What the opponent gets to do after the played move, and not after
    the engine's.

    Two facts, read two different ways.

    CHECK is read one ply deep: whether their first reply gives check is a
    fact of that board. Diffing the END of two long lines for arbitrary
    differences was tried and measured at 52-62% directional accuracy -- a
    coin flip -- because over sixteen plies the two positions diverge for
    reasons that have nothing to do with the move.

    MATERIAL is read along both stored lines with the exchange ledger
    (services.reasoning.differential), square by square, so a recapture is
    an exchange and an exchange the better move also allows is not the
    difference. The one-ply capture it replaces (2026-11-06) named the first
    capture of a sequence: "That lets them take the rook on e7 with Qxe7" on
    3628ebef m32, where Qxe7 Rxe7 Kxe7 follows and the mover ends two pawns
    UP on that square -- the loss was somewhere else. A capture is only the
    story when the ledger's claim rules, the same ones the Why button uses,
    say the material is the difference.

    Returns the reply, what it allows, the ledger's material claim when
    there is one, and the engine-line reply the played reply is contrasted
    with. Returns None when the two replies are the same move, when either
    is unplayable, or when nothing separates them.
    """
    if not (played_san and best_san and pv_after_played and pv_after_best):
        return None
    try:
        reply_played = str(pv_after_played[0])
        reply_best = str(pv_after_best[0])
    except Exception:
        return None
    # The same first reply to both moves cannot separate them by check, but
    # the lines can still part later: Qxe6 answers both Kc8 and Kd8, and only
    # after Kc8 does Qxh6 follow. The ledger reads the whole line.
    same_reply = _normalize_san(reply_played) == _normalize_san(reply_best)

    def _after(first: str, reply: str):
        board = board_before.copy()
        board.push(board.parse_san(str(first)))
        move = board.parse_san(str(reply))
        return board, move

    try:
        b_played, m_played = _after(played_san, reply_played)
        b_best, m_best = _after(best_san, reply_best)
    except Exception:
        return None

    # The check is the one-ply fact that earned its place (80.1% of the time
    # it is the discriminating difference). attacks_us (64.5%) and
    # takes_centre (59.4%) are left out deliberately.
    played_check = b_played.gives_check(m_played)
    best_check = b_best.gives_check(m_best)

    allows = []
    if played_check and not best_check and not same_reply:
        allows.append("check")

    # Material: both lines through the ledger. The class gate ("only on a
    # mistake or worse") is applied by caption_pipeline on the card's own
    # rating-aware severity, so the claim is read here as for a blunder and
    # the pipeline drops it on an inaccuracy. `gap` is the mover's loss, so
    # an exchange the eval confirms may be named even when the lines' nets
    # alone would not carry it.
    material = None
    try:
        from services.reasoning.differential import (
            LEDGER_PLIES, exchange_ledger, material_claim, takes_next)
        played_line = [str(played_san)] + [str(m) for m in pv_after_played]
        best_line = [str(best_san)] + [str(m) for m in pv_after_best]
        ledger_played = exchange_ledger(board_before, played_line, board_before.turn)
        ledger_best = exchange_ledger(board_before, best_line, board_before.turn)
        material = material_claim(
            ledger_played, ledger_best,
            played_plies=min(len(played_line), LEDGER_PLIES),
            alt_plies=min(len(best_line), LEDGER_PLIES),
            received=True,
            gap=(abs(int(mover_cp_loss)) if mover_cp_loss is not None else None),
            move_class="blunder",
            played_san=str(played_san), reply_san=str(reply_played),
            alt_san=str(best_san), mover_is_user=(mover_is_user is not False),
            still_to_take=takes_next(board_before, played_line, board_before.turn))
    except Exception:
        material = None
    if material and material.get("text"):
        allows.append("material")
    if not allows:
        return None

    return {
        "their_reply": _normalize_san(reply_played),
        "their_reply_after_best": _normalize_san(reply_best),
        "allows": allows,
        "material": material,
        # The piece and square the claim is about, kept under the names the
        # pipeline's duplicate check reads. None for a whole-line net.
        "captured_piece": (material or {}).get("victim_piece"),
        "capture_square": (material or {}).get("square"),
    }


def _recommended_move_why(
    board: chess.Board,
    move: Optional[chess.Move],
    mover_is_user: Optional[bool] = None,
    line: Optional[Sequence[str]] = None,
) -> Optional[str]:
    """WHY a recommended move is good, as a short 3rd-person verb phrase that slots into
    'it {why}' — 'develops a piece', 'takes the center', 'trades off his bishop', 'wins a
    pawn'. The law: every recommended move needs its why (memory
    feedback_explain_why_recommended_move_good). Board-verified; material claims SEE-gated.
    Returns None when no clean why is derivable (caller falls back to naming the move).

    `mover_is_user` decides the possessive for the branches that talk about the
    MOVER's own pieces. Three of them said "your" unconditionally, which is
    wrong on an opponent card: "Your opponent played Qd2; Qd5 was stronger — it
    defends your pawn on b5" describes the opponent's move defending the
    opponent's pawn. Measured 2026-09-30: 47 of 238 such opponent cards
    (19.7%). When the caller does not know who moved, the phrasing goes neutral
    ("the pawn") rather than guessing — a neutral phrase is never wrong."""
    if move is None:
        return None
    # Possessive for pieces belonging to the MOVER.
    _own = "your" if mover_is_user else ("their" if mover_is_user is False else "the")
    # ...and the side NOT moving. The capture branch below talks about
    # the piece being taken and the player who takes it back, both of
    # which belong to the opponent OF THE MOVER -- which is the reader
    # on an opponent card. These were "his"/"him"/"he": correct on a
    # user card by luck, wrong on every opponent card.
    if mover_is_user is True:
        _opp, _opp_subj, _opp_obj = "their", "they", "them"
    elif mover_is_user is False:
        _opp, _opp_subj, _opp_obj = "your", "you", "you"
    else:
        _opp, _opp_subj, _opp_obj = "the opponent's", "the opponent", "them"
    _opp_takes = "takes" if _opp_subj == "the opponent" else "take"

    def _and_if_taken_back(lost_name: str, lost_square: str) -> str:
        """"takes their pawn on f7, and if they take back, you can take their queen on d8",
        or, when the piece that takes back is the one that falls, "if their bishop takes
        back, you can take it too"."""
        us = {"their": "you", "your": "they"}.get(_opp, "the other side")
        taken = board.piece_at(move.to_square)
        taken_name = PIECE_TYPE_NAMES.get(taken.piece_type, "piece") if taken else "pawn"
        at = chess.square_name(move.to_square)
        if lost_square == at:
            return (f"takes {_opp} {taken_name} on {at}, and if {_opp} {lost_name} takes back, "
                    f"{us} can take it too")
        return (f"takes {_opp} {taken_name} on {at}, and if "
                f"{_opp_subj} {_opp_takes} back, {us} can take {_opp} {lost_name} on {lost_square}")

    try:
        pr = _classify_move_principle(board, move)
        mover = board.turn
        # 1a) REMOVE THE ONLY GUARD -- the piece holding another piece.
        #
        #     Mohit 2026-10-19/20. Above the fork branch because it explains a
        #     CAPTURE, and above THREAT because "it trades their bishop" is
        #     what the m15 card said about a move that wins a piece.
        #
        #     Gated on a count, never on phrasing: the sentence says "only"
        #     exactly when the target has one guard. Two- and three-guard
        #     cases are 43% of the family and get nothing here; they need
        #     their own sentence, which is not written yet.
        _only_guard = _removes_the_only_guard(board, move)
        if _only_guard is not None:
            _gname, _tname, _cname = _only_guard
            # Short on purpose. The first draft ran 17 words -- "takes the
            # one piece guarding their knight, so the knight falls next, and
            # your queen takes it" -- which is long for a why-phrase and, on
            # one card of 14,533, pushed the composed caption past a gate and
            # lost the reason entirely. Eleven words says the same thing.
            _by = f", and {_own} {_cname} wins it" if _cname else ""
            return f"takes the only piece guarding {_opp} {_tname}{_by}"

        # 1) CAPTURE — concrete material (SEE-gated, never overclaims).
        if board.is_capture(move):
            if board.is_en_passant(move):
                cap_pt = chess.PAWN
            else:
                cpiece = board.piece_at(move.to_square)
                cap_pt = cpiece.piece_type if cpiece else None
            if cap_pt is None:
                return None
            name = PIECE_TYPE_NAMES.get(cap_pt, "piece")
            # King-aware, because static_exchange_eval skips king recaptures and
            # therefore scores a square guarded only by the king as free. That is
            # how "Play Bxf7+ -- it wins a pawn" was written about a bishop
            # sacrifice: f7's only defender was the king on e8. Measured over 400
            # games, 48 of 2,081 recommended-capture reasons claimed a win on a
            # capture this function scores as losing, 33 of them king-only.
            try:
                see = legal_exchange_gain(board, move.to_square, mover, first_move=move)
            except (ValueError, TypeError):
                see = static_exchange_eval(board, move.to_square, mover)
            if see is not None and see < TRADE_FLOOR_CP:
                # The capture loses material where it lands, so the reason has to
                # come from what the line wins afterwards -- or we say nothing
                # about material at all.
                payoff = _line_payoff_after_sacrifice(board, move, line)
                if payoff is not None:
                    piece_name, square_name, enabling_san, net = payoff
                    if net is None and enabling_san:
                        # The check that earns the material back.
                        return (f"gives up material so {enabling_san} hits the king "
                                f"and the loose {piece_name} on {square_name}")
                    if enabling_san:
                        # Mohit's own card. "gives up material, and dxe4 wins
                        # the knight on e4" is true and names the wrong move:
                        # dxe4 only collects what d5 earned by hitting the
                        # bishop and the knight at once. The fork goes first,
                        # because that is the move he would play again.
                        _fork = _line_fork_payoff(board, move, line)
                        if _fork is not None and _fork[0] != enabling_san:
                            _fsan, _first, _second, _ = _fork
                            return (
                                f"gives up material, then {_fsan} hits the "
                                f"{_first} and the {_second} at once, and "
                                f"{enabling_san} wins the {piece_name} on "
                                f"{square_name}"
                            )
                        return (f"gives up material, and {enabling_san} wins the "
                                f"{piece_name} on {square_name}")
                    return f"wins the {piece_name} on {square_name} in the line"
            # When the capture only comes out ahead BECAUSE a later recapture
            # costs them a piece, say that instead of "wins material". On
            # rnbqk2r/pppp2pp/5p2/2b1p3/N3P3/3B1N2/PPPP1nPP/R1BQ1RK1 w, Rxf2
            # Bxf2+ Kxf2 nets White +150 -- but the reason a player needs is
            # "if he takes back it costs him the bishop", not a material
            # verdict. Gated on the static score disagreeing with the played-out
            # one, which is exactly the king-recapture shape and leaves every
            # ordinary free capture on the branches below.
            _static = static_exchange_eval(board, move.to_square, mover)
            if (see is not None and see >= 80
                    and _static is not None and _static < 0):
                deflection = _recapture_costs_him(board, move)
                if deflection is not None:
                    lost_name, lost_square = deflection
                    return _and_if_taken_back(lost_name, lost_square)
            if see is not None and see >= 200:
                return "wins material"
            if see is not None and see >= 80:
                return "wins a pawn" if cap_pt == chess.PAWN else "wins material"
            if see is not None and see >= TRADE_FLOOR_CP:
                # Genuinely equal-ish: the value is removing the piece, not
                # material.
                return f"trades {_opp} {name}"
            # Below the floor the exchange on that square LOSES material, so
            # this is not a trade and saying so is false. It is a recommended
            # move, though, so it is good for some other reason -- prove the
            # reason or fall through to the board-verified branches below.
            # Never assert the material story SEE just refuted.
            deflection = _recapture_costs_him(board, move)
            if deflection is not None:
                lost_name, lost_square = deflection
                return _and_if_taken_back(lost_name, lost_square)

        # CASTLE — its whole purpose is king safety; name that, not an incidental
        # "defends f7" the rook happens to add. Checked before threat/escape/defends.
        if pr == "castle":
            return _rec_principle_phrase("castle", mover_is_user)

        # Non-capture: derive the why from what the move DOES on the board.
        # Every branch is board-verified (true by construction) — right-or-silent.
        moved = board.piece_at(move.from_square)
        if moved is None:
            return _rec_principle_phrase(pr, mover_is_user)
        enemy = not mover
        my_val = PIECE_VALUE_CP.get(moved.piece_type, 0)
        after = board.copy()
        after.push(move)

        # 1b) FORK SQUARE — the move brings a knight within reach of a square
        #     one of our OTHER pieces already covers, from which a knight check
        #     also hits a rook or queen.
        #
        #     Mohit 2026-10-19, on a card reading only "Play Nb5": "it's a
        #     learning, and a very used idea controlling c7 or f7 square with
        #     bishops for fork, so a good learning both sides is to learn it or
        #     avoid it". On
        #     r1bqkb1r/pp2pppp/2n2n2/3p4/3P1B2/2N5/PPP2PPP/R2QKBNR w the bishop
        #     on f4 already covers c7; Nb5 makes it two attackers against one
        #     defender, and if Black plays on, Nc7+ Kd7 Nxa8 is +272 at depth
        #     20 -- the fork even shows up at the end of the line Black
        #     defends with (6...e5 7.Bxe5 Nxe5 8.dxe5 Ng4 9.Qxd5 Qxd5 10.Nc7+).
        #
        #     It sits above THREAT because Nb5 attacks nothing undefended and
        #     fell through every branch below to no why at all. Measured over
        #     500 games: the family appears 114 times, roughly one game in
        #     four or five, and players split from 0% to 100% on taking it --
        #     so it is worth teaching and worth tracking.
        #
        #     The support is what makes it a plan rather than a sacrifice, so
        #     an unsupported hop is NOT this pattern and says nothing here.
        _fork = _supported_knight_fork(board, move)
        if _fork is not None:
            _fmove_san, _victim_name, _victim_sq, _sup_name, _sup_sq, _land = _fork
            # "already covers" is only true when the supporter was sitting
            # there BEFORE this move. When the moved piece is its own
            # supporter -- Qa4 covering d4, Bf5 covering c2 -- "already" states
            # the causality backwards: the move is what put it there. Mohit's
            # case is the first kind, a bishop on f4 the knight comes to join,
            # and that difference is the whole idea.
            if _sup_sq == chess.square_name(move.to_square):
                return (
                    f"covers {_land}, so {_fmove_san} is on, hitting the king "
                    f"and the {_victim_name} on {_victim_sq} at once"
                )
            return (
                f"sets up {_fmove_san}, hitting the king and the "
                f"{_victim_name} on {_victim_sq} at once, because "
                f"{_own} {_sup_name} on {_sup_sq} already covers {_land}"
            )

        # 2) THREAT — the moved piece now attacks an enemy piece that is UNDEFENDED
        #    or worth MORE than the moving piece (a real threat, not a defended equal).
        #    Pick the most valuable such target. (Mirrors developed_eyes gating.)
        _threats = []       # every (square, value, piece_type) worth naming
        for sq in after.attacks(move.to_square):
            p = after.piece_at(sq)
            if not p or p.color != enemy or p.piece_type == chess.KING:
                continue
            val = PIECE_VALUE_CP.get(p.piece_type, 0)
            defended = bool(after.attackers(enemy, sq))
            if (not defended) or (val > my_val):
                _threats.append((sq, val, p.piece_type))
        # Walk the candidates in value order instead of standing or falling on
        # the most valuable one. Mohit 2026-10-05 flagged a card with no reason
        # at all: after the opponent's Nd6, our Be5 hits the rook on h8, the
        # knight on d6 and the pawn on d4, and the stored line answers Rg8 --
        # that rook moving. Refusing the rook claim is right; returning None
        # when d6 and d4 both survive the same reply is not, and it silenced a
        # card that had a true reason sitting behind the first one.
        for _sq, _val, _pt in sorted(_threats, key=lambda t: -t[1]):
            _name = PIECE_TYPE_NAMES.get(_pt, "piece")
            _where = chess.square_name(_sq)
            _verdict, _to = _attack_outcome(board, move, _sq, line)
            if _verdict in ("survives", "unknown"):
                return f"attacks the {_name} on {_where}"
            if _verdict == "retreats":
                return f"drives the {_name} back to {_to}"
            # "trades", "material" and "nothing" mean this target is not the
            # reason; try the next one rather than giving up on all of them.

        # 2b) OUTNUMBERED TARGET — the target IS defended and IS worth less
        #     than the mover, so branch 2 rightly declines it, and yet more of
        #     our pieces hit the square than theirs defend it.
        #
        #     Mohit 2026-09-29, on "Opponent's Qa5 is a major blunder. Play Ra1
        #     — it puts your rook on a line where none of your own pawns are in
        #     the way": "again, no why here." On
        #     `2r2rk1/p4ppp/8/q7/6P1/1P1R2QP/nKP2P2/7R w - - 6 26` the reason is
        #     on the board: Ra1 hits the knight on a2, which the rook AND the
        #     king on b2 attack while only the queen on a5 defends it. Branch 2
        #     asked "is it defended?" as a boolean, got yes, and handed a real
        #     tactic to the open-file phrase bank.
        #
        #     This states the COUNT, not a forecast. The first version of this
        #     branch said "wins the knight on a2" off legal_exchange_gain, and
        #     Stockfish refused 18 of 40 sampled claims -- correctly, because
        #     the opponent moves next and here simply plays Nb4 or Nc3. Counting
        #     attackers and defenders is true the moment the move is made and
        #     stays true whatever they answer, and pointing at the lone defender
        #     is the transferable half anyway.
        best_defended = _outnumbered_target(after, move.to_square, mover, enemy)
        if best_defended is not None:
            sq, piece_type, defender_type = best_defended
            _verdict, _to = _attack_outcome(board, move, sq, line)
            if _verdict in ("survives", "unknown"):
                return (
                    f"attacks the {PIECE_TYPE_NAMES.get(piece_type, 'piece')} on "
                    f"{chess.square_name(sq)}, which only their "
                    f"{PIECE_TYPE_NAMES.get(defender_type, 'piece')} defends"
                )
            if _verdict == "retreats":
                return (f"drives the {PIECE_TYPE_NAMES.get(piece_type, 'piece')} "
                        f"back to {_to}")
            # Refuted: fall through to the branches below. The same early
            # `return None` in branch 2 is what silenced Mohit's Nd6 card, and
            # this one became reachable the moment branch 2 stopped
            # short-circuiting. Branches 3 and 4 speak about OUR piece's safety,
            # which is true whatever they answer, so reaching them is safe.

        # 3) ESCAPE — the moved piece was hanging (enemy wins it on its old square)
        #    and is safe after the move: the move saves material.
        if moved.piece_type != chess.KING:
            see_before = static_exchange_eval(board, move.from_square, enemy)
            see_after = static_exchange_eval(after, move.to_square, enemy)
            if (see_before or 0) >= 100 and (see_after or 0) <= 0:
                return (f"moves {_own} {PIECE_TYPE_NAMES.get(moved.piece_type, 'piece')} "
                        f"out of danger")

        # 4) DEFENDS — a DIFFERENT friendly piece was hanging before and is safe after
        #    because this move adds a defender (the move rescues it without moving it).
        for sq in chess.SQUARES:
            if sq == move.from_square:
                continue
            fp = board.piece_at(sq)
            if not fp or fp.color != mover or fp.piece_type == chess.KING:
                continue
            if (static_exchange_eval(board, sq, enemy) or 0) >= 100 and \
               (static_exchange_eval(after, sq, enemy) or 0) <= 0 and \
               move.to_square in after.attackers(mover, sq):
                return (f"defends {_own} {PIECE_TYPE_NAMES.get(fp.piece_type, 'piece')} "
                        f"on {chess.square_name(sq)}")

        # 4b) MATE / CHECK / PROMOTION — concrete forcing purposes the floor
        #     was missing (2026-07-14, Q2: "Qc4+ was the stronger move here"
        #     rendered with no why because checks had no branch). All three
        #     are true by construction on the after-board.
        if after.is_checkmate():
            return "delivers checkmate"
        if move.promotion == chess.QUEEN:
            return "makes a new queen"
        if after.is_check():
            # A check that ALSO attacks something wins that thing: the check has
            # to be answered, so the target cannot be defended in time. Naming
            # only the check teaches the tempo and hides why the tempo is worth
            # anything -- reported 2026-09-17 on Qa5+, which hits the king down
            # the a5-e1 diagonal and a defended bishop along the fifth rank.
            # Branch 2 declines that target on purpose (it is defended, and worth
            # less than the queen); SEE on the after-board is what proves the
            # piece actually falls once a second attacker joins.
            check_target = None
            for sq in after.attacks(move.to_square):
                tp = after.piece_at(sq)
                if not tp or tp.color != enemy or tp.piece_type == chess.KING:
                    continue
                see_target = static_exchange_eval(after, sq, mover) or 0
                if see_target >= 100 and (
                    check_target is None or see_target > check_target[1]
                ):
                    check_target = (sq, see_target, tp.piece_type)
            if check_target is not None:
                return (
                    f"gives check and wins the "
                    f"{PIECE_TYPE_NAMES.get(check_target[2], 'piece')} on "
                    f"{chess.square_name(check_target[0])}, because the check "
                    f"has to be answered first"
                )
            # From the MOVER's side: the player they force is the other one.
            if mover_is_user is None:
                return "gives check, forcing a reply"
            return ("gives check, forcing your opponent to respond" if mover_is_user
                    else "gives check, forcing you to respond")

        # 5) PRINCIPLE — castle/center/develop/outpost/rook (transferable idea).
        #
        # `develop` first asks the board what the piece actually does.
        #
        # Mohit opened a card reading "They missed Bg7 -- it brings a new
        # piece into the game" and said the lesson was pathetic, then made
        # the point that settles it: "generally when you play g3, idea is
        # to play bg7, right?" Right -- the pawn step exists TO put the
        # bishop on that square, and e6 postponed the plan g6 had already
        # committed to. The generic phrase below is the string at
        # _REC_PRINCIPLE_PHRASE["develop"], and it was all this branch had.
        #
        # The geometry lives in `move_purposes`, which owns it for the LLM
        # path; calling it here keeps ONE implementation and only the
        # phrasing differs. Facts, never a second opinion about the board.
        if pr == "develop":
            try:
                from services.move_purposes import develop_why as _dev_why
                _dw = _dev_why(board, move) or {}
            except Exception:
                _dw = {}
            _kind = _dw.get("kind")
            if _kind == "bishop_to_the_square_the_pawn_left":
                # Mohit's own words for the rule, in the "it {why}" slot.
                return "is why %s pawn went to %s" % (_own, _dw.get("pawn_on") or "")
            if _kind == "develops_against_a_target" and _dw.get("hits_square"):
                # {opp} is the side NOT moving -- the reader on an opponent
                # card, which is whose man is under the bishop.
                return "comes out and attacks %s %s on %s" % (
                    _opp, _dw.get("hits") or "piece", _dw["hits_square"])
        if pr in _REC_PRINCIPLE_PHRASE:
            return _rec_principle_phrase(pr, mover_is_user)

        # 6) A ROOK PAWN heading at their pawn. Last, because it is a plan
        #    rather than something already true, so anything above it is
        #    more concrete.
        #
        #    Mohit's card ended "Play h4." and stopped. h4 hits nothing,
        #    checks nothing and develops nothing, so every branch above
        #    abstained and the card commanded a move with no reason. The
        #    geometry is move_purposes', same as the develop branch.
        try:
            from services.move_purposes import pawn_storm_why as _storm_why
            _sw = _storm_why(board, move) or {}
        except Exception:
            _sw = {}
        if _sw.get("next_push") and _sw.get("pawn_on"):
            return "sets up %s to attack %s pawn on %s" % (
                _sw["next_push"], _opp, _sw["pawn_on"])

        # 7) A FORK THE LINE REACHES. Last of all, and only where every
        #    branch above abstained, so no working reason is replaced by
        #    this one.
        #
        #    Measured over 300 games: of the forks _line_fork_payoff backs,
        #    32 sit on a card whose caption offers no reason at all --
        #    "Qb8 doesn't change much here. Qd8 would have made things
        #    harder for your opponent", while Qd4 two plies later hits the
        #    bishop and the knight at once and wins one of them. A reason
        #    the board proves beats silence.
        _fork = _line_fork_payoff(board, move, line)
        if _fork is not None:
            _fsan, _first, _second, _fply = _fork
            if _fply == 0:
                return f"hits the {_first} and the {_second} at once"
            return (f"leads to {_fsan}, hitting the {_first} and the "
                    f"{_second} at once")
    except Exception:
        return None
    return None


# ────────────────────────────────────────────────────────────────────
# Public API
# ────────────────────────────────────────────────────────────────────

def shared_attack_squares(
    target_squares: List[str],
    attacker_piece_type: str,
    attacker_color: Optional[chess.Color] = None,
) -> List[str]:
    """Squares from which one piece attacks every target on an empty board.

    This is the canonical shared-square primitive used by geometry lessons.
    It describes the visual relationship only; move legality, blockers, and
    tactical soundness remain separate checks.
    """
    piece_types = {
        "pawn": chess.PAWN,
        "knight": chess.KNIGHT,
        "bishop": chess.BISHOP,
        "rook": chess.ROOK,
        "queen": chess.QUEEN,
        "king": chess.KING,
    }
    piece_type = piece_types.get(str(attacker_piece_type).lower())
    if piece_type is None or not target_squares:
        return []
    try:
        targets = [chess.parse_square(square) for square in target_squares]
    except (TypeError, ValueError):
        return []
    colors = [attacker_color] if attacker_color in (chess.WHITE, chess.BLACK) else [chess.WHITE, chess.BLACK]
    found = set()
    for color in colors:
        for origin in chess.SQUARES:
            board = chess.Board.empty()
            board.set_piece_at(origin, chess.Piece(piece_type, color))
            if all(target in board.attacks(origin) for target in targets):
                found.add(chess.square_name(origin))
    return sorted(found)


def _abandoned_own_guard_facts(
    board_before: chess.Board,
    played_san: str,
    pv_after_played: Sequence[str],
    mover_cp_loss: int,
) -> Dict[str, Any]:
    """Facts for "you walked away from your own guard".

    The mirror of `_removes_the_only_guard`, which explains taking THEIR
    guard. This one explains leaving OURS, and it is the shape behind the card
    Mohit sent back on 2026-10-21 -- e5 pushing the pawn that was holding d5,
    captioned "This move cost you something".

    The clauses live in `services/contrastive_reasoner.q_abandoned_own_defender`
    because the same question also answers for the reasoner bank, and a second
    copy here is how a concept ends up with three services that disagree. This
    function only adapts its answer into facts the caption rules can read.

    Returns an empty dict when the question stays quiet, so every key is
    simply absent rather than present-and-None.
    """
    from services.contrastive_reasoner import q_abandoned_own_defender

    after = board_before.copy()
    try:
        after.push(board_before.parse_san(str(played_san)))
    except (ValueError, AssertionError, TypeError):
        return {}
    answer = q_abandoned_own_defender({
        "before": board_before,
        "after": after,
        "played_san": str(played_san),
        "best_san": "",
        "pv_best": [],
        "pv_played": list(pv_after_played or []),
        "cp_loss": mover_cp_loss,
    })
    if not answer:
        return {}

    # Shape, verb and check come from the question. Nothing here recomputes
    # them: the full three-sentence card in `self_removal_caption.py` renders
    # the same answer, and a concept whose shape is decided twice is a concept
    # that will eventually tell a player two different things.
    return {
        "abandoned_guard_shape": answer["shape"],
        "abandoned_guard_piece": answer["guard"],
        "abandoned_guard_square": answer["guard_from"],
        "abandoned_guard_verb": answer["guard_verb"],
        "abandoned_lost_piece": answer["lost"],
        "abandoned_lost_square": answer["square"],
        "abandoned_taker_piece": answer["taken_by"],
        "abandoned_taken_san": answer["taken_san"],
        "abandoned_guard_gives_check": answer["gives_check"],
    }


def extract_facts(
    *,
    fen_before: str,
    played_san: str,
    best_move_san: Optional[str] = None,
    eval_before_cp: Optional[int] = None,
    eval_after_cp: Optional[int] = None,
    cp_loss: int = 0,
    pv_after_played: Optional[List[str]] = None,
    pv_after_best: Optional[List[str]] = None,
    move_history_san: Optional[List[str]] = None,
    full_move_number: Optional[int] = None,
    mover_is_user: Optional[bool] = None,
    opp_cp_loss: int = 0,
    opp_replies: Optional[List[Dict[str, Any]]] = None,
    opp_reply_is_clear: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Extract the deterministic facts dict for one move.

    Inputs are pure data: a FEN string, the played move (SAN), the
    engine's best move (SAN), eval/cp_loss, and the engine's PV after
    each. No database access, no global state.

    Returns a flat dict whose keys match the contract described in
    `docs/caption_pipeline_design.md` §4. Every key is atomic — no
    interpreted prose, no judgment, no convenience labels.

    Raises:
        chess.InvalidMoveError if played_san cannot be parsed from fen_before.
        ValueError if fen_before is invalid.
    """
    pv_after_played = pv_after_played or []
    pv_after_best = pv_after_best or []
    move_history_san = move_history_san or []
    cp_loss = max(0, cp_loss or 0)

    # Build board_before. If the caller provided move_history, replay it
    # so board_before.move_stack has the previous moves (needed for the
    # forced-recapture check). Otherwise rely on the FEN alone.
    if move_history_san:
        board_before = chess.Board()
        for san in move_history_san:
            try:
                board_before.push_san(san)
            except (chess.InvalidMoveError, chess.IllegalMoveError, ValueError):
                # History invalid — fall back to FEN-only board (no stack)
                board_before = chess.Board(fen_before)
                break
        # Sanity check: replayed position should match the FEN we got
        # (board_before.fen() may differ in halfmove/fullmove counters
        # but the position part should match).
        if " ".join(board_before.fen().split()[:4]) != " ".join(fen_before.split()[:4]):
            # History didn't reach the same position. Trust the FEN.
            board_before = chess.Board(fen_before)
    else:
        board_before = chess.Board(fen_before)

    # Parse the played move.
    played_move = board_before.parse_san(played_san)

    # Build board_after.
    board_after = board_before.copy()
    board_after.push(played_move)

    # ── Stalemate: the win given away ──────────────────────────────────
    # Farhan, reviewing geometry gaps 2026-09-29, wrote this by hand twice
    # because nothing computed it: "Rd1 is a checkmate winning the game on
    # spot while playing f4 results in a stalemate (draw)".
    #
    # Measured over 4,000 games: in 562 winning endgames a stalemating move
    # was on the board and 44 players took it. What those 44 were told
    # includes "Your opponent tidys up the king, keeping it safe" -- on the
    # move that ended a won game as a draw.
    #
    # Two facts, because they are different lessons. Stalemating from a dead
    # position is nothing; stalemating a win away is the whole game.
    played_is_stalemate = board_after.is_stalemate()
    mover_was_winning = False
    if played_is_stalemate and eval_before_cp is not None:
        # eval is white-POV; ask whether the player who moved was winning.
        _mover_cp = (int(eval_before_cp) if board_before.turn == chess.WHITE
                     else -int(eval_before_cp))
        mover_was_winning = _mover_cp >= 300
    played_stalemate_threw_away_win = played_is_stalemate and mover_was_winning

    # ── Engine truth (pass-through) ────────────────────────────────────
    played_is_best = (
        best_move_san is not None
        and _normalize_san(played_san) == _normalize_san(best_move_san)
    )

    # ── Position facts ─────────────────────────────────────────────────
    moving_piece = board_before.piece_at(played_move.from_square)
    moving_piece_type = moving_piece.piece_type if moving_piece else None
    moving_piece_color = moving_piece.color if moving_piece else None

    is_capture = board_before.is_capture(played_move)
    captured_piece = None
    if is_capture:
        # Detect en-passant: in EP, the captured pawn is NOT on
        # played_move.to_square — it's one rank behind/ahead.
        if board_before.is_en_passant(played_move):
            captured_piece = chess.Piece(chess.PAWN, not board_before.turn)
        else:
            captured_piece = board_before.piece_at(played_move.to_square)
    captured_piece_type_name = (
        PIECE_TYPE_NAMES.get(captured_piece.piece_type)
        if captured_piece else None
    )

    is_check = board_after.is_check()
    is_checkmate = board_after.is_checkmate()
    is_castling = board_before.is_castling(played_move)

    # ── OPPONENT FAILURE-MODE facts (2026-06-06) ───────────────────────
    # Only meaningful for OPPONENT moves where the engine's best_move was
    # available (Phase 0: stockfish_service now stores opp best_move + PV
    # for opp mistakes/blunders). These explain WHY the opponent's move
    # was bad — what they should have played — instead of the bare
    # "Opponent's X is a mistake." shell. Parallel to the user-side
    # failure_mode_clauses but from the opponent's perspective.
    #
    # missed_capture: opp had a capture available (best_move) that wins
    #   material, and played something else. The canonical case
    #   (fb_4899b11157fa Nbd7): Black could play Qxd4 grabbing a free
    #   pawn but played Nbd7 instead.
    opp_failure_missed_capture = False
    opp_missed_capture_san: Optional[str] = None
    opp_missed_capture_piece: Optional[str] = None
    opp_missed_capture_square: Optional[str] = None
    opp_failure_missed_mate = False
    opp_missed_mate_san: Optional[str] = None
    # Same square, wrong piece. Mohit 2026-10-06, on "Opponent's Qf6 is a
    # mistake. Play Be3 -- it brings a new piece into the game": "see no
    # teaching, i really don't understand why it was an opponent mistake".
    #
    # He is right that the sentence never says what was wrong with Qf6. The
    # engine does: its best move there was Nf6 -- the KNIGHT wanted that
    # square. The queen took it, which blocks the knight's development and
    # parks the queen where Bg5 and e5 both hit her. Eval +81 -> +185.
    #
    # The fact is cheap and exact: their move and the engine's move end on the
    # SAME square with a DIFFERENT piece. Measured over 400 games, 187 of the
    # 3,976 moves with a different best are this shape, and it covers two
    # lessons a 600-1500 player needs -- recapturing with the wrong man
    # (Qxd4 for exd4, Nxe5 for dxe5) and developing the wrong piece to a good
    # square (Qd7 where Nd7 belonged).
    # Our own king with no way off the back rank. Mohit 2026-10-06, on a card
    # that correctly said "Bb3 lets Rxc3 win your rook on c3" and stopped
    # there: "this is backrank mate but doesn't show in caption or arrows".
    #
    # On 6k1/p4ppp/6q1/8/1PbP4/P1r2P2/5KPP/2RQ4 b the king on g8 has f7, g7
    # and h7 all occupied by its OWN pawns, and after Bb3 Rxc3 White's rook
    # bears down the open c-file: a quiet move like a6 then loses to Rc8#.
    #
    # board_concepts.back_rank_weakness already knows all of this -- it
    # returns pawns_blocking 3, heavy_pieces_bearing_down ['c3'] and
    # exploitable True on exactly this position -- and has never been wired to
    # a caption. 151 of 2,539 user-mistake cards over 400 games are
    # exploitable, 43 of them created by the move itself.
    #
    # Deliberately NOT a mate claim: here Black holds with Be6 or Qf6, so the
    # honest sentence is that the king has no escape squares, not that this
    # loses to mate.
    back_rank_exposed = False
    back_rank_king_square: Optional[str] = None
    back_rank_pawn_count: Optional[int] = None
    back_rank_attacker_square: Optional[str] = None
    opp_failure_wrong_piece = False
    opp_wrong_piece_square: Optional[str] = None
    opp_wrong_piece_played: Optional[str] = None
    opp_wrong_piece_wanted: Optional[str] = None
    opp_wrong_piece_is_recapture = False

    # Computed on the board AFTER our move, and again after their best reply,
    # because the rook usually only reaches the open file by capturing: on the
    # reported card the weakness is not exploitable until Rxc3 has happened.
    if mover_is_user is not False:
        try:
            from services.board_concepts import back_rank_weakness
            _us = board_before.turn
            _already = (back_rank_weakness(board_before, _us) or {}).get("exploitable")
            _probe = board_before.copy()
            _probe.push(board_before.parse_san(str(played_san)))
            _states = [back_rank_weakness(_probe, _us) or {}]
            _reply = (pv_after_played or [None])[0]
            if _reply:
                try:
                    _nb = _probe.copy()
                    _nb.push(_nb.parse_san(str(_reply)))
                    _states.append(back_rank_weakness(_nb, _us) or {})
                except (ValueError, AssertionError):
                    pass
            for _st in _states:
                if not _st.get("exploitable"):
                    continue
                _heavies = _st.get("heavy_pieces_bearing_down") or []
                if not _heavies:
                    continue
                back_rank_exposed = True
                back_rank_king_square = _st.get("king_square")
                back_rank_pawn_count = _st.get("pawns_blocking")
                back_rank_attacker_square = _heavies[0]
                break
        except Exception:
            back_rank_exposed = False
    opp_failure_missed_tactic = False
    opp_missed_tactic_san: Optional[str] = None
    opp_missed_tactic_desc: Optional[str] = None
    if (mover_is_user is False and best_move_san
            and not played_is_best):
        try:
            _bm = board_before.parse_san(best_move_san)
            # missed capture: best move is a capture of a real piece
            if board_before.is_capture(_bm):
                if board_before.is_en_passant(_bm):
                    _cap_pc = chess.Piece(chess.PAWN, not board_before.turn)
                    _cap_sq = _bm.to_square
                else:
                    _cap_pc = board_before.piece_at(_bm.to_square)
                    _cap_sq = _bm.to_square
                # "for free" has to be earned. Until 2026-09-28 this flag was
                # set by `is_capture` alone, so ANY capture the opponent passed
                # up was rendered as a free piece. Mohit flagged move 4 of
                # 26d74ad6: "Opponent's d6 is a mistake -- they had Nxe4,
                # grabbing your pawn on e4 for free." On
                # `r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R b`
                # the e4 pawn is defended by the knight on c3, and the whole
                # line Nxe4 Nxe4 d5 Bd3 dxe4 Bxe4 settles dead level. Nothing
                # was free and nothing was won.
                #
                # legal_exchange_gain plays the captures out on a real board,
                # king recaptures included, so it answers the question the word
                # "free" actually asks. Requiring the FULL value of the piece
                # is what separates "they could have taken it and kept it"
                # from "they could have started a trade".
                _cap_gain = 0
                if _cap_pc is not None:
                    try:
                        _cap_gain = legal_exchange_gain(
                            board_before,
                            _cap_sq,
                            board_before.turn,
                            first_move=_bm,
                        )
                    except (ValueError, TypeError):
                        _cap_gain = 0
                # Does the material EXPLAIN the loss, or just accompany it?
                #
                # Mohit 2026-10-17, on a card that answered a 431cp mistake
                # with "they had Bxf5, grabbing your pawn on f5 for free":
                # "taking a pawn should just be around 1 or 1.5 cp, right?
                # not 4 something, so obviously there is a bigger threat."
                #
                # He is right, and the test is a subtraction on numbers the
                # card already holds. _cap_gain is what the capture actually
                # wins, played out with king recaptures; opp_cp_loss is what
                # the move cost. When the second is far larger than the first,
                # the free piece is a true fact that is not the reason, and a
                # card that leads with it under-explains by construction.
                #
                # Measured over 600 games / 423 cards where this fires, by the
                # size of the gap between cost and prize:
                #     gap < 100cp   231  54.6%   material explains it
                #     gap >= 100cp  192  45.4%
                #     gap >= 200cp  118  27.9%   <- gated here
                #     gap >= 300cp   91  21.5%
                # with cases like "best Qxe3+ wins 100cp, move cost 773cp".
                #
                # 200cp is two pawns of loss the sentence cannot account for.
                # Below that the capture is a fair summary and the lead stays.
                _unexplained = abs(int(opp_cp_loss or 0)) - int(_cap_gain or 0)
                if _cap_pc is not None and _cap_gain >= PIECE_VALUE_CP.get(
                    _cap_pc.piece_type, 0
                ) and _unexplained < 200:
                    opp_failure_missed_capture = True
                    opp_missed_capture_san = best_move_san
                    opp_missed_capture_piece = PIECE_TYPE_NAMES.get(
                        _cap_pc.piece_type, "piece"
                    )
                    opp_missed_capture_square = chess.SQUARE_NAMES[_cap_sq]
            # missed mate: the best-move PV forces mate
            if pv_after_best and any("#" in m for m in pv_after_best[:6]):
                opp_failure_missed_mate = True
                opp_missed_mate_san = best_move_san
            # same square, wrong piece -- see the note where these are declared
            try:
                _played_mv = board_before.parse_san(str(played_san))
            except (ValueError, AssertionError):
                _played_mv = None
            if _played_mv is not None and _played_mv.to_square == _bm.to_square:
                _played_pc = board_before.piece_at(_played_mv.from_square)
                _wanted_pc = board_before.piece_at(_bm.from_square)
                if (_played_pc is not None and _wanted_pc is not None
                        and _played_pc.piece_type != _wanted_pc.piece_type):
                    opp_failure_wrong_piece = True
                    opp_wrong_piece_square = chess.SQUARE_NAMES[_bm.to_square]
                    opp_wrong_piece_played = PIECE_TYPE_NAMES.get(
                        _played_pc.piece_type, "piece")
                    opp_wrong_piece_wanted = PIECE_TYPE_NAMES.get(
                        _wanted_pc.piece_type, "piece")
                    opp_wrong_piece_is_recapture = board_before.is_capture(_bm)
            # missed tactic: the best move is a quiet (non-capture) FORK against
            # the user — they had a strong double-attack and played something else.
            # Explains the danger the user DODGED (Na4 case: missed Nd5 forking the
            # e7 bishop + f6 knight). Parth QA 2026-06-22. Engine already endorsed
            # best_move as far superior, so naming its fork is safe.
            if (not opp_failure_missed_capture
                    and not board_before.is_capture(_bm)):
                _sim = board_before.copy(); _sim.push(_bm)
                _user_color = not board_before.turn  # opp is to move → user is the other
                _tgts = []
                for _ts in _sim.attacks(_bm.to_square):
                    _tp = _sim.piece_at(_ts)
                    if (_tp and _tp.color == _user_color and _tp.piece_type in (
                            chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)):
                        _tgts.append((_ts, _tp.piece_type))
                # Winnability gate so "forking" is truthful, not a double-attack on
                # two defended equals: at least one target must be undefended OR worth
                # more than the forking piece (capturing it wins material).
                _forker_val = PIECE_VALUE_CP.get(_sim.piece_at(_bm.to_square).piece_type, 0)
                _winnable = any(
                    PIECE_VALUE_CP.get(_p, 0) > _forker_val
                    or not _sim.attackers(_user_color, _s)
                    for _s, _p in _tgts)
                if len(_tgts) >= 2 and _winnable:
                    _tgts.sort(key=lambda x: -PIECE_VALUE_CP.get(x[1], 0))
                    (_s1, _p1), (_s2, _p2) = _tgts[0], _tgts[1]
                    opp_failure_missed_tactic = True
                    opp_missed_tactic_san = best_move_san
                    opp_missed_tactic_desc = (
                        "forking your %s on %s and %s on %s" % (
                            chess.piece_name(_p1), chess.square_name(_s1),
                            chess.piece_name(_p2), chess.square_name(_s2)))
        except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError, AssertionError):
            # best_move_san didn't parse on board_before (PGN/eval drift).
            # Leave facts unset rather than raising.
            pass
    is_promotion = played_move.promotion is not None
    forced_recapture = _is_forced_recapture(board_before, played_move)

    target_square = chess.square_name(played_move.to_square)
    from_square = chess.square_name(played_move.from_square)

    # ── Attack/defense math (raw lists; SEE comes in commit #2) ────────
    # All measured on board_after (the position after the move).
    own_color = moving_piece_color if moving_piece_color is not None else board_before.turn
    opp_color = not own_color

    attackers_on_target = _attackers_of(board_after, opp_color, played_move.to_square)
    defenders_on_target = _attackers_of(board_after, own_color, played_move.to_square)

    # ── SEE-driven exchange truth (commit #2) ──────────────────────────
    # Raw attacker/defender counts above are kept for renderer reference
    # but DO NOT drive trigger logic. SEE handles pinned/x-ray/value-
    # imbalance correctly by simulating the actual cheapest-first
    # recapture sequence.
    see_played_capture_cp = _see_for_played_move(board_before, played_move)
    # For non-capture moves: would opponent win material capturing on
    # target_square next? SEE from their POV in board_after.
    target_square_exchange_cp = None
    if not is_capture:
        target_square_exchange_cp = _target_square_exchange_cp(board_after, played_move.to_square)

    # `is_exchange_losing` consolidates the two SEE signals:
    #   - if it's a capture: SEE for the played capture is negative
    #   - if not a capture: opponent's SEE on the target square is positive
    #     (meaning OUR piece is in danger of being won)
    if is_capture and see_played_capture_cp is not None:
        is_exchange_losing = see_played_capture_cp < -EXCHANGE_LOSS_THRESHOLD_CP
        exchange_loss_cp = abs(see_played_capture_cp) if see_played_capture_cp < 0 else 0
    elif target_square_exchange_cp is not None:
        is_exchange_losing = target_square_exchange_cp > EXCHANGE_LOSS_THRESHOLD_CP
        exchange_loss_cp = target_square_exchange_cp if target_square_exchange_cp > 0 else 0
    else:
        is_exchange_losing = False
        exchange_loss_cp = 0

    # ── Effective attackers/defenders (SEE-participating, pin-filtered) ─
    # Distinct from the RAW lists above. Effective = the pieces that
    # actually take part in the exchange sequence. Renderers should
    # prefer these for trigger logic; raw lists stay for reference.
    initiating_for_target = opp_color  # who'd start a capture sequence on the target?
    if is_capture:
        # The piece sitting on target was captured — exchange continues from
        # opponent's POV (they'd recapture).
        initiating_for_target = opp_color
    effective_attackers, effective_defenders = _exchange_participants(
        board_after, played_move.to_square, initiating_for_target
    )

    # ── Phase / full move number (needed by detectors below) ────────────
    full_move = full_move_number or board_before.fullmove_number
    phase = _detect_phase(board_before, full_move)

    # ── Threats created by the played move (structured evidence) ────────
    threats_created = _threats_created(board_before, board_after, played_move)

    # ── Pieces that lost a defender (structured evidence) ──────────────
    pieces_now_undefended = _pieces_now_undefended(board_before, board_after, played_move)

    # ── Opponent's expected reply (2026-05-13) ─────────────────────────
    # pv_after_played[0] is the engine's expected opponent response after
    # the played move. For R12_blunder's WHY composition (and any future
    # rule that needs to say "after their reply, X happens"), expose:
    #   - opp_reply_san: the SAN of opp's first move
    #   - opp_reply_attacks_played_piece: True if opp's reply attacks the
    #     square the played piece landed on (covers "your knight is now
    #     attacked with no safe square" cases like Ne5 -> f4)
    #   - opp_reply_captures_piece_type: piece type captured by opp's
    #     reply, if any (covers "opponent wins your X" cases)
    opp_reply_san: Optional[str] = None
    opp_reply_attacks_played_piece: bool = False
    opp_reply_captures_piece_type: Optional[str] = None
    opp_reply_captures_square: Optional[str] = None
    # ── The consequence that arrives LATER than the first reply ───────────
    # Every one of R12's nine played-move failure predicates keys on
    # opp_reply_* — the FIRST ply of the stored line and nothing else. Measured
    # 2026-09-30 over 12,000 stored lines: 26.8% resolve at ply 1, and a
    # further 36.0% resolve later (ply 3 alone is 17.5%) where no predicate can
    # see them. Those cards fall through to "X was better — it develops a
    # piece", which is why 80% of the ALT_WHY_ONLY class comes out of R12.
    #
    # This walks the engine's own stored line and records the first capture of
    # one of the MOVER's pieces at ply >= 2, but only when the line ENDS with
    # the mover down material — so an even trade inside the line is not
    # reported as a loss. Nothing is forecast: the moves are the engine's, and
    # the capture and the closing balance are both computed on the board.
    line_loss_piece_type: Optional[str] = None
    line_loss_square: Optional[str] = None
    line_loss_san: Optional[str] = None
    line_loss_ply: Optional[int] = None
    # WHY-BAD enrichment (2026-06-23): the played move DROPS material — the
    # opponent's best reply wins a piece/pawn (SEE-verified), and it is NOT an
    # equal recapture of the user's own just-captured piece. Lets a quiet move
    # that hangs material (e.g. Bc5 -> Nxc5) get a concrete why-bad instead of a
    # bare "is a mistake" + generic principle. Filled in the capture branch below.
    played_drops_material: bool = False
    played_material_story: str = ""      # drops | trades | wins
    played_material_net_pawns: Optional[int] = None
    played_drops_piece: Optional[str] = None
    played_drops_to_san: Optional[str] = None
    # Mohit 2026-06-06 (fb_22528b6266b1, Parth): when the played move is
    # a capture AND opp_reply captures on the same square, both SANs
    # render identically ("Bxe5 hangs to Bxe5 winning your bishop") —
    # a confusing tautology. This fact lets the template switch to a
    # recapture-specific branch that names the square instead.
    opp_reply_recaptures_on_played_square: bool = False
    played_to_square: Optional[str] = None
    # Mohit 2026-06-02: fork detection (Phase 2 of why_played_wrong
    # spec). Covers m24 Qb8 from the 2026-06-01 feedback batch — Qb8
    # didn't walk into an attack on the queen itself (opp_reply_attacks_
    # played_piece=False) but Nb7 forked the queen on c8 and the rook
    # on a8. New facts:
    #   opp_reply_creates_fork: True when opp's reply attacks ≥2 user
    #                           pieces (or 1 king + ≥1 piece) from its
    #                           landing square, where targets weren't
    #                           ALREADY attacked by that piece's old
    #                           square — i.e. the fork is created BY
    #                           the move, not pre-existing.
    #   fork_target_1, fork_target_2: piece-type names of the two
    #     most-valuable targets (king named separately as "king" so
    #     templates can phrase "your king and queen").
    #   fork_target_1_square, fork_target_2_square: squares for the
    #     same two targets. Templates can phrase "your queen on c8
    #     and rook on a8".
    opp_reply_creates_fork: bool = False
    fork_target_1: Optional[str] = None
    fork_target_2: Optional[str] = None
    fork_target_1_square: Optional[str] = None
    fork_target_2_square: Optional[str] = None
    # Is the opponent's reply actually THE answer, or one of several equal
    # ones? opp_reply_san is a single move taken from the stored line, and a
    # caption built on it reads as certain. Measured 2026-09-24 on a real
    # position: after 6.Qd2 the top two replies were Bxc4 and h6, 8cp apart,
    # and two engines at the same depth ordered them differently. They teach
    # different lessons (a bishop trade vs a pawn chasing a bishop off g5), so
    # naming either one as "what your opponent does" is a coin flip dressed as
    # analysis. When this is False, templates should avoid the confident
    # "lets {opp_reply_san} ..." phrasing.
    opp_reply_alternatives: List[str] = []
    if opp_replies:
        opp_reply_alternatives = [
            r.get("move_san") for r in opp_replies if r.get("move_san")
        ]
    if opp_reply_is_clear is None and opp_replies and len(opp_replies) >= 2:
        _a = opp_replies[0].get("eval_cp")
        _b = opp_replies[1].get("eval_cp")
        if _a is not None and _b is not None:
            opp_reply_is_clear = abs(_a - _b) > 30
    if pv_after_played:
        # ── Deeper-line material loss (see the note by line_loss_* above) ──
        # Mover POV throughout: positive means the mover is ahead.
        try:
            _mover_white = board_before.turn == chess.WHITE
            _LV = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 300,
                   chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}

            def _bal(bd: chess.Board) -> int:
                t = 0
                for _p in bd.piece_map().values():
                    t += _LV[_p.piece_type] * (1 if _p.color == chess.WHITE else -1)
                return t if _mover_white else -t

            _sim = board_after.copy(stack=False)
            _base = _bal(_sim)
            _first: Optional[tuple] = None
            for _i, _san in enumerate(pv_after_played, start=1):
                try:
                    _mv = _sim.parse_san((_san or "").strip())
                except (chess.InvalidMoveError, chess.IllegalMoveError, ValueError):
                    # The stored line goes illegal partway. The claim's premise
                    # is "the line ENDS with the mover down material", and a
                    # truncated line cannot establish that -- 3 of 7,145 firings
                    # were unprovable for exactly this reason on 2026-09-30.
                    # Abandon rather than claim from a prefix.
                    _first = None
                    break
                _victim = _sim.piece_at(_mv.to_square) if _sim.is_capture(_mv) else None
                # A capture of the MOVER's own piece, from ply 2 on (ply 1 is
                # already covered by the opp_reply_* predicates above).
                if (_first is None and _i >= 2 and _victim is not None
                        and _victim.color == board_before.turn):
                    _first = (_i, PIECE_TYPE_NAMES.get(_victim.piece_type, "piece"),
                              chess.SQUARE_NAMES[_mv.to_square], (_san or "").strip())
                _sim.push(_mv)
            # Only report it when the line actually ends with the mover worse
            # off by at least a pawn. Without this an even trade two moves deep
            # would be captioned as losing a piece.
            if _first is not None and (_base - _bal(_sim)) >= 100:
                line_loss_ply = _first[0]
                line_loss_piece_type = _first[1]
                line_loss_square = _first[2]
                line_loss_san = _first[3]
        except Exception:
            # Facts are never load-bearing; a bad line must not break the card.
            pass

        raw = (pv_after_played[0] or "").strip()
        if raw:
            opp_reply_san = raw
            try:
                opp_mv = board_after.parse_san(raw)
                if board_after.is_capture(opp_mv):
                    captured = board_after.piece_at(opp_mv.to_square)
                    if captured:
                        opp_reply_captures_piece_type = PIECE_TYPE_NAMES.get(
                            captured.piece_type, "piece"
                        )
                        opp_reply_captures_square = chess.SQUARE_NAMES[opp_mv.to_square]
                    # Recapture detection (2026-06-06): the played move
                    # was a capture AND opp_reply captures on the same
                    # square. Without this branch, the failure template
                    # renders "Bxe5 hangs to Bxe5 winning your bishop" —
                    # confusing tautology.
                    if (
                        board_before.is_capture(played_move)
                        and opp_mv.to_square == played_move.to_square
                    ):
                        opp_reply_recaptures_on_played_square = True
                        played_to_square = chess.SQUARE_NAMES[played_move.to_square]
                    # WHY-BAD: the reply WINS material (SEE>=100). Gated to a
                    # NON-capture played move — a clean "you moved and left this
                    # hanging" story. (A played CAPTURE that also drops material is
                    # a murkier net-trade; skip it to avoid confusing framing.)
                    _drop_see = static_exchange_eval(board_after, opp_mv.to_square, board_after.turn)
                    # ...and then SAY WHICH IT IS. Not whether to speak -- what
                    # the truth is.
                    #
                    # Mohit, 2026-10-22, on move 25 of game 73b06bdd, where the
                    # card read "Bd6+ is a major blunder - it drops the bishop
                    # after Qxd6". White loses the bishop on d6 and wins the rook
                    # on g8 two plies later, ending +2 pawns. Measured over the
                    # corpus: the claim fires on 19,036 user cards and 3,267 of
                    # them (17.2%) end level or AHEAD. Two of them tell a player
                    # they dropped a piece while the line leaves them SEVEN and
                    # EIGHT pawns up.
                    #
                    # The first fix suppressed those 3,267, and Mohit was right
                    # to reject it: "why the hell silenced, why don't you fix
                    # things right way? it should tell what it really is... we
                    # are not live, so we have to fix things, not silence them."
                    # Silencing was also against a rule already on the books --
                    # coverage is first-class, a mediocre caption beats silence,
                    # and the truth bar is met by saying something TRUE, not by
                    # saying nothing.
                    #
                    # So the net decides the WORD, and every one of these cards
                    # still gets a sentence:
                    #     net < 0   you lose material      -> "drops"
                    #     net == 0  it is an even trade    -> "trades off"
                    #     net > 0   you come out ahead     -> "wins material"
                    # and in the last two the move is still a mistake, so the
                    # card must look elsewhere for the reason -- which is the
                    # honest outcome, not a missing one.
                    _drop_see = static_exchange_eval(board_after, opp_mv.to_square, board_after.turn)
                    if (_drop_see or 0) >= 100 and not board_before.is_capture(played_move):
                        played_drops_piece = opp_reply_captures_piece_type
                        played_drops_to_san = raw
                        _net = _material_swing_pawns(
                            board_after, pv_after_played, board_before.turn)
                        played_material_net_pawns = _net
                        if _net is None or _net < 0:
                            # None = the line will not replay, so we cannot
                            # refute the one-ply reading; keep it.
                            played_drops_material = True
                            played_material_story = "drops"
                        elif _net == 0:
                            played_material_story = "trades"
                        else:
                            played_material_story = "wins"
                sim = board_after.copy()
                sim.push(opp_mv)

                # Determine user's color (needed for both attacks and fork detection)
                _user_color = played_move and board_before.piece_at(played_move.from_square)
                _user_color = _user_color.color if _user_color else None

                # After opp's reply, does its piece attack the square our
                # played piece is sitting on? Gate on defender count: only
                # flag as attacked if more opp attackers than our defenders.
                # Per issue fb_0f74b8a30d24: "After Qxd4, your knight on f4
                # is under attack" but knight was defended by bishop — never
                # mention "under attack" if piece is actually defended.
                if played_move.to_square in sim.attacks(opp_mv.to_square):
                    if _user_color is not None:
                        opp_attackers = len(sim.attackers(not _user_color, played_move.to_square))
                        own_defenders = len(sim.attackers(_user_color, played_move.to_square))
                        # Only flag as "under attack" if undefended or more attacked than defended
                        if opp_attackers > own_defenders:
                            opp_reply_attacks_played_piece = True
                    else:
                        opp_reply_attacks_played_piece = True

                # Fork detection: identify which user pieces opp's
                # moved piece attacks from its NEW square. The played
                # piece itself is excluded if already counted (that's
                # the attacks_played fact). King is always a target;
                # other pieces only count if value >= minor (knight/
                # bishop+). Pawns excluded.
                attacked_by_opp = sim.attacks(opp_mv.to_square)
                _PIECE_VALUE_MIN_FOR_FORK = 3  # knight value
                _targets: list = []
                if _user_color is not None:
                    for sq in attacked_by_opp:
                        pc = sim.piece_at(sq)
                        if pc is None or pc.color != _user_color:
                            continue
                        if pc.piece_type == chess.KING:
                            _targets.append(("king", chess.SQUARE_NAMES[sq], 1000))
                        else:
                            val = {chess.QUEEN: 9, chess.ROOK: 5,
                                   chess.BISHOP: 3, chess.KNIGHT: 3,
                                   chess.PAWN: 1}.get(pc.piece_type, 0)
                            if val >= _PIECE_VALUE_MIN_FOR_FORK:
                                name = PIECE_TYPE_NAMES.get(pc.piece_type, "piece")
                                _targets.append((name, chess.SQUARE_NAMES[sq], val))
                # Need 2+ targets to be a fork. Sort by value desc so
                # the more impressive target is named first. Two pieces
                # attacked is not yet a fork: the card names one only when
                # the fork prover shows it wins material whatever they
                # reply (position_reasons.is_proved_fork). 5a26ab68: "Bd3
                # allows Nc5 forking your queen on a4 and bishop on d3",
                # and the stored line goes Nc5 Qc2, guarding the bishop.
                if len(_targets) >= 2 and _fork_wins(
                        board_after, opp_mv, board_before, played_move,
                        list(pv_after_played or []), [t[1] for t in _targets if t[0] != "king"]):
                    _targets.sort(key=lambda t: -t[2])
                    opp_reply_creates_fork = True
                    fork_target_1 = _targets[0][0]
                    fork_target_1_square = _targets[0][1]
                    fork_target_2 = _targets[1][0]
                    fork_target_2_square = _targets[1][1]
            except (chess.IllegalMoveError, chess.InvalidMoveError, ValueError, AssertionError):
                # PGN drift defensive — pv_after_played may not align with
                # board_after in rare cases. Leave facts empty rather than
                # raising.
                pass

    # ── User move failures (NEW detectors 2026-07-14) ────────────────────
    # Wire built-but-unwired detectors into the central facts layer.
    # Non-fatal: detector errors are caught and logged; facts stay empty.
    played_hangs_result = None
    played_hangs_square = None
    played_hangs_piece = None
    try:
        from services.played_hangs_detector import detect_played_hangs

        # cp_loss is NOT optional here. The detector's own docstring says
        # "Pass cp_loss to apply the gates; omit it to get raw detection
        # (testing)", and this call -- the one that reaches a player through
        # R12_blunder -- omitted it, so the gates validated on 2026-06-06
        # against 105 flagged FENs have never applied to a caption.
        #
        # Measured 2026-09-18 over 1,238 hang facts on R12-eligible moves:
        # 542 (44%) would be dropped by the gates. 332 sit at cp_loss 30-99,
        # below the threshold the detector was validated at (R12 fires from
        # 30, the detector wants 100); 220 name a piece too small to explain
        # the loss. One of those is literally "O-O-O at cp_loss 676 names the
        # pawn on a3" -- the case the docstring cites as the reason the gate
        # exists.
        # A mate on the board before or after means the mate path should
        # speak, not this one. Stockfish stores mate as 10000 - 10*mate_in.
        _mate_in_play = (
            (eval_before_cp is not None and abs(int(eval_before_cp)) >= 9000)
            or (eval_after_cp is not None and abs(int(eval_after_cp)) >= 9000)
        )
        _hangs = detect_played_hangs(
            board_before, played_move, cp_loss, mate_in_play=_mate_in_play)
        if _hangs:
            played_hangs_result = True
            played_hangs_square = _hangs.get("square")
            played_hangs_piece = _hangs.get("piece")
    except Exception as e:
        logger.warning(f"played_hangs_detector failed: {e}")

    # ── Opponent move failures (NEW detectors 2026-07-14) ────────────────
    opp_traded_active_result = None
    opp_traded_active_piece = None
    opp_traded_active_square = None
    opp_traded_active_recapture = None
    try:
        if mover_is_user is False:  # opponent move
            from services.opp_traded_active_detector import detect_opp_traded_active
            _opp_ta = detect_opp_traded_active(board_before, played_move, pv_after_played, cp_loss)
            if _opp_ta:
                opp_traded_active_result = True
                opp_traded_active_piece = _opp_ta.get("piece")
                opp_traded_active_square = _opp_ta.get("square")
                opp_traded_active_recapture = _opp_ta.get("recapture_san")
    except Exception as e:
        logger.warning(f"opp_traded_active_detector failed: {e}")

    opp_quiet_threat_result = None
    opp_quiet_threat_piece = None
    opp_quiet_threat_square = None
    opp_quiet_threat_best = None
    try:
        if mover_is_user is False:  # opponent move
            from services.opp_quiet_threat_detector import detect_quiet_when_threatened
            _opp_qt = detect_quiet_when_threatened(board_before, played_move, best_move_san, cp_loss)
            if _opp_qt:
                opp_quiet_threat_result = True
                opp_quiet_threat_piece = _opp_qt.get("piece")
                opp_quiet_threat_square = _opp_qt.get("square")
                opp_quiet_threat_best = _opp_qt.get("best_san")
    except Exception as e:
        logger.warning(f"opp_quiet_threat_detector failed: {e}")

    # ── Tactic-shape evidence (commit #3 + renamed in #4a) ──────────────
    # All detectors emit structured evidence per LAW 3. Names changed
    # from {fork/pin/skewer/discovery}_shape to more primitive forms:
    #   multi_target_attack — "one attacker, multiple targets"
    #   aligned_pieces     — "three pieces on a line" (renderer picks
    #                        pin/skewer/x-ray via front_value_vs_rear)
    #   discovered_attack  — "uncovered attacker via played move"
    multi_target_attack_evidence = _multi_target_attack_evidence(
        threats_created, board_after, played_move
    )
    # User-flagged bug 2026-05-13 (fb_69b32c5fdcbf): R03 fired
    # "Nf3. Pins the knight on f6 against the queen on d8" — knight Nf3
    # can't pin (knights aren't sliders), so the pin must have been
    # pre-existing in the position. R03 assumed the played move CREATED
    # the pin (match_kind: played_move) but the detector emitted ANY
    # pin geometry in the post-move board. Fix: compute the delta vs
    # board_before, emit only pins the played move actually created.
    _aligned_after = _aligned_pieces_evidence(board_after, own_color)
    _aligned_before = _aligned_pieces_evidence(board_before, own_color)
    _before_keys = {
        (s["attacker_square"], s["front_piece_square"], s["rear_piece_square"])
        for s in _aligned_before
    }
    # Also dedup by the target pair (front, rear): a slider that slides
    # along its existing pin line (e.g. Bc5→Bb6 keeps pinning f2 against
    # the king on g1) gets a NEW attacker_square in the after-position
    # but isn't a new tactical pin. Mohit 2026-05-25 on m8 Bb6 — caption
    # claimed "pin or skewer the front one with a slider" on what was
    # just a bishop retreat along an already-active diagonal.
    _before_target_pairs = {
        (s["front_piece_square"], s["rear_piece_square"])
        for s in _aligned_before
    }
    # And: if the played piece's FROM-square was already on the same ray
    # through (attacker, rear), the pin was geometrically pre-existing
    # even if there was no front piece between then (e.g. a now-blocked
    # version of the same line). Belt-and-braces with the target-pair check.
    def _from_on_same_ray(s: Dict[str, Any]) -> bool:
        try:
            atk = chess.parse_square(s["attacker_square"])
            rear = chess.parse_square(s["rear_piece_square"])
            return played_move.from_square in chess.SquareSet(chess.ray(atk, rear))
        except Exception:
            return False

    aligned_pieces_evidence = [
        s for s in _aligned_after
        if (s["attacker_square"], s["front_piece_square"], s["rear_piece_square"]) not in _before_keys
        and (s["front_piece_square"], s["rear_piece_square"]) not in _before_target_pairs
        and not _from_on_same_ray(s)
    ]

    # The mirror shape: two of OUR units on one line for an enemy slider to
    # enter. Computed on board_BEFORE because the claim is "this weakness was
    # already there and your move did not deal with it" — which is also what
    # the §0b measurement used, so the numbers in the scope describe this code.
    own_alignment_confirmed = _confirm_own_alignment(
        board_before, own_color, played_san, best_move_san, pv_after_played
    )
    discovered_attack_evidence = _discovered_attack_evidence(
        board_before, board_after, played_move
    )

    # ── Queen sortie evidence (NOT a boolean — evidence per LAW 3) ─────
    queen_sortie_evidence = _queen_sortie_evidence(
        board_before, played_move, move_history_san, full_move
    )

    # ── PV material walks (commit #4a) ──────────────────────────────────
    # SEE handles immediate exchange material. The PV walk handles multi-
    # ply tactical sequences (e.g. a 4-ply combo that wins a piece on
    # the third move). The two layers stack: SEE for one-shot exchanges,
    # PV-walk for sequences.
    #
    # Convention: both pv_after_played and pv_after_best may or may not
    # include the leading move (depends on engine record format).
    # _normalize_pv_starting_with_move handles both — the played move
    # is prepended only if missing.
    played_pv_normalized = _normalize_pv_starting_with(played_san, pv_after_played)
    best_pv_normalized = (
        _normalize_pv_starting_with(best_move_san, pv_after_best)
        if best_move_san else []
    )
    material_delta_played_cp = _pv_material_delta(
        board_before, played_pv_normalized, own_color
    )
    material_delta_best_cp = _pv_material_delta(
        board_before, best_pv_normalized, own_color
    ) if best_pv_normalized else 0

    # `free_capture` means PURELY "no recapture exists" — there is no
    # opponent piece (of the owner's color) attacking the target square
    # in board_before. This is geometric, not PV-derived: a 4-ply
    # exchange that nets positive material (e.g. bishop-for-knight
    # trade in commit's case A) is NOT a free capture even though
    # net material is positive. The renderer needs to distinguish
    # "took a piece nothing defends" from "won material via favourable
    # trade sequence."
    free_capture = False
    if is_capture and captured_piece is not None:
        owner_color = captured_piece.color
        # Recapturers = pieces of the OWNER's color (the one being
        # captured) that still attack the target after the capture
        # (excluding the moving piece itself; it's now on target_square).
        recapturers = board_after.attackers(owner_color, played_move.to_square)
        free_capture = len(recapturers) == 0

    # ── free_capture_uncontested ──────────────────────────────────────
    # `free_capture` (above) is purely geometric — "no piece attacks the
    # target after the capture." But that's not enough for the
    # user-facing "Free X — nothing recaptures" caption: a player can
    # take a geometrically undefended piece AND pay positional
    # compensation (king exposure, weakened structure) such that the
    # eval barely moves.
    #
    # Parth fb_0467dc2bc44f (exf6 free bishop, swing 0cp vs bishop
    # ~300cp) and fb_5d4a86e264e6 (Kxf7 free pawn, swing 22cp vs pawn
    # 100cp) both flagged "Free X" captions on captures where eval
    # showed no real material gain.
    #
    # Gate: require swing >= half the captured piece's value (mover's
    # perspective). Below that, the move is geometric-free but
    # compensated; the renderer falls back to "wins material in the
    # exchange" / silence rather than the celebratory "Free X" line.
    #
    # `free_capture` itself stays untouched — `_material_explains_eval`'s
    # short-circuit (d7ce40cf #22 USER Rxc6) keeps relying on it.
    # Tradeoff: that celebration moment may downgrade if the
    # "punish opp's hung piece" eval swing is ~0; acceptable since
    # the alternative caption ("wins material in the exchange") is
    # still accurate.
    free_capture_uncontested = False
    if free_capture and captured_piece is not None:
        cap_value_cp = PIECE_VALUE_CP.get(captured_piece.piece_type, 0) or 0
        if eval_before_cp is not None and eval_after_cp is not None:
            swing_white_pov = eval_after_cp - eval_before_cp
            swing_mover_pov = (
                swing_white_pov if own_color == chess.WHITE else -swing_white_pov
            )
            if swing_mover_pov >= cap_value_cp // 2:
                free_capture_uncontested = True
        else:
            # No eval data — fall back to geometric (legacy behavior).
            free_capture_uncontested = True

    # ── Mate threat evidence (commit #4a) ───────────────────────────────
    mate_threat_evidence = _mate_threat_evidence(
        board_before,
        played_san,
        best_move_san,
        eval_before_cp,
        eval_after_cp,
        pv_after_played,
        pv_after_best,
        own_color,
        is_checkmate=is_checkmate,
    )

    # ── Missed tactic evidence (commit #4b) ─────────────────────────────
    # Run shape detectors on pv_after_best to see if the user missed a
    # tactic. Visibility-scored — renderer thresholds via config.
    played_tactics_exist = bool(
        multi_target_attack_evidence
        or [s for s in aligned_pieces_evidence if s.get("rear_piece_value_cp", 0) >= 500]
        or discovered_attack_evidence
    )
    played_is_best_check = (
        best_move_san is not None
        and _normalize_san(played_san) == _normalize_san(best_move_san)
    )
    missed_tactic_evidence = (
        []
        if played_is_best_check
        else _missed_tactic_evidence(
            board_before, pv_after_best, best_move_san, played_tactics_exist
        )
    )

    # ── Opening (uses existing detector) ───────────────────────────────
    opening_name = None
    opening_variation = None
    opening_key = None
    try:
        from services.opening_mastery import detect_opening_from_moves
        # Include the played move so the detector sees the current position
        history_inc_played = list(move_history_san) + [played_san]
        info = detect_opening_from_moves(history_inc_played)
        if info:
            opening_name = info.get("opening_name")
            opening_variation = info.get("variation")
            opening_key = info.get("opening_key")
    except Exception:
        # Detector unavailable — opening facts stay None
        pass

    # ── Game-state flags (purely from eval — no chess judgment) ────────
    # "user_is_winning" / "user_is_losing" are PERSISTENT-STATE flags:
    # they describe whether the user was decisively ahead/behind BEFORE
    # the played move AND remains so AFTER (Mohit overnight 2026-05-21
    # backlog: m20_Qe6_losing flagged that 'you were already losing'
    # framing was inaccurate when the PLAYED MOVE was what made the
    # position losing). Use BOTH eval_before and eval_after — only frame
    # as winning/losing when the user was already in that state.
    # eval_*_cp are from white's POV; flip for black.
    user_eval_before = eval_before_cp
    user_eval_after = eval_after_cp
    if own_color == chess.BLACK:
        if user_eval_before is not None:
            user_eval_before = -user_eval_before
        if user_eval_after is not None:
            user_eval_after = -user_eval_after

    user_is_winning = (
        user_eval_before is not None
        and user_eval_after is not None
        and user_eval_before >= EVAL_WINNING_THRESHOLD_CP
        and user_eval_after >= EVAL_WINNING_THRESHOLD_CP
    )
    user_is_losing = (
        user_eval_before is not None
        and user_eval_after is not None
        and user_eval_before <= EVAL_LOSING_THRESHOLD_CP
        and user_eval_after <= EVAL_LOSING_THRESHOLD_CP
    )
    # The move let a forced mate in that was not there before. A card on it
    # must never say "doesn't change much here", however lost the game was
    # (88fa1cf8 44.Ra4, mate in 13: the card read exactly that). The same
    # walked-into-mate test grades the move (services/severity.py).
    walked_into_mate = (
        user_eval_before is not None
        and user_eval_after is not None
        and user_eval_after <= -WALKED_INTO_MATE_CP
        and user_eval_before > -WALKED_INTO_MATE_CP
    )

    # ── Move-history facts ─────────────────────────────────────────────
    move_index = len(move_history_san)  # 0-based ply index of the played move

    # ── Move-principle facts (P2b) ─────────────────────────────────────
    played_move_principle = _classify_move_principle(board_before, played_move)
    _best_mv = None
    if best_move_san:
        try:
            _best_mv = board_before.parse_san(best_move_san)
        except (chess.InvalidMoveError, chess.IllegalMoveError, ValueError):
            _best_mv = None
    best_move_principle = _classify_move_principle(board_before, _best_mv)
    # WHY the engine's best move is good (principle OR trade/win) — for the law that
    # every recommended move needs its why (feedback_explain_why_recommended_move_good).
    best_move_why = _recommended_move_why(
        board_before, _best_mv, mover_is_user,
        line=pv_after_best or pv_after_played,
    )
    # A point the engine's move attacks as many times as it is defended.
    # Mohit's lesson on e3: naming a weak point is half of it; the
    # transferable half is "you hit it once, they hold it once -- bring
    # one more". 925 of 6,566 target-naming cards (14.1%) are in this
    # state; 77% are already outnumbered and have nothing to prepare.
    contested_target = _contested_target(board_before, _best_mv)

    # DISTINGUISH GATE (2026-07-01, docs/reasoning_correctness_scope.md): a "why the better
    # move is good" that is ALSO true of the move the user PLAYED explains nothing — "Be7
    # was stronger, develops a piece" (but Bc5 also develops); "Rd8 was better — moves your
    # rook out of danger" (but Rc8 also escapes). Null it so NO surface (R12 template or the
    # why-better append) can crown a move with a reason that doesn't distinguish the choice.
    # Mohit 2026-07-01: "Bc5 is also development, something is not good here."
    if best_move_why and played_move is not None and _best_mv is not None and played_move != _best_mv:
        try:
            # Same possessive, or the equality test below would compare
            # "moves your bishop..." against "moves their bishop..." and the
            # distinguish gate would stop firing on opponent cards.
            _played_move_why = _recommended_move_why(
                board_before, played_move, mover_is_user)
            if _played_move_why and _played_move_why == best_move_why:
                best_move_why = None
        except Exception:
            pass

    # Queen-chase (verifiable-true): a NON-check, NON-capture queen move that's a real
    # mistake, met by a NON-capturing lower piece attacking the queen → the queen must
    # move, losing time. Gated to pure sorties (recaptures/grabs are recapture-choice or
    # material, handled elsewhere). Loop-converged 2026-06-20: 61% are chase-as-headline;
    # the rest are true-but-secondary, so this is wired LOW priority (fallback only).
    queen_chased_by_reply = False
    queen_chaser_piece = None
    try:
        if (moving_piece_type == chess.QUEEN and not is_check and not is_capture
                and cp_loss >= 40 and pv_after_played):
            _rb = board_after.copy()
            _rmv = _rb.parse_san(pv_after_played[0])
            _rpc = _rb.piece_at(_rmv.from_square)
            if (_rpc and _rpc.piece_type in (chess.PAWN, chess.KNIGHT, chess.BISHOP)
                    and not _rb.is_capture(_rmv)):
                _rb.push(_rmv)
                if played_move.to_square in _rb.attacks(_rmv.to_square):
                    queen_chased_by_reply = True
                    queen_chaser_piece = PIECE_TYPE_NAMES.get(_rpc.piece_type)
    except Exception:
        pass

    # Developing minor newly aiming at an enemy non-pawn piece — powers the
    # tier-2 develop "eyeing your {piece}" upgrade (esp. opponent developing
    # moves; Parth liked gold's "lining the bishop up at your center"). Board-
    # verified: the developed piece literally attacks that square. 2026-06-23.
    developed_eyes_piece = None
    developed_eyes_square = None
    try:
        _mp = board_before.piece_at(played_move.from_square)
        if _mp and _mp.piece_type in (chess.KNIGHT, chess.BISHOP):
            _br = 0 if _mp.color == chess.WHITE else 7
            if (chess.square_rank(played_move.from_square) == _br
                    and chess.square_rank(played_move.to_square) != _br):
                _enemy = not _mp.color
                _center_sqs = {chess.D4, chess.E4, chess.D5, chess.E5}
                _cands = []
                for _s in board_after.attacks(played_move.to_square):
                    _q = board_after.piece_at(_s)
                    if not (_q and _q.color == _enemy):
                        continue
                    # any minor/major piece, OR a pawn on a central square (the
                    # "lining up on the long diagonal, watch that e5 pawn" case).
                    if _q.piece_type in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN) \
                            or (_q.piece_type == chess.PAWN and _s in _center_sqs):
                        _cands.append((_s, _q.piece_type))
                if _cands:
                    _pv2 = {chess.QUEEN: 9, chess.ROOK: 5, chess.BISHOP: 3, chess.KNIGHT: 3}
                    _cands.sort(key=lambda x: -_pv2.get(x[1], 0))
                    developed_eyes_piece = PIECE_TYPE_NAMES.get(_cands[0][1], "piece")
                    developed_eyes_square = chess.square_name(_cands[0][0])
    except Exception:
        pass

    # Did this move walk away from one of our own guards? The gate inside
    # needs the loss as the MOVER saw it: cp_loss is the user's and reads 0 on
    # an opponent card, which would hand the question a free pass on exactly
    # the cards Mohit asked to see explained for both sides.
    _abandoned_guard = _abandoned_own_guard_facts(
        board_before, played_san, pv_after_played or [],
        abs(int((cp_loss if mover_is_user is not False else opp_cp_loss) or 0)))

    # Check first, take second (fix 3 of docs/caption_line_reasoning_scope.md).
    # Empty unless the family fires on the two stored lines.
    _check_first = _check_first_facts(
        board_before, played_san, best_move_san,
        pv_after_played, pv_after_best, mover_is_user)

    # ── Build the facts dict ───────────────────────────────────────────
    facts: Dict[str, Any] = {
        **_abandoned_guard,
        # Both moves take the same piece on the same square; the king takes
        # back after the played move and has stepped away after the check.
        "check_first_square": _check_first.get("square"),
        "check_first_piece": _check_first.get("piece"),
        "check_first_capture_san": _check_first.get("capture_san"),
        "check_first_king_to": _check_first.get("king_to"),
        "check_first_king_last": _check_first.get("king_last"),
        "check_first_sacrificed": _check_first.get("sacrificed"),
        # ENGINE TRUTH (pass-through)
        "cp_loss": cp_loss,
        "developed_eyes_piece": developed_eyes_piece,
        "developed_eyes_square": developed_eyes_square,
        "eval_before_cp": eval_before_cp,
        "eval_after_cp": eval_after_cp,
        "best_move_san": best_move_san,
        "played_san": played_san,
        "played_is_best": played_is_best,
        "played_move_principle": played_move_principle,
        "best_move_principle": best_move_principle,
        "best_move_why": best_move_why,
        # What the played move lets the opponent do immediately
        # that the engine's move does not. Derived from the board
        # and both stored lines, one ply deep.
        "reply_gap": _reply_gap(
            board_before, played_san, best_move_san,
            pv_after_played, pv_after_best,
            mover_cp_loss=abs(int(
                (cp_loss if mover_is_user is not False else opp_cp_loss)
                or 0)),
            mover_is_user=(mover_is_user is not False)),
        # How bad was THIS move, for whoever played it. cp_loss
        # means the USER's loss and is 0 on an opponent card;
        # caption_pipeline overwrites this with the real mover
        # loss there. Defaulted here so no caller can hand a rule
        # trigger a dict that is simply missing the key.
        # How bad was THIS move, for whoever played it. cp_loss
        # means the USER's loss and is 0 on an opponent card, so
        # the opponent's own loss has to come in separately --
        # and it has to be right HERE, because primary_reason is
        # computed at the end of this function and the category
        # it picks decides which rules are even candidates.
        "mover_cp_loss": abs(int(
            (cp_loss if mover_is_user is not False else opp_cp_loss)
            or 0)),
        "contested_target": contested_target,
        "queen_chased_by_reply": queen_chased_by_reply,
        "queen_chaser_piece": queen_chaser_piece,
        "pv_after_played": list(pv_after_played),
        "pv_after_best": list(pv_after_best),

        # POSITION FACTS
        "fen_before": fen_before,
        "fen_after": board_after.fen(),
        "from_square": from_square,
        "target_square": target_square,
        "moving_piece_type": PIECE_TYPE_NAMES.get(moving_piece_type) if moving_piece_type else None,
        "moving_piece_color": "white" if own_color == chess.WHITE else "black",
        "is_capture": is_capture,
        "captured_piece_type": captured_piece_type_name,
        "is_check": is_check,
        "is_checkmate": is_checkmate,
        "is_castling": is_castling,
        "is_promotion": is_promotion,
        "is_forced_recapture": forced_recapture,
        "is_pawn_move": moving_piece_type == chess.PAWN,

        # ATTACK / DEFENSE — RAW LISTS (pure geometry, no judgment)
        "attackers_on_target": attackers_on_target,
        "defenders_on_target": defenders_on_target,
        "attacker_count": len(attackers_on_target),
        "defender_count": len(defenders_on_target),

        # EFFECTIVE PARTICIPANTS (SEE-filtered, pin-aware)
        # These are the pieces that ACTUALLY take part in the exchange
        # sequence — renderer rules should prefer these over raw lists
        # for trigger logic. Raw lists remain available for reference.
        "effective_attackers_on_target": effective_attackers,
        "effective_defenders_on_target": effective_defenders,

        # PHASE / MOVE INDEX
        "phase": phase,
        "move_index": move_index,
        "full_move_number": full_move,

        # OPENING (best-effort; None when no match)
        "opening_name": opening_name,
        "opening_variation": opening_variation,
        "opening_key": opening_key,
        "is_book_move": opening_name is not None and move_index <= 12,

        # GAME-STATE FLAGS (purely eval-derived)
        "user_is_winning": user_is_winning,
        "user_is_losing": user_is_losing,
        "walked_into_mate": walked_into_mate,

        # SESSION CONTEXT (not chess truth — caller-supplied). Optional;
        # rules with perspective-specific voicing read this to flip "you"
        # vs "they" framing. Bend #5 — without it the renderer can't
        # tell a user's castling from an opponent's castling.
        "mover_is_user": mover_is_user,

        # EXCHANGE TRUTH (SEE — commit #2)
        "see_played_capture_cp": see_played_capture_cp,
        "target_square_exchange_cp": target_square_exchange_cp,
        "is_exchange_losing": is_exchange_losing,
        "exchange_loss_cp": exchange_loss_cp,
        "threats_created": threats_created,
        "pieces_now_undefended": pieces_now_undefended,

        # OPPONENT REPLY (2026-05-13) — used by R12_blunder WHY composer
        # and any future rule that needs to say "after their reply, ...".
        "opp_reply_san": opp_reply_san,
        "opp_reply_is_clear": opp_reply_is_clear,
        "opp_reply_alternatives": opp_reply_alternatives,
        "opp_reply_attacks_played_piece": opp_reply_attacks_played_piece,
        "played_is_stalemate": played_is_stalemate,
        "played_stalemate_threw_away_win": played_stalemate_threw_away_win,
        "opp_reply_captures_piece_type": opp_reply_captures_piece_type,
        "opp_reply_captures_square": opp_reply_captures_square,
        "line_loss_piece_type": line_loss_piece_type,
        "line_loss_square": line_loss_square,
        "line_loss_san": line_loss_san,
        "line_loss_ply": line_loss_ply,
        # Recapture collision (Mohit 2026-06-06, fb_22528b6266b1) —
        # when both played + opp_reply land on the same square the SANs
        # render identically; switch to a recapture-specific template.
        "opp_reply_recaptures_on_played_square": opp_reply_recaptures_on_played_square,
        "played_to_square": played_to_square,
        # WHY-BAD enrichment (2026-06-23) — played move drops material to the reply.
        "played_drops_material": played_drops_material,
        "played_material_story": played_material_story,
        "played_material_net_pawns": played_material_net_pawns,
        "played_drops_piece": played_drops_piece,
        "played_drops_to_san": played_drops_to_san,
        # OPPONENT FAILURE-MODE (2026-06-06) — opp had a better move and
        # didn't play it. Drives failure_mode_clauses_opp in R12.
        "opp_failure_missed_capture": opp_failure_missed_capture,
        "opp_missed_capture_san": opp_missed_capture_san,
        "opp_missed_capture_piece": opp_missed_capture_piece,
        "opp_missed_capture_square": opp_missed_capture_square,
        "opp_failure_missed_mate": opp_failure_missed_mate,
        "opp_missed_mate_san": opp_missed_mate_san,
        "back_rank_exposed": back_rank_exposed,
        "back_rank_king_square": back_rank_king_square,
        "back_rank_pawn_count": back_rank_pawn_count,
        "back_rank_attacker_square": back_rank_attacker_square,
        "opp_failure_wrong_piece": opp_failure_wrong_piece,
        "opp_wrong_piece_square": opp_wrong_piece_square,
        "opp_wrong_piece_played": opp_wrong_piece_played,
        "opp_wrong_piece_wanted": opp_wrong_piece_wanted,
        "opp_wrong_piece_is_recapture": opp_wrong_piece_is_recapture,
        # opp missed a quiet FORK (the danger the user dodged) — Parth QA 2026-06-22
        "opp_failure_missed_tactic": opp_failure_missed_tactic,
        "opp_missed_tactic_san": opp_missed_tactic_san,
        "opp_missed_tactic_desc": opp_missed_tactic_desc,

        # USER MOVE FAILURES (2026-07-14, backlog items #6) — played hangs
        "played_hangs_result": played_hangs_result,
        "played_hangs_square": played_hangs_square,
        "played_hangs_piece": played_hangs_piece,

        # OPPONENT MOVE FAILURES (2026-07-14, backlog items #15, #16) —
        # traded active for inactive, or quiet when threatened
        "opp_traded_active_result": opp_traded_active_result,
        "opp_traded_active_piece": opp_traded_active_piece,
        "opp_traded_active_square": opp_traded_active_square,
        "opp_traded_active_recapture": opp_traded_active_recapture,
        "opp_quiet_threat_result": opp_quiet_threat_result,
        "opp_quiet_threat_piece": opp_quiet_threat_piece,
        "opp_quiet_threat_square": opp_quiet_threat_square,
        "opp_quiet_threat_best": opp_quiet_threat_best,
        # FORK DETECTION (Mohit 2026-06-02, why_played_wrong Phase 2).
        # Drives failure_allows_fork in R12_blunder.json. See in-place
        # comment at the extraction site.
        "opp_reply_creates_fork": opp_reply_creates_fork,
        "fork_target_1": fork_target_1,
        "fork_target_2": fork_target_2,
        "fork_target_1_square": fork_target_1_square,
        "fork_target_2_square": fork_target_2_square,

        # TACTIC-SHAPE EVIDENCE — STRUCTURED, NO LABELS.
        # Names use the GEOMETRIC primitive, not renderer taxonomy.
        # Renderer rules read these and decide whether to say "fork" /
        # "pin" / "skewer" / "x-ray" / "double attack" / "pressure" —
        # the extractor never commits to a coaching word.
        # Raw geometry — complete chess truth, including shapes we do not name.
        # For geometry audits, detector research and regression work ONLY.
        "multi_target_attack_evidence": multi_target_attack_evidence,
        # The PROMOTED view: the subset ChessGuru is willing to call a fork.
        # Every user-facing surface — captions, profile claims, drills — must
        # read this, never the raw list, or one surface will say "check, and it
        # attacks a pawn" while another says "you keep getting forked" about the
        # same move. Derived solely by is_named_fork().
        "named_fork_evidence": named_fork_shapes(multi_target_attack_evidence),
        "aligned_pieces_evidence": aligned_pieces_evidence,
        # Engine-gated, so a caption may read it. The ungated geometry is NOT
        # exposed as a fact: it sits on 41% of good moves and would attach a
        # confident explanation to correct play.
        "own_alignment_confirmed": own_alignment_confirmed,
        # Flattened for the caption rules, which match on scalar keys the way
        # saved_piece / counter_attack_square already do. None when the gate
        # did not fire, so a `present` condition is false.
        "own_alignment_front_piece": (own_alignment_confirmed or {}).get("front_piece"),
        "own_alignment_front_square": (own_alignment_confirmed or {}).get("front_piece_square"),
        "own_alignment_rear_piece": (own_alignment_confirmed or {}).get("rear_piece"),
        "own_alignment_rear_square": (own_alignment_confirmed or {}).get("rear_piece_square"),
        "own_alignment_entry_square": (own_alignment_confirmed or {}).get("entry_square"),
        "own_alignment_attacker_piece": (own_alignment_confirmed or {}).get("attacker_piece"),
        "own_alignment_rear_is_passed_pawn": bool(
            (own_alignment_confirmed or {}).get("rear_is_passed_pawn")
        ),
        # Gates the variant that says WHY the better move is better. Only true
        # when the engine's move really does cover the square the slider wanted
        # — otherwise it answered the shape some other way and that sentence
        # would be a false claim.
        "own_alignment_best_guards_entry": bool(
            (own_alignment_confirmed or {}).get("best_move_guards_entry")
        ),
        "discovered_attack_evidence": discovered_attack_evidence,

        # QUEEN SORTIE EVIDENCE (commit #3) — DICT or None, not bool.
        # Renderer reads numbers (move_number, minor_pieces_developed)
        # and decides whether/how to mention.
        "queen_sortie_evidence": queen_sortie_evidence,

        # PV MATERIAL WALKS (commit #4a) — multi-ply tactical material
        # truth that SEE alone can't see. Renderer rules use these to
        # detect long tactical sequences and gate the material primary
        # reason (only fire when the eval swing is explained by
        # material delta — prevents "wins a pawn" from drowning out
        # "creates a mating attack").
        "material_delta_played_cp": material_delta_played_cp,
        "material_delta_best_cp": material_delta_best_cp,
        "free_capture": free_capture,
        "free_capture_uncontested": free_capture_uncontested,

        # MATE THREAT EVIDENCE (commit #4a) — highest priority reason.
        # When present, any primary_reason picker MUST prefer this
        # over tactic/material reasons. Mate is essence; everything
        # else is consequence.
        "mate_threat_evidence": mate_threat_evidence,

        # MISSED TACTIC EVIDENCE (commit #4b) — list of structured
        # evidence dicts with human_visibility_score. Renderer applies
        # its own visibility threshold via caption-renderer config.
        "missed_tactic_evidence": missed_tactic_evidence,

        # PRIMARY REASON (commit #4b) — see extract_primary_reason for
        # priority order. Computed AFTER all other facts are built so
        # the scorer has the full dict to read from.
        "primary_reason": None,  # populated below after the dict is built

        # PRINCIPLES VIOLATED (the teaching layer) — list of detector
        # outputs from caption_principles.py. Each entry has:
        #   {principle_id, evidence, engine_endorsement,
        #    aligned_moves_offered}
        # Suppression + priority happen at the V5 wiring layer; this
        # list is the raw detector output. Ships one detector per
        # commit per feedback_design_clean_code_leaky.md.
        "principles_violated": [],  # populated below
    }

    # Compute primary_reason using the now-complete facts dict.
    facts["primary_reason"] = extract_primary_reason(facts)

    # Run principle detectors. Pure functions of (facts, board_before).
    facts["principles_violated"] = _principles_violated(facts, board_before)

    # Lost-defender lead clause (Mohit 2026-05-25). When TAC_HANGING_PIECE
    # fires with trigger=lost_defender on a user move and the piece left
    # hanging is the user's own, R12_blunder can compose a "you moved your
    # {piece} away from defending {square}" lead that pairs with the
    # better-move why_clause. For a 1200 the act of removing the
    # defender IS the teachable mistake; the caption must say WHY the
    # move was wrong, not just what was better.
    #
    # Parth fb_e98ce18cc5a8: DO NOT emit this clause when the user was IN
    # CHECK before the move. The phrasing "you moved your king away from
    # defending X" implies the user had a choice; for a forced check
    # escape, the user had no choice — and the caption was wrong on its
    # face. Suppress the lead clause so the caption falls through to the
    # plain "X is a mistake. Y was better. {why_clause}" form.
    facts["lost_defender_lead_clause"] = ""
    if not board_before.is_check():
        for ev in facts["principles_violated"]:
            if ev.get("principle_id") != "TAC_HANGING_PIECE":
                continue
            e = ev.get("evidence") or {}
            if e.get("trigger") != "lost_defender":
                continue
            if not e.get("mover_is_user"):
                continue
            facts["lost_defender_lead_clause"] = _lost_defender_lead(
                board_before, facts.get("played_san"), e)
            break

    # A second lead clause for the abandoned-guard shape was built here and
    # removed on 2026-10-21, measured rather than argued. It extended the clause
    # above into the family TAC_HANGING_PIECE cannot see -- the piece still had
    # a guard and fell anyway -- and over 500 games it reached a player on
    # ZERO cards. R12's `failure_abandoned_own_guard` and
    # R_PROMOTED_basic_mistake's `with_abandoned_guard` take every one of them
    # first, and they say the cause AND the payoff in one clause instead of a
    # lead that another template then has to make room for.
    #
    # Left as a note because the facts are still here and the next person to
    # want a lead for this shape should know it was tried and shadowed.

    # ── You moved a piece because it was attacked, and you did not have to ──
    #
    # Mohit 2026-10-10, on game_e8c293b5082b move 14 Qxb7: "i removed queen
    # from c7 to b7 because it was attacked, and that's a mistake too". The
    # card told him the queen was attacked, which he knew -- he had just moved
    # her. The lesson he wants is the mindset: "counter attack is the mindset
    # which i want to teach here, along the facts" and "look for attacking
    # opportunities".
    #
    # Four board conditions, all ply-0/ply-1 geometry. No search depth: "12
    # plies is too much depth for a 1500". Stockfish still gates the card --
    # it decides the move is a mistake and names the better move; this only
    # explains why.
    #
    # Measured over 1,200 games / 14,463 flagged user cards:
    #   you moved an attacked piece, the engine would not     626   4.3%
    #   ...and the better move counter-attacks                172   1.2%
    # See docs/counter_attack_lesson_scope.md, which also records the
    # like-for-like control (33% vs 27%, 1.24x) and why lift is the wrong
    # test for a habit -- and three explanations that were measured and
    # failed, so they do not get re-derived.
    facts["saved_a_piece_that_was_attacked"] = False
    facts["saved_piece"] = None
    facts["saved_piece_attacker_square"] = None
    facts["counter_attack_piece"] = None
    facts["counter_attack_square"] = None
    try:
        _V = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
              chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
        _me = board_before.turn
        _from = played_move.from_square
        _pc = board_before.piece_at(_from)
        # (2) the piece we moved was under threat: attacked, and either
        #     undefended or attacked by something cheaper. A threatened pawn
        #     is a different lesson, so pawns are out.
        if (_pc is not None and _pc.piece_type not in (chess.PAWN, chess.KING)
                and _best_mv is not None
                # (4) the engine's better move does NOT move that piece
                and _best_mv.from_square != _from):
            _atk = board_before.attackers(not _me, _from)
            _cheapest = min((_V[board_before.piece_at(s_).piece_type]
                             for s_ in _atk), default=None)
            _val = _V[_pc.piece_type]
            if _atk and (not board_before.attackers(_me, _from)
                         or (_cheapest is not None and _cheapest < _val)):
                facts["saved_a_piece_that_was_attacked"] = True
                facts["saved_piece"] = chess.piece_name(_pc.piece_type)
                facts["saved_piece_attacker_square"] = chess.square_name(
                    min(_atk, key=lambda s_: _V[board_before.piece_at(s_).piece_type])
                )
                # (5) the better move hits something NEW worth at least as
                #     much as the piece we rescued. "New" matters: naming a
                #     piece we were already attacking is not a counter-attack.
                _after = board_before.copy()
                _after.push(_best_mv)
                _best_target = None
                for _sq in chess.SQUARES:
                    _t = _after.piece_at(_sq)
                    if (_t is None or _t.color == _me
                            or _t.piece_type == chess.KING):
                        continue
                    if _V[_t.piece_type] < _val:
                        continue
                    if _after.attackers(_me, _sq) and not board_before.attackers(_me, _sq):
                        if (_best_target is None
                                or _V[_t.piece_type] > _V[_best_target[0]]):
                            _best_target = (_t.piece_type, _sq)
                if _best_target is not None:
                    facts["counter_attack_piece"] = chess.piece_name(_best_target[0])
                    facts["counter_attack_square"] = chess.square_name(_best_target[1])
    except Exception:
        # A fact that cannot be computed is simply absent; it must never take
        # the card down with it.
        pass

    return facts


# ────────────────────────────────────────────────────────────────────
# CLI — pure replayability per LAW 4
# ────────────────────────────────────────────────────────────────────

def _main() -> int:
    p = argparse.ArgumentParser(
        description="Extract caption facts for a single move. Pure function, "
                    "no DB access. Output is JSON. Used to inspect what the "
                    "extractor sees for any (FEN, move) pair without booting "
                    "the rest of the app."
    )
    p.add_argument("--fen", required=True,
                   help="FEN of the position BEFORE the move.")
    p.add_argument("--move", required=True,
                   help="The played move in SAN (e.g. Nf3).")
    p.add_argument("--best", default=None,
                   help="The engine's best move in SAN.")
    p.add_argument("--eval-before", type=int, default=None,
                   help="Eval in centipawns from white's POV before the move.")
    p.add_argument("--eval-after", type=int, default=None,
                   help="Eval in centipawns from white's POV after the move.")
    p.add_argument("--cp-loss", type=int, default=0,
                   help="cp_loss from the side-to-move's POV.")
    p.add_argument("--pv-played", default="",
                   help="Space-separated SAN list of pv_after_played.")
    p.add_argument("--pv-best", default="",
                   help="Space-separated SAN list of pv_after_best.")
    p.add_argument("--history", default="",
                   help="Space-separated SAN list of moves played BEFORE the position.")
    p.add_argument("--full-move", type=int, default=None,
                   help="Full move number.")
    args = p.parse_args()

    facts = extract_facts(
        fen_before=args.fen,
        played_san=args.move,
        best_move_san=args.best,
        eval_before_cp=args.eval_before,
        eval_after_cp=args.eval_after,
        cp_loss=args.cp_loss,
        pv_after_played=args.pv_played.split() if args.pv_played else [],
        pv_after_best=args.pv_best.split() if args.pv_best else [],
        move_history_san=args.history.split() if args.history else [],
        full_move_number=args.full_move,
    )
    json.dump(facts, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    # Allow `python -m services.caption_facts ...` from backend/ root
    sys.exit(_main())
